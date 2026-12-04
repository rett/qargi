#!/usr/bin/env python3
"""How a project lays out what a release updates (the part of `qargi release` that tolerates other layouts than qargi's own).

Answers, under `release` in the project's answers file (every one optional; the defaults are the Keep a Changelog layout with a VERSION file):
  release.version_file         the file that holds only the version, relative to the repository (default VERSION); `none`: the project has
                               no such file, and the version is read from the changelog heading and the tag only
  release.changelog.unreleased the heading of the section of the changes to come (default "## [Unreleased]"). It may carry the version:
                               "## {version} (unreleased)" is then renamed by the release, not kept
  release.changelog.released   the heading of a released section (default "## [{version}] - {date}"); {version} is required, {date} is optional
  release.changelog.numbered   true when the items under the unreleased heading are numbered ("12. text" or "- 12. text"; default false): feature sync and
                               feature finish then check them for duplicates (lib/changelog_numbers.py, qargi changelog renumber)
  release.changelog.fragments  a directory (default none) whose files, other than README* and .gitkeep, are changelog fragments: `release start` counts them as notes, and `release
                               push` and `release finish` refuse while the release branch still holds one (fold them into the changelog there, then `release fix VER --record`)
  release.version_files        other files that carry the version (a list of paths relative to the repository; default none): `release start` lists the
                               ones that do not yet contain VERSION, `release status` and `release verify` show the same check on the release branch
  release.man_pages            the manual pages whose .TH date and version the release sets (default: the man/*.1 files of the repository)
  release.test_command         the command of `release verify` (a command line, or a list of words; default: the answer test_command)
  release.preflight            a command as a list of words, {version} replaced, run by `release start` and `release push` before they change
                               anything; a non-zero exit refuses
  release.hotfix_preflight     a command line, or a command as a list of words, {version} replaced: what `release push` runs for a hotfix, in a copy of the branch
                               before anything is pushed, instead of release.preflight (default: none, and release.preflight runs); `release start` does not run
                               it
  release.finish_check         a command line, or a command as a list of words, {version} replaced, run by `release finish` in a copy of the branch once its
                               plan is approved and before any merge, tag or push; a non-zero exit refuses with nothing moved (default: none)

  release_layout.py problems REL_JSON                  the problems of those answers (a JSON object on the command line); one per line
  release_layout.py changelog FILE VER DATE ALLOW AF [KIND]  check and rewrite the changelog for a release; exit 1 with the reason, exit 3 (and `empty-notes<TAB>reason` on standard output) when there are no notes. KIND hotfix: a
                               changelog with no unreleased heading, when release.changelog.unreleased carries {version}, gets the released heading, empty, above the first heading that follows the released template (else the first of that level) (it prints heading-added)
  release_layout.py manpage FILE NAME VER DATE OLD     set the .TH date and version of a manual page; exit 1 with the reason
  release_layout.py th-empty FILE...                   print each manual page whose .TH line has no date or no version (exit 1 if any)
  release_layout.py has-section FILE VER AF            exit 0 when the changelog has a released section for VER
  release_layout.py notes-missing SECTION NOTES        print the items of the changelog section SECTION that the file NOTES does not mention (exit 1 if any)
  release_layout.py has-version FILE|- VER             exit 0 when FILE (or stdin) contains VER as a whole version (0.2.1 is not found in 0.2.10 or 10.2.1)
  release_layout.py fragments                          reads file names (NUL separated, git ls-tree -r -z --name-only) on standard input and prints the changelog fragments: any but README* and .gitkeep (exit 1 when none)
  release_layout.py section-empty FILE VER AF          exit 0 when the released section of VER has notes (a line that is neither blank nor a heading), 1 when it is empty, 2 when there is no such section
  release_layout.py merged-section TAG MERGED VER AF OUT MODE  compare the released section of VER in the changelog MERGED (a merge of `release finish`) with the
                               one in TAG (the changelog of the commit that is tagged): exit 0 when they are the same byte for byte, 4 (and a `why` line) when TAG has none. When MERGED
                               only adds entries to it (taken out with the blank lines inside them and beside them, what is left is TAG's section byte for byte),
                               MODE move writes MERGED to OUT with the section as TAG has it and those entries under the unreleased heading, each at the end of its
                               category (made at the end of the unreleased section when it is not there), in their order; it prints `moved<TAB>CATEGORY<TAB>ENTRY` for each
                               and exits 3. Otherwise (MODE refuse and any difference, a blank line or a line ending too, or a difference that is not entries added) it
                               prints `added<TAB>LINE`, `missing<TAB>LINE` and `why<TAB>TEXT` lines and exits 1
  release_layout.py outside PATH...                    reads file names (NUL separated, as git diff -z prints them) on standard input and prints each one that is
                               neither one of the PATHs nor under one (a path is matched whole, a directory by prefix); exit 1 when there is one. A rename lists both of its names
"""
import errno
import json
import os
import re
import stat
import sys
import tempfile

DEFAULT_UNRELEASED = "## [Unreleased]"
DEFAULT_RELEASED = "## [{version}] - {date}"
LAYOUT_KEYS = ("version_file", "version_files", "changelog", "man_pages", "test_command", "preflight", "hotfix_preflight", "finish_check")
CHANGELOG_KEYS = ("unreleased", "released", "numbered", "fragments")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")


def rel_name_ok(p):
    """A file name inside the repository: relative, normal, no control character, no #, not an option."""
    return (isinstance(p, str) and p != "" and not p.startswith(("/", "-", "~")) and not CTRL_RE.search(p) and "#" not in p
            and os.path.normpath(p) == p and not p.startswith("../") and p != "..")


def template_problem(name, t, allowed, example, required=()):
    """Why a heading template is not usable (None when it is): one line, a heading, only the placeholders allowed."""
    if not isinstance(t, str) or not t.strip() or CTRL_RE.search(t) or not re.match(r"#{1,6} \S", t):
        return "%s: one heading line such as \"%s\" (it starts with # and a space)" % (name, example)
    names = PLACEHOLDER_RE.findall(t)
    stripped = PLACEHOLDER_RE.sub("", t)
    if "{" in stripped or "}" in stripped or any(n not in allowed for n in names):
        return "%s: the only placeholders are %s, written {version} and {date} (no other braces)" % (name, " and ".join("{%s}" % a for a in allowed))
    for r in required:
        if "{%s}" % r not in t:
            return "%s: must contain {%s}" % (name, r)
    return None


def command_problem(name, c, example):
    """The problems of an answer that is a command: one command line (one line of text, run by a shell), or a list of words (run without a shell)."""
    if (isinstance(c, str) and c.strip() and "\n" not in c and "\r" not in c and "\x00" not in c) \
            or (isinstance(c, list) and c and all(isinstance(x, str) and x and "\x00" not in x for x in c)):
        return []
    return ["%s: one command line, or a command as a list of words, {version} replaced (for example %s)" % (name, example)]


def problems(rel):
    """The problems of the layout answers of the `release` object (a list; empty when there are none). Unknown keys are the caller's concern."""
    out = []
    if not isinstance(rel, dict):
        return out
    if "version_file" in rel:
        v = rel["version_file"]
        if not (v == "none" or rel_name_ok(v)):
            out.append("release.version_file: a file name relative to the repository (default VERSION), or none when the project has no such file")
    if "version_files" in rel:
        v = rel["version_files"]
        if not (isinstance(v, list) and all(rel_name_ok(x) for x in v) and len(set(v)) == len(v)):
            out.append("release.version_files: a list of distinct files relative to the repository that carry the version (no .., no #, not starting with - or /)")
    if "changelog" in rel:
        c = rel["changelog"]
        if not isinstance(c, dict):
            out.append("release.changelog: an object like {unreleased, released}")
        else:
            for k in c:
                if k not in CHANGELOG_KEYS:
                    out.append("release.changelog.%s: unknown key (%s)" % (k, ", ".join(CHANGELOG_KEYS)))
            if "unreleased" in c:
                p = template_problem("release.changelog.unreleased", c["unreleased"], ("version",), DEFAULT_UNRELEASED)
                if p:
                    out.append(p)
            if "fragments" in c and not rel_name_ok(c["fragments"]):
                out.append("release.changelog.fragments: a directory relative to the repository (no .., no #, not starting with - or /) whose files, but README* and .gitkeep, are changelog fragments to be folded into the changelog on the release branch")
            if "numbered" in c and not isinstance(c["numbered"], bool):
                out.append("release.changelog.numbered: true or false (true: the items under the unreleased heading are numbered; see qargi changelog)")
            if "released" in c:
                p = template_problem("release.changelog.released", c["released"], ("version", "date"), DEFAULT_RELEASED, ("version",))
                if p:
                    out.append(p)
    if "man_pages" in rel:
        m = rel["man_pages"]
        if not (isinstance(m, list) and all(rel_name_ok(x) for x in m) and len(set(m)) == len(m)):
            out.append("release.man_pages: a list of distinct manual page files relative to the repository (no .., no #, not starting with - or /)")
    if "test_command" in rel:
        t = rel["test_command"]
        if not ((isinstance(t, str) and t.strip() and "\n" not in t and "\r" not in t and "\x00" not in t)
                or (isinstance(t, list) and t and all(isinstance(x, str) and x and "\x00" not in x for x in t))):
            out.append("release.test_command: one command line, or a command as a list of words (for example [\"make\", \"check\"])")
    if "preflight" in rel:
        p = rel["preflight"]
        if not (isinstance(p, list) and p and all(isinstance(x, str) and x and "\x00" not in x for x in p)):
            out.append("release.preflight: a command as a list of words, run without a shell, {version} replaced (for example [\"make\", \"check-release\", \"{version}\"])")
    if "hotfix_preflight" in rel:
        out.extend(command_problem("release.hotfix_preflight", rel["hotfix_preflight"], '["make", "check-hotfix", "{version}"]'))
    if "finish_check" in rel:
        out.extend(command_problem("release.finish_check", rel["finish_check"], '"make check-release"'))
    return out


def load_release(af):
    try:
        with open(af, encoding="utf-8") as f:
            r = (json.load(f) or {}).get("release")
    except (OSError, ValueError):
        return {}
    return r if isinstance(r, dict) else {}


def templates(rel):
    """(unreleased, released) heading templates of the `release` object, the defaults where the answers name none."""
    c = (rel or {}).get("changelog")
    c = c if isinstance(c, dict) else {}
    return c.get("unreleased") or DEFAULT_UNRELEASED, c.get("released") or DEFAULT_RELEASED


def heading_re(template, version=None, date=None):
    """A regular expression for a heading line that follows the template: the literal text as written, {version} the given version (any
    version when None), {date} the given date (a date-like word when None). It matches from the start of a line; what follows is free."""
    parts = []
    for i, piece in enumerate(PLACEHOLDER_RE.split(template)):
        if i % 2 == 0:
            parts.append(re.escape(piece))
        elif piece == "version":
            parts.append(re.escape(version) + r"(?![0-9A-Za-z]|\.[0-9])" if version else r"\S+?")
        else:
            parts.append(re.escape(date) if date else r"[0-9][^\s\]\)]*")
    return "".join(parts)


def level(template):
    return len(re.match(r"#+", template).group(0))


ACL_XATTR = "system.posix_acl_access"   # the access ACL of a file, as the extended attribute the kernel keeps it in


def xattrs_of(f):
    """{name: value} of the extended attributes of the file f (a path, a link followed, or an open descriptor) that the caller can read, the access ACL among
    them; none on a file system without them. An attribute the caller may not read is left out, but the access ACL never is: OSError when it cannot be read."""
    try:
        names = os.listxattr(f)
    except OSError as e:
        if e.errno in (errno.ENOTSUP, errno.EOPNOTSUPP):
            return {}
        raise
    out = {}
    for n in names:
        try:
            out[n] = os.getxattr(f, n)
        except OSError as e:
            if n == ACL_XATTR or e.errno not in (errno.EPERM, errno.EACCES, errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP):
                raise
    return out


def keep_metadata(fd, st, xattrs, mode=None):
    """Give the new file open at fd what a write in place would have kept of the file it replaces: the owner and group of st (that file's status), the mode
    (mode, default st's) and the extended attributes xattrs (xattrs_of that file), with an access ACL that the new file inherited from a default ACL of its
    directory and that file has not taken off; then read them back. PermissionError when one of them cannot be given or is not there after, so the caller
    refuses before anything is replaced."""
    have = os.fstat(fd)
    if (have.st_uid, have.st_gid) != (st.st_uid, st.st_gid):
        try:
            os.fchown(fd, st.st_uid, st.st_gid)
        except OSError:
            raise PermissionError(errno.EPERM, "its owner and group (uid %d, gid %d) cannot be kept by a replacement" % (st.st_uid, st.st_gid)) from None
    mode = stat.S_IMODE(st.st_mode) if mode is None else mode
    names = ", ".join(sorted(xattrs)) or ACL_XATTR
    try:
        now = xattrs_of(fd)
        for n, v in xattrs.items():
            if now.get(n) != v:
                os.setxattr(fd, n, v)
        if ACL_XATTR in now and ACL_XATTR not in xattrs:
            os.removexattr(fd, ACL_XATTR)
        os.fchmod(fd, mode)   # after the ACL: the group bits are its mask, the same as the file's
        got, after = os.fstat(fd), xattrs_of(fd)
    except OSError as e:
        raise PermissionError(errno.EPERM, "its extended attributes (%s) cannot be kept by a replacement: %s" % (names, e.strerror or e)) from None
    if (got.st_uid, got.st_gid) != (st.st_uid, st.st_gid) or stat.S_IMODE(got.st_mode) != mode:
        raise PermissionError(errno.EPERM, "its owner, group and mode (uid %d, gid %d, %o) are not kept by a replacement" % (st.st_uid, st.st_gid, mode))
    if any(after.get(n) != v for n, v in xattrs.items()) or (ACL_XATTR in after) != (ACL_XATTR in xattrs):
        raise PermissionError(errno.EPERM, "its extended attributes (%s) are not kept by a replacement" % names)


def write_whole(path, text, **kw):
    """Write text to path whole or not at all (kw: the arguments of open for the text, encoding, errors, newline): a temporary file in the same directory takes
    it, is flushed, synced and closed with its errors checked, and is then renamed over path (os.replace, which follows no link, so a path that is a link is
    written where it points). A write that fails (a full disk, a file size limit) leaves path as it was and no temporary file, and ends the command with exit 1
    and the reason. Never open(path, "w"): it empties the file before the write that can fail. A file that exists is opened for writing first, without
    truncating it: one the user may not write is refused as open(path, "w") refused it, though the rename into its directory would replace it. The new file
    takes the owner, group, mode and extended attributes (the access ACL among them) of the file there (keep_metadata), or the write is refused the same way
    before anything is replaced; a new path gets the mode open would give it."""
    real = os.path.realpath(path)
    d = os.path.dirname(real)
    tmp = None
    try:
        try:
            os.close(os.open(real, os.O_WRONLY))
        except FileNotFoundError:
            st = None
        else:
            st, xattrs = os.stat(real), xattrs_of(real)
        fd, tmp = tempfile.mkstemp(prefix=".qargi-", suffix=".tmp", dir=d)   # a bounded name: the file's own may be 255 bytes long
        with os.fdopen(fd, "w", **kw) as f:
            if st is None:
                um = os.umask(0)
                os.umask(um)
                os.fchmod(f.fileno(), 0o666 & ~um)
            else:
                keep_metadata(f.fileno(), st, xattrs)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, real)
        tmp = None
    except OSError as e:
        sys.exit("qargi: could not write %s (%s): it is as it was" % (path, e.strerror or e))
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def find_unreleased(text, template):
    """The match of the unreleased heading line, or None. The default heading is found as it was written; a custom one case-insensitively. It is looked for
    outside fenced code blocks (lines_outside_fences, as released_span looks), so a heading in an example above the real one is not taken for it; the offsets
    are those of text itself."""
    flags = re.M if template == DEFAULT_UNRELEASED else re.M | re.I
    pat = re.compile(r"^" + heading_re(template) + r"[^\n]*(?:\n|\Z)", flags)
    for line in lines_outside_fences(text):
        m = pat.match(text, line.start())
        if m:
            return m
    return None


LINE_RE = re.compile(r"[^\n]*\n|[^\n]+\Z")   # a line with its line ending, as `^...$` with re.M reads the text


FENCE_RE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")   # a fence line as CommonMark reads it: up to three spaces, then three or more backticks or tildes
QUOTE_RE = re.compile(r" {0,3}> ?")   # the marker of a block quote, with the one space after it that belongs to the marker
ITEM_RE = re.compile(r" {0,3}(?:[-+*]|[0-9]{1,9}[.)])(?: +|\Z)")   # the marker of a list item, with the spaces after it


def open_containers(s):
    """(containers, rest) of a line s: the block quotes and list items the line opens or continues from its start, and the text of the line inside them. A
    container is None for a block quote and the width of the marker with its spaces for a list item (the indent its continuation lines need, counted from the
    text the containers before it leave); five spaces or more after a list marker are one space and indented code."""
    cs = []
    while True:
        q = QUOTE_RE.match(s)
        if q:
            cs.append(None)
            s = s[q.end():]
            continue
        i = ITEM_RE.match(s)
        if not i:
            return cs, s
        w = i.end()
        if w - len(i.group(0).rstrip(" ")) >= 5:
            w = len(i.group(0).rstrip(" ")) + 1
        cs.append(w)
        s = s[w:]


def in_containers(s, cs):
    """The text of the line s inside the containers cs (as open_containers gives them), or None when s leaves one of them: a block quote is continued by a line
    with its marker, a list item by a blank line or one indented at least as far as its text. A fenced code block takes no lazy continuation line."""
    for c in cs:
        if c is None:
            q = QUOTE_RE.match(s)
            if not q:
                return None
            s = s[q.end():]
        elif not s.strip(" \t"):
            return ""
        elif s.startswith(" " * c):
            s = s[c:]
        else:
            return None
    return s


def continued(s, cs):
    """(k, rest): how many of the open containers cs (as open_containers gives them, the outermost first) the line s goes on in, and the text of the line inside
    those k. A block quote goes on in a line with its marker, a list item in a blank line or one indented at least as far as its text."""
    k = 0
    for c in cs:
        if c is None:
            q = QUOTE_RE.match(s)
            if not q:
                break
            s = s[q.end():]
        elif not s.strip(" \t"):
            s = ""
        elif s.startswith(" " * c):
            s = s[c:]
        else:
            break
        k += 1
    return k, s


HEADING_RE = re.compile(r" {0,3}#{1,6}(?:[ \t]|\Z)")   # an ATX heading
BREAK_RE = re.compile(r" {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*\Z")   # a thematic break


def starts_block(s):
    """Whether the text s starts a block of its own (a heading, a thematic break, a fence, a block quote, a list item), so it is no lazy line of a paragraph."""
    return bool(HEADING_RE.match(s) or BREAK_RE.match(s) or FENCE_RE.match(s) or QUOTE_RE.match(s) or ITEM_RE.match(s))


def lines_outside_fences(t):
    """The lines of t (matches of LINE_RE, so the offsets are t's own) that are outside fenced code blocks, as CommonMark reads them: a fence opens with three or
    more backticks or tildes after at most three spaces (a backtick fence whose rest holds a backtick is no fence) and closes with a line of the same character, at
    least as many, after at most three spaces and with nothing but spaces after them; one that is not closed runs to the end. The fence lines themselves are left
    out too. A line indented four spaces or more is indented code, never a fence. The list items and block quotes a line opens (open_containers) stay open over the
    lines that go on in them (continued: a blank line or one indented to the item's text, a line with the quote's marker) and over a lazy line of a paragraph in them
    (one that starts no block of its own); a line that does neither closes them. A fence opened inside open containers, on the line that opens them or on a later
    one, is a fence of those containers: its lines are read inside them (in_containers), so its closer is indented relative to the item's text or follows the
    quote's marker, and a line that leaves a container ends the fence with it and is read again as a line of its own."""
    fence = None   # (character, length, containers) of the open fence
    held = []      # the containers open after the lines before, the outermost first
    para = False   # the line before is text of a paragraph, which a lazy line goes on
    for m in LINE_RE.finditer(t):
        line = m.group(0).rstrip("\r\n")
        if fence is not None:
            s = in_containers(line, fence[2])
            if s is None:
                fence = None
            else:
                f = FENCE_RE.match(s)
                if f and f.group(1)[0] == fence[0] and len(f.group(1)) >= fence[1] and not f.group(2).strip(" \t"):
                    fence = None
                continue
        k, s = continued(line, held)
        if k < len(held):
            if para and s.strip(" \t") and not starts_block(s):
                yield m   # a lazy line: the paragraph and its containers go on
                continue
            held = held[:k]
        cs, s = open_containers(s)
        held = held + cs
        f = FENCE_RE.match(s)
        if f and not (f.group(1)[0] == "`" and "`" in f.group(2)):
            fence = (f.group(1)[0], len(f.group(1)), held)
            para = False
            continue
        code = len(s) - len(s.lstrip(" ")) >= 4 and not (para and not cs)   # indented code, unless it goes on the paragraph of the line before
        para = bool(s.strip(" \t")) and not code and not HEADING_RE.match(s) and not BREAK_RE.match(s)
        yield m


def section_end(rest, lvl):
    """The index in rest (the text after a heading outside a fenced code block) of the next heading of level lvl or above outside a fenced code block, or the end."""
    for m in lines_outside_fences(rest):
        if re.match(r"#{1,%d} " % lvl, m.group(0)):
            return m.start()
    return len(rest)


def headings_of_level(t, lvl):
    """(offset, line) of each heading of exactly level lvl, in order, leaving out the lines inside a fenced code block (lines_outside_fences)."""
    return [(m.start(), m.group(0).rstrip("\r\n")) for m in lines_outside_fences(t) if m.group(0).startswith("#" * lvl + " ")]


def add_released_heading(t, released, lvl, rel_template, nl="\n"):
    """t with the released heading, an empty section, above the first heading of level lvl that follows the released template (any version, any date),
    else above the first heading of that level (a `## Format` note above the sections is not the place), else at the end. Headings in fenced code are
    not looked at. nl is the newline the file uses."""
    hs = headings_of_level(t, lvl)
    pat = re.compile(heading_re(rel_template))
    at = next((o for o, line in hs if pat.match(line)), hs[0][0] if hs else None)
    if at is None:
        return t + ("" if not t or t.endswith(nl + nl) else nl if t.endswith("\n") else nl + nl) + released + nl
    return t[:at] + released + nl + nl + t[at:]


def cmd_changelog(argv):
    path, ver, date, allow, af = argv[:5]
    hotfix = len(argv) > 5 and argv[5] == "hotfix"
    unrel, rel = templates(load_release(af))
    t = open(path, encoding="utf-8", newline="").read()   # newline="": a file with CRLF keeps its line endings
    nl = "\r\n" if "\r\n" in t else "\n"
    released = rel.replace("{version}", ver).replace("{date}", date)
    m = find_unreleased(t, unrel)
    if not m and hotfix and "{version}" in unrel:
        # a hotfix is cut from master; only a project whose unreleased heading carries {version} renames it at a release, so only there master has none (any other
        # layout that lacks it is refused below, as a release is). The branch
        # brings the items: the heading is added empty, and `release finish` refuses until the branch has entries under it
        write_whole(path, add_released_heading(t, released, level(unrel), rel, nl), encoding="utf-8", newline="")
        print("heading-added")
        return 0
    if not m:
        sys.exit("qargi: %s has no '%s' section to release. Fix: add one with the changes of this release, then start again."
                 % (os.path.basename(path), unrel))
    body = t[m.end():][:section_end(t[m.end():], level(unrel))]
    if not allow and not [l for l in body.split("\n") if l.strip() and not l.startswith("#")]:
        # the caller (release.sh) raises the refusal release-notes-empty and prints this as its `more:` line
        print("empty-notes\t%s has nothing under '%s'. Fix: record the changes of this release there, add a changelog fragment (release.changelog.fragments), or pass --allow-empty-notes to release without notes, then start again."
              % (os.path.basename(path), unrel))
        return 3
    head = m.group(0).rstrip("\r\n")
    eol = nl if m.group(0).endswith("\n") else ""
    if "{version}" in unrel:        # the unreleased heading carries the version: it is renamed, nothing is kept
        new = t[:m.start()] + released + eol + t[m.end():]
    else:
        new = t[:m.start()] + head + nl + nl + released + eol + t[m.end():]
    write_whole(path, new, encoding="utf-8", newline="")
    return 0


def cmd_section_empty(argv):
    """FILE (- for standard input) VER AF: exit 0 when the released section of VER has notes (a line that is not blank and not a heading), 1 when it is empty, 2 when the changelog has no such section."""
    path, ver, af = argv[:3]
    _, rel = templates(load_release(af))
    t = sys.stdin.buffer.read().decode("utf-8", "replace") if path == "-" else open(path, encoding="utf-8", errors="replace").read()
    span = released_span(t, rel, ver)
    if span is None:
        return 2
    body = t[span[1]:span[2]]
    return 0 if [l for l in body.split("\n") if l.strip() and not l.startswith("#")] else 1


def released_span(t, rel, ver):
    """(start of the heading, end of the heading line, end of the section) of the released section of ver in t, or None. The heading and the end of the
    section are looked for outside fenced code blocks (a heading in an example is neither), and the offsets are those of t itself, line endings included."""
    pat = re.compile(heading_re(rel, ver))
    for m in lines_outside_fences(t):
        if pat.match(m.group(0)):
            return m.start(), m.end(), m.end() + section_end(t[m.end():], level(rel))
    return None


def bare(line):
    return line.rstrip("\r\n")


def added_lines(tag_lines, lines):
    """The indexes in lines of the lines that tag_lines lacks, when the others are tag_lines in order (None when a line of tag_lines is missing
    or changed): each line of the tag is matched with the first line that is the same, as git's union keeps the lines of both sides in order.
    Blank lines are not matched here: gives_back holds them to the tag's."""
    a = [bare(x) for x in tag_lines if bare(x).strip()]
    i, added = 0, []
    for j, x in enumerate(lines):
        if not bare(x).strip():
            continue
        if i < len(a) and bare(x) == a[i]:
            i += 1
        else:
            added.append(j)
    return added if i == len(a) else None


def gaps_of(lines, removed=()):
    """Indexes of retained nonblank lines and the blank lines in each gap, with whether a removed line stood in that gap."""
    full, gaps = [], [([], False)]
    for j, x in enumerate(lines):
        if j in removed:
            gaps[-1] = (gaps[-1][0], True)
        elif not bare(x).strip():
            gaps[-1][0].append(j)
        else:
            full.append(j)
            gaps.append(([], False))
    return full, gaps


def gives_back(tag_lines, lines, removed):
    """True when lines without the lines at the indexes in removed are tag_lines byte for byte, blank lines and line endings included, but for the gaps where a
    removed line stood: there the blank lines may be more than the tag's (the separator of an entry goes with it), and the tag's are what is left of them. The
    last line of the tag may have no line ending (the section ends the file): when only removed and blank lines follow it, the line ending it has in lines
    is the separator of an entry appended at that end, and goes with the entry."""
    tf, tg = gaps_of(tag_lines)
    mf, mg = gaps_of(lines, removed)
    # A removed category heading or continuation cannot account for a new line ending at the tag's EOF.
    last_entry = max((j for j in removed if BULLET_RE.match(lines[j])), default=-1)
    eof = len(tag_lines) - 1

    def matches(tag_part, merged_part):
        if len(tag_part) != len(merged_part):
            return False
        for i, j in zip(tag_part, merged_part):
            original = tag_lines[i]
            if original == lines[j]:
                continue
            if i == eof and j < last_entry and not original.endswith(("\r", "\n")) and lines[j] in (original + "\n", original + "\r\n"):
                continue
            return False
        return True

    if not matches(tf, mf):
        return False
    for (b, _), (c, near) in zip(tg, mg):
        if matches(b, c):
            continue
        if not (near and len(c) > len(b) and (matches(b, c[:len(b)]) or matches(b, c[len(c) - len(b):]))):
            return False
    return True


def cmd_merged_section(argv):
    """TAG MERGED VER AF OUT MODE: see the documentation of the module."""
    tag_path, merged_path, ver, af, out_path, mode = argv[:6]
    unrel, rel = templates(load_release(af))
    tag = open(tag_path, encoding="utf-8", errors="surrogateescape", newline="").read()
    t = open(merged_path, encoding="utf-8", errors="surrogateescape", newline="").read()
    ts = released_span(tag, rel, ver)
    if ts is None:
        # nothing to hold the merge to: the caller refuses (a merge that dropped the file or the entries would pass unseen)
        print("why\tthe tagged changelog has no released section of %s" % ver)
        return 4
    ms = released_span(t, rel, ver)
    if ms is None:
        print("why\tthe merge has no released section of %s, which the tagged changelog has" % ver)
        return 1
    if tag[ts[0]:ts[2]] == t[ms[0]:ms[2]]:
        return 0
    if bare(tag[ts[0]:ts[1]]) != bare(t[ms[0]:ms[1]]):
        print("why\tthe heading of the released section is %s in the merge and %s in the tagged changelog" % (bare(t[ms[0]:ms[1]]), bare(tag[ts[0]:ts[1]])))
        return 1
    tag_lines = tag[ts[1]:ts[2]].splitlines(True)
    lines = t[ms[1]:ms[2]].splitlines(True)
    added = added_lines(tag_lines, lines)
    if added is None:
        have, want = [bare(x) for x in lines], [bare(x) for x in tag_lines]
        for x in dict.fromkeys(want):
            if x.strip() and want.count(x) > have.count(x):
                print("missing\t%s" % x)
        for x in dict.fromkeys(have):
            if x.strip() and have.count(x) > want.count(x):
                print("added\t%s" % x)
        print("why\tthe merge changes or removes lines of the released section, and only entries it adds can be moved")
        return 1
    # the added lines read in their place: a category heading that was added sets the category of the entries after it (else the category is the last heading of
    # the section above them); an entry is a bullet with the indented lines that follow it and the blank lines between them (an entry of more than one paragraph).
    # Anything else (text that is no entry, a line added inside an entry the tag has) cannot be moved exactly. What is left once the added lines are taken out must
    # be the tag's section byte for byte: blank lines count (one between two paragraphs is part of the notes), but for the separators beside an added entry
    add = set(added)
    gone = set(added)   # the indexes that the entries take with them
    cats, entries, odd = [], {}, []
    cat, cur, gap = None, None, []   # the category (its heading line; None above the first), the entry being read when it is an added one, the blank lines since
    for j, line in enumerate(lines):
        b = bare(line)
        if not b.strip():
            gap.append(j)
            continue
        is_cat = re.match(r"#{%d,6} " % (level(rel) + 1), b) is not None
        if j not in add:
            cat = b if is_cat else cat
            cur = None
        elif is_cat:
            cat, cur = b, None
        elif BULLET_RE.match(b):
            cur = [line]
            if cat not in entries:
                cats.append(cat)
                entries[cat] = []
            entries[cat].append(cur)
        elif b[:1] in (" ", "\t") and cur is not None:
            cur.extend(lines[k] for k in gap)
            gone.update(gap)
            cur.append(line)
        else:
            odd.append(b)
        gap = []
    exact = tag[ts[0]:ts[1]] == t[ms[0]:ms[1]] and gives_back(tag_lines, lines, gone)
    if odd or mode != "move" or not exact:
        for j in added:
            print("added\t%s" % bare(lines[j]))
        if odd:
            why = "the merge adds lines to the released section that are not entries, or adds them inside an entry the tag has, so they cannot be moved exactly"
        elif not added:
            why = "the merge changes the blank lines or line endings of the released section"
        elif exact:
            why = "the merge adds entries to the released section"
        else:
            why = "the merge adds entries to the released section and changes its blank lines or line endings besides, so taking the entries out does not give back the tag's"
        print("why\t%s" % why)
        return 1
    u = find_unreleased(t, unrel)
    if not u:
        for j in added:
            if bare(lines[j]).strip():
                print("added\t%s" % bare(lines[j]))
        print("why\tthe changelog of the merge has no unreleased heading (%s) to move them under" % unrel)
        return 1
    nl = "\r\n" if "\r\n" in t else "\n"
    # the released section becomes the tag's, byte for byte; the entries go under the unreleased heading
    t2 = t[:ms[1]] + tag[ts[1]:ts[2]] + t[ms[2]:]
    u = find_unreleased(t2, unrel)
    ub = t2[u.end():][:section_end(t2[u.end():], level(unrel))]
    body = ub.splitlines(True)

    def eol(x):
        return x if x.endswith("\n") else x + nl
    for c in cats:
        block = [eol(x) for e in entries[c] for x in e]
        if c is None:
            hs = [-1]
        else:
            hs = [k for k, x in enumerate(body) if bare(x) == c]
        if hs:
            start = hs[0] + 1
            at = next((k for k in range(start, len(body)) if re.match(r"#+ ", bare(body[k]))), len(body))
            while at > start and not bare(body[at - 1]).strip():
                at -= 1
            body[at:at] = block
            continue
        # a category the unreleased section lacks is made at its end, written as the released section writes it (a blank line after the heading or none)
        hi = next(k for k, x in enumerate(lines) if bare(x) == c)
        gap = [nl] if hi + 1 < len(lines) and not bare(lines[hi + 1]).strip() else []
        last = len(body)
        while last > 0 and not bare(body[last - 1]).strip():
            last -= 1
        if last == 0:
            body = (body or [nl]) + [eol(c)] + gap + block + [nl]
        else:
            body[last:last] = [nl, eol(c)] + gap + block
    t3 = t2[:u.end()] + "".join(body) + t2[u.end() + len(ub):]
    s3 = released_span(t3, rel, ver)
    if s3 is None or t3[s3[1]:s3[2]] != tag[ts[1]:ts[2]]:
        print("why\tthe entries could not be moved so that the released section is the tagged one")
        return 1
    write_whole(out_path, t3, encoding="utf-8", errors="surrogateescape", newline="")
    for c in cats:
        for e in entries[c]:
            print("moved\t%s\t%s" % (c or "", bare(e[0])))
    return 3


def cmd_fragments(argv):
    """The names on standard input (NUL separated: git ls-tree -r -z --name-only) that are changelog fragments: any file but README* and .gitkeep. Printed one to a line; exit 1 when there is none."""
    out = []
    for raw in sys.stdin.buffer.read().split(b"\0"):
        name = raw.decode("utf-8", "surrogateescape")
        base = name.rsplit("/", 1)[-1]
        if name and not base.startswith("README") and base != ".gitkeep":
            out.append(name)
    for name in out:
        print(name)
    return 0 if out else 1


def cmd_has_section(argv):
    path, ver, af = argv[:3]
    _, rel = templates(load_release(af))
    t = open(path, encoding="utf-8").read()
    return 0 if released_span(t, rel, ver) is not None else 1


def has_version(text, ver):
    """True when text holds ver as a whole version: not inside a longer number (0.2.1 is not in 0.2.10, 10.2.1 or 0.2.1.4)."""
    return re.search(r"(?<![0-9])(?<![0-9]\.)" + re.escape(ver) + r"(?![0-9]|\.[0-9])", text) is not None


def cmd_has_version(argv):
    path, ver = argv[:2]
    try:
        text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return 1
    return 0 if has_version(text, ver) else 1


BULLET_RE = re.compile(r"^(?:[-*+]|[0-9]+\.) +(.*\S)")


def item_key(text):
    """What a notes file has to mention of a changelog item: the leading `backticked term` when the item starts with one, else its first
    three words (leading ** and trailing punctuation dropped)."""
    m = re.match(r"`([^`]+)`", text)
    if m:
        return m.group(1).strip()
    words = text.replace("**", "").split()[:3]
    return re.sub(r"[\s.,;:!?)]+$", "", " ".join(words))


def norm(text):
    return " ".join(text.lower().split())


def cmd_notes_missing(argv):
    """The items of a changelog section (its lines that start at the margin with -, *, + or N.) whose key the notes do not mention,
    compared without case and with the white space collapsed."""
    section, notes = argv[:2]
    sec = open(section, encoding="utf-8", errors="replace").read()
    have = norm(open(notes, encoding="utf-8", errors="replace").read())
    missing = []
    for line in sec.split("\n"):
        m = BULLET_RE.match(line)
        key = item_key(m.group(1)) if m else ""
        if key and norm(key) not in have and key not in missing:
            missing.append(key)
    print("\n".join(missing))
    return 1 if missing else 0


def refuse(name, why):
    sys.exit("qargi: %s: %s. Fix: make its .TH line read .TH NAME SECTION \"DATE\" \"NAME VERSION\", then start the release again." % (name, why))


def cmd_manpage(argv):
    path, name, ver, date, old = argv[:5]
    lines = open(path, encoding="utf-8").read().split("\n")
    for i, l in enumerate(lines):
        if l.startswith(".TH ") or l == ".TH":
            break
    else:
        refuse(name, "it has no .TH line, so the release cannot set its date and version")
    tok = re.findall(r'"[^"]*"|\S+', lines[i])
    if len(tok) < 5:
        refuse(name, "its .TH line has no date and source (version) fields, so the bump cannot update them")
    src = tok[4].strip('"')
    if old and old in src:
        src = src.replace(old, ver)
    else:
        m = list(re.finditer(r"\d+\.\d+\.\d+[\w.+-]*", src))
        if not m:
            refuse(name, "the source field of its .TH line (%s) carries no version, so the bump cannot update it" % tok[4])
        src = src[:m[-1].start()] + ver + src[m[-1].end():]
    tok[3] = '"%s"' % date
    tok[4] = '"%s"' % src
    lines[i] = " ".join(tok)
    write_whole(path, "\n".join(lines), encoding="utf-8")
    if date_of(lines[i]) != date or ver not in src:     # whatever the line looked like, a page that leaves here carries both
        refuse(name, "its date or version could not be set")
    return 0


def date_of(th_line):
    tok = re.findall(r'"[^"]*"|\S+', th_line)
    return tok[3].strip('"') if len(tok) > 3 else ""


def cmd_th_empty(argv):
    bad = 0
    for p in argv:
        try:
            txt = open(p, encoding="utf-8").read()
        except OSError:
            continue
        th = next((l for l in txt.split("\n") if l.startswith(".TH ")), None)
        if th is None:
            continue
        tok = re.findall(r'"[^"]*"|\S+', th)
        if len(tok) < 5 or not tok[3].strip('"').strip() or not tok[4].strip('"').strip():
            print(p)
            bad = 1
    return bad


FILE_MODES = ("100644", "100755")


def cmd_outside(argv):
    """[--dir DIR]... [PATH]...: the entries of `git diff-tree -r --no-renames --raw -z` on standard input that the cut does not cover. A path is covered when it is a
    PATH (the whole name: `VERSION/x` is not `VERSION`) or lies under a DIR (a directory, by prefix). An entry is outside too when it is a symlink or a gitlink on either
    side (mode 120000, 160000), or when its mode changes (including the executable bit). The names are printed one to a line; exit 1 when there is one."""
    paths, dirs, i = [], [], 0
    while i < len(argv):
        if argv[i] == "--dir" and i + 1 < len(argv):
            dirs.append(argv[i + 1].rstrip("/"))
            i += 2
            continue
        paths.append(argv[i].rstrip("/"))
        i += 1
    paths = [p for p in paths if p]
    dirs = [d for d in dirs if d]
    bad = []
    toks = sys.stdin.buffer.read().split(b"\0")
    i = 0
    while i < len(toks):
        meta = toks[i]
        i += 1
        if not meta.startswith(b":"):
            if meta:   # not the raw format: nothing can be judged, so whatever it names is outside
                bad.append(meta.decode("utf-8", "surrogateescape"))
            continue
        fields = meta[1:].decode("ascii", "replace").split()
        if i >= len(toks):
            bad.append("(unreadable entry)")
            break
        name = toks[i].decode("utf-8", "surrogateescape")
        i += 1
        old, new = (fields[0], fields[1]) if len(fields) >= 2 else ("?", "?")
        kinds_ok = all(m in FILE_MODES or m == "000000" for m in (old, new)) and (old == new or "000000" in (old, new))
        covered = name in paths or any(name.startswith(d + "/") for d in dirs)
        if not (covered and kinds_ok):
            bad.append(name)
    for name in bad:
        print(name)
    return 1 if bad else 0


def main(argv):
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, rest = argv[0], argv[1:]
    if cmd == "problems" and len(rest) == 1:
        try:
            rel = json.loads(rest[0])
        except ValueError:
            return 2
        found = problems(rel)
        print("\n".join(found))
        return 1 if found else 0
    if cmd == "changelog" and len(rest) in (5, 6):
        return cmd_changelog(rest)
    if cmd == "manpage" and len(rest) == 5:
        return cmd_manpage(rest)
    if cmd == "th-empty":
        return cmd_th_empty(rest)
    if cmd == "has-section" and len(rest) == 3:
        return cmd_has_section(rest)
    if cmd == "notes-missing" and len(rest) == 2:
        return cmd_notes_missing(rest)
    if cmd == "has-version" and len(rest) == 2:
        return cmd_has_version(rest)
    if cmd == "outside":
        return cmd_outside(rest)
    if cmd == "fragments":
        return cmd_fragments(rest)
    if cmd == "section-empty" and len(rest) == 3:
        return cmd_section_empty(rest)
    if cmd == "merged-section" and len(rest) == 6 and rest[5] in ("move", "refuse"):
        return cmd_merged_section(rest)
    print("qargi: release_layout.py: unknown command or wrong arguments: %s" % cmd, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""`qargi skill lint DIR [--name NAME]`: the check of one skill directory by the one strict reader of its front matter (lib/skill_meta.py check)
and the review an import gives it (lib/packs_check.py skill_review). It reads the directory and changes nothing, so it is open to a member,
which checks the skill draft it writes in its clone with it (the DONE of a skill draft's task: .qargi-drafts/skills/NAME).

  skill_lint.py DIR [--name NAME] [--json]

NAME is the intended pack name (default: the base name of DIR), which the front matter's name must equal. DIR must be a directory, not a
symbolic link. It prints the strict reader's findings (`FAIL FILE:LINE [RULE] text` or `NOTE ...`, then the counts), the refusal
skill-meta-invalid for the first finding that fails, the review's lines (the front matter, the text policy, nested records, the files, scripts,
URLs and network commands mentioned, secrets) and a last line `skill lint: ok` or `skill lint: fail`. Exit 0 when nothing fails (a NOTE is no
failure), 1 when the strict reader or the review fails, 2 on a usage error. It reads no library, state or project and writes nothing.

With --json standard output is the one document of kind qargi-skill-check (lib/skill_meta.py document: the strict reader's findings, ok true when none
fails) and nothing else. The refusal skill-meta-invalid for the first failing finding, and the lines of the review when it fails, go to standard error,
and the exit status is the same as without the option: 0 means the document is the whole answer, 1 that something failed (ok false, or the review)."""
import json
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

VERB = "skill lint"
USAGE = "usage: qargi skill lint DIR [--name NAME] [--json]\n"
LABEL = re.compile(r"[a-z][a-z0-9-]{0,40}\Z")


def directory_problem(path):
    """None when path is a directory (not followed if it is a link), else what it is."""
    try:
        st = os.lstat(path)
    except OSError as e:
        return "cannot be read (%s)" % (e.strerror or e)
    if stat.S_ISLNK(st.st_mode):
        return "a symbolic link"
    if not stat.S_ISDIR(st.st_mode):
        return "not a directory"
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    rest, name, as_json = [], None, False
    while argv:
        a = argv.pop(0)
        if a == "--json":
            as_json = True
        elif a == "--name":
            if not argv or name is not None:
                sys.stderr.write(USAGE)
                return 2
            name = argv.pop(0)
        elif a.startswith("-") and a != "-":
            sys.stderr.write(USAGE)
            return 2
        else:
            rest.append(a)
    if len(rest) != 1 or name == "":
        sys.stderr.write(USAGE)
        return 2
    root = rest[0]
    import packs_check as C
    import refusal
    import skill_meta
    why = directory_problem(root)
    if why:
        sys.stderr.write("qargi: %s: %s is %s; a skill is one directory with SKILL.md\n" % (VERB, C.esc(root), why))
        return 1
    if name is None:
        name = os.path.basename(os.path.abspath(root))
    findings = skill_meta.check(root, name)
    fails = [f for f in findings if f["severity"] == "fail"]
    if as_json:
        sys.stdout.write(json.dumps(skill_meta.document(name, findings), indent=2) + "\n")
    else:
        for f in findings:
            where = f["file"] if f["line"] is None else "%s:%d" % (f["file"], f["line"])
            sys.stdout.write(C.esc("%s %s [%s] %s" % (f["severity"].upper(), where, f["rule"], f["text"])) + "\n")
        sys.stdout.write("skill %s: %d fail, %d note\n" % (C.esc(name), len(fails), len(findings) - len(fails)))
    sys.stdout.flush()
    if fails:
        f = fails[0]
        pairs = [("verb", VERB), ("name", name if refusal.clean_text(name) else "?")]
        if refusal.clean_text(f["file"]):
            pairs.append(("file", f["file"]))
        if f["line"] is not None:
            pairs.append(("line", str(f["line"])))
        if LABEL.match(f["rule"]):
            pairs.append(("rule", f["rule"]))
        refusal.refuse("skill-meta-invalid", pairs)
    text, rc = C.skill_review(root, None, name)
    out = sys.stderr if as_json else sys.stdout        # with --json standard output holds the document alone
    rc = 1 if (rc or fails) else 0
    if not as_json or rc:
        out.write("== review\n" + text)
        out.write("skill lint: %s\n" % ("fail" if rc else "ok"))
    return rc


if __name__ == "__main__":
    sys.exit(main())

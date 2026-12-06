#!/usr/bin/env python3
"""`qargi tool lint FILE [--draft]`: the canonical review of one tool pack file, and with --draft the rules of a tool draft. It reads the one
file and changes nothing, so it is open to a member, which checks the draft it writes in its clone with it (the DONE of a tool draft's task).

  tool_lint.py FILE [--draft]

FILE is opened without following a link and must be a regular file of one name. The review is the one of lib/packs_check.py (tool_review): the
document's findings, write_ok, the tools and their policies, the endpoint, the vault bindings and the secrets, for a pack whose origin is not
recorded (a tool that would run unattended needs a recorded listing). With --draft the rules every tool draft starts with, from a member, a
registry or any other source (draft_problems): no vault binding (draft-binding), no write_ok (draft-write-ok) and every policy always_ask
(draft-policy); each one broken is printed as its refusal. The owner adds a binding or raises a policy afterwards by an edit and a seal, whose
review shows the change. Exit 0 when nothing fails, 1 when the review or a draft rule fails, 2 on a usage error.

Library: draft_problems(doc) -> the codes of the draft rules the document breaks, in the order above; lib/packs_run_draft.py refuses an import
from a run with the first of them."""
import os
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DRAFT_CODES = ("draft-binding", "draft-write-ok", "draft-policy")
VERB = "tool lint"


def draft_problems(doc):
    """The codes of the draft rules the tool document doc (a decoded JSON object) breaks: vault_ids holds anything but an empty list or null
    (draft-binding), write_ok is there with any value but false or null (draft-write-ok), a tool's policy is anything but always_ask
    (draft-policy). A document that is not an object, or whose tools are not a map, is left to the review, which fails it."""
    if not isinstance(doc, dict):
        return []
    found = []
    if "vault_ids" in doc and doc["vault_ids"] not in (None, False, []):
        found.append("draft-binding")
    if "write_ok" in doc and doc["write_ok"] not in (None, False):
        found.append("draft-write-ok")
    tools = doc.get("tools")
    if isinstance(tools, dict) and any(v != "always_ask" for v in tools.values()):
        found.append("draft-policy")
    return found


def tool_name(path, doc):
    """The name the messages give the tool: its document's name when that is a pack name, else the file's name without .tool.json or .json."""
    import packs_check as C
    n = doc.get("name") if isinstance(doc, dict) else None
    if isinstance(n, str) and C.TOOL_NAME.match(n):
        return n
    base = os.path.basename(path)
    for suffix in (".tool.json", ".json"):
        if base.endswith(suffix) and len(base) > len(suffix):
            return base[:-len(suffix)]
    return base


def plain_file(path):
    """None when path is a regular file of one name (not followed if it is a link), else what it is."""
    try:
        st = os.lstat(path)
    except OSError as e:
        return "cannot be read (%s)" % (e.strerror or e)
    if stat.S_ISLNK(st.st_mode):
        return "a symbolic link"
    if not stat.S_ISREG(st.st_mode):
        return "not a regular file"
    if st.st_nlink != 1:
        return "a file with a second name (a hard link)"
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    draft = "--draft" in argv
    args = [a for a in argv if a != "--draft"]
    if len(args) != 1 or args[0].startswith("-") or argv.count("--draft") > 1:
        sys.stderr.write("usage: qargi tool lint FILE [--draft]\n")
        return 2
    path = args[0]
    import packs_check as C
    import refusal
    why = plain_file(path)
    if why:
        sys.stderr.write("qargi: %s: %s is %s; a tool pack is one regular file\n" % (VERB, C.esc(path), why))
        return 1
    text, rc = C.tool_review(path, None, tl=None, origin=None)
    sys.stdout.write(text)
    sys.stdout.flush()
    doc = C.read_tool(path)
    if draft:
        name = tool_name(path, doc)
        if not refusal.clean_text(name):
            name = "?"
        for code in draft_problems(doc):
            # a literal refusal.refuse("CODE", ...) for each code (the lint of lib/refusal.py reads them)
            if code == "draft-binding":
                refusal.refuse("draft-binding", [("verb", VERB), ("tool", name)])
            elif code == "draft-write-ok":
                refusal.refuse("draft-write-ok", [("verb", VERB), ("tool", name)])
            else:
                refusal.refuse("draft-policy", [("verb", VERB), ("tool", name)])
            rc = 1
    sys.stdout.write("tool lint: %s%s\n" % ("fail" if rc else "ok", " (draft)" if draft else ""))
    return 1 if rc else 0


if __name__ == "__main__":
    sys.exit(main())

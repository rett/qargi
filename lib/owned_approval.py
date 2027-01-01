#!/usr/bin/env python3
"""The approved copy of the project answer runs.owned_refs (STATE/approved/owned-refs.json), and the one rule that reads the answer as it is today.

  owned_approval.py record NAME | forget NAME | has NAME | live NAME REPO | nameable | match PATTERNS [--base BRANCH]...
A member without the sandbox can write the answers file, so today's answer counts only while it equals the copy, project id, repository and configuration
directory included. Such a member can write the copy too: it guards against an import and a stray edit, not against a
member that means harm. Exit: has and forget 1 for no copy; record 1 without stored answers or a valid
list of patterns, 2 in a member's run; 3 when the store cannot be read; 64 usage."""
import json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import approved_store
import journal_keys
import owned_refs
import paths

WHAT = "the approved copies of runs.owned_refs"
STORE = os.path.join("approved", "owned-refs.json")
DAMAGED = 3
NAME = re.compile(r"[a-z][a-z0-9]{0,23}")
PROJECT_ID = re.compile(r"[0-9a-f]{32}")
# never covered: the namespaces git gives a meaning, and qargi's own
NEVER = ("heads", "tags", "remotes", "replace", "notes", "stash", "bisect", "original", "worktree", "rewritten", "qargi", "check-record")


def store(state=None):
    return os.path.join(state or paths.state(), STORE)


def never(ref):
    parts = ref.split("/")
    return len(parts) < 3 or parts[0] != "refs" or parts[1].lower() in NEVER


def usable(patterns):
    return [p for p in patterns[:owned_refs.MAX_PATTERNS] if not owned_refs.pattern_problem(p) and not never(p)]


def match(patterns, name, bases=()):
    return None if never(name) else owned_refs.match(usable(patterns), name, (), bases)


def stored(name):
    """None also when they cannot be read."""
    try:
        with open(os.path.join(paths.conf(), "projects", name + ".json"), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError, RecursionError):
        return None
    return doc if isinstance(doc, dict) else None


def bound(doc):
    """What a copy is recorded for, or (None, why)."""
    pid = doc.get("id")
    if not isinstance(pid, str) or not PROJECT_ID.fullmatch(pid):
        return None, "the project has no id"
    repo = doc.get("repo")
    path = repo.get("path") if isinstance(repo, dict) else None
    path = os.path.expanduser("~") + path[1:] if isinstance(path, str) and (path == "~" or path.startswith("~/")) else path
    common = journal_keys.git_common(path, journal_keys.PATH_ENV) if isinstance(path, str) and os.path.isabs(path) else None
    if not common:
        return None, "its repo.path is not a repository"
    return {"conf": os.path.realpath(paths.conf()), "id": pid, "repo": common}, ""


def set_text(name, doc):
    """A project with no id gets one first: nothing would tell it from a later project of its name."""
    pid = doc.get("id")
    first = "" if isinstance(pid, str) and PROJECT_ID.fullmatch(pid) else "qargi project id %s, then " % name
    return "%sqargi project set %s runs.owned_refs JSON (qargi help local clean)" % (first, name)


def tied(doc):
    def of(*keys):
        v = doc
        for k in keys:
            v = v.get(k) if isinstance(v, dict) else None
        return v
    return json.dumps([of("runs", "owned_refs") or None, of("id"), of("repo", "path")], sort_keys=True)


def withdraw(name, old, new, state=None):
    """Call before storing answers that are not the lead's project set (qargi import, lead state import); old and new may be None. A later import of the answers
approved once must not bring the approval back. Damaged or OSError: the copy may still be there, so the answers must not be stored."""
    if old is not None and new is not None and tied(old) == tied(new):
        return ""
    if not approved_store.update(store(state), name, None, WHAT):
        return ""
    return ("the approved copy of runs.owned_refs of %s is removed: a plain local clean of a finished run uses the answer only after qargi project set %s runs.owned_refs"
            % (name, name))


def names(value):
    return isinstance(value, list) and all(isinstance(x, str) for x in value)


def live(name, repo, doc):
    """(patterns, why); doc None: no stored answers."""
    if doc is None:
        return [], ""
    approve = "; if you know every ref the answer names as the refs of another tool, approve it: " + set_text(name, doc)
    now = owned_refs.from_answers(doc)[0]
    if not names(now) or not now:
        return [], ""
    try:
        entry = approved_store.get(store(), name, WHAT)
    except approved_store.Damaged as e:
        return [], str(e)
    if entry is None:
        return [], "the lead has not approved it" + approve
    here, why = bound(doc)
    if here is None:
        return [], why + approve
    if entry.get("patterns") != now:
        return [], "it differs from the copy the lead approved" + approve
    if any(entry.get(k) != here[k] for k in here):
        return [], "it was approved for another project, repository or configuration" + approve
    if journal_keys.git_common(repo, journal_keys.PATH_ENV) != here["repo"]:
        return [], "the project's repo.path is not the repository of the run"
    return usable(now), ""


def record(name, patterns):
    import marshal_refs
    import procenv
    if marshal_refs.in_member_run():
        print("qargi: the approval of runs.owned_refs is not available in a member run: propose the pattern in your report", file=sys.stderr)
        return 2
    doc = stored(name)
    if not NAME.fullmatch(name) or doc is None or not names(patterns):
        print("qargi: runs.owned_refs of %s cannot be approved: no stored answers, or not a list of patterns" % name, file=sys.stderr)
        return 1
    here, why = bound(doc) if patterns else (None, "")
    if here is None:
        approved_store.update(store(), name, None, WHAT)
        if why:
            print("not approved for the clean of finished runs: %s. Next: %s"
                  % (why, set_text(name, doc) if why == "the project has no id" else "set repo.path to it, then set runs.owned_refs again"))
        return 0
    approved_store.update(store(), name, dict(here, patterns=patterns, at=procenv.now(), by="set"), WHAT)
    ok = usable(patterns)
    rest = [p for p in patterns if p not in ok]
    if ok:
        print("approved: a plain qargi local clean of a finished run on %s accepts changes of %s"
              % ("".join(c if c.isprintable() else "?" for c in here["repo"]), ", ".join(ok)))
    if rest:
        print("only for runs prepared from now on: %s" % ", ".join(rest))
    return 0


def main(argv):
    verb, args = (argv[1] if len(argv) > 1 else ""), argv[2:]
    try:
        if verb == "record" and len(args) == 1:
            return record(args[0], json.load(sys.stdin))
        if verb == "forget" and len(args) == 1:
            return 0 if approved_store.update(store(), args[0], None, WHAT) else 1
        if verb == "has" and len(args) == 1:
            return 0 if approved_store.get(store(), args[0], WHAT) is not None else 1
        if verb == "live" and len(args) == 2:
            doc = stored(args[0]) if NAME.fullmatch(args[0]) else None
            patterns, why = live(*args, doc)
            print(json.dumps({"patterns": patterns, "why": why, "set": "" if doc is None else set_text(args[0], doc)}))
            return 0
        if verb == "nameable" and not args:
            print(sum(not never(os.fsdecode(n)) for n in sys.stdin.buffer.read().split(b"\n") if n))
            return 0
        if verb == "match" and args and len(args) % 2 == 1 and all(a == "--base" for a in args[1::2]):
            patterns = json.loads(args[0])
            for raw in sys.stdin.buffer.read().removesuffix(b"\n").split(b"\n"):
                print(match(patterns, os.fsdecode(raw), args[2::2]) or "-")
            return 0
    except approved_store.Damaged as e:
        print("qargi: %s" % e, file=sys.stderr)
        return DAMAGED
    except (OSError, ValueError, RecursionError) as e:
        print("qargi: runs.owned_refs: %s" % e, file=sys.stderr)
        return DAMAGED
    print("usage: owned_approval.py record|forget|has NAME | live NAME REPO | nameable | match PATTERNS [--base BRANCH]...", file=sys.stderr)
    return 64


if __name__ == "__main__":
    sys.exit(main(sys.argv))

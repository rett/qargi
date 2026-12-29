"""Whose call it is, for `qargi __guard --managed` (docs/members-and-providers/README.md, Where only managed hooks run)."""
import collections
import json
import os
import re
import stat

import paths

Member = collections.namedtuple("Member", "name project roles cls")
PROJECT = re.compile(r"[a-z][a-z0-9]{0,23}\Z")
ROLE = re.compile(r"[a-z][a-z0-9-]*\Z")


class Unresolved(Exception):
    def __init__(self, text, code="member-managed-record"):
        super().__init__(text)
        self.code = code


def shown(value):
    text = json.dumps(value)
    return text if len(text) <= 80 else text[:77] + "..."


def read_json(path, what):
    try:                                                 # a pipe would hold the hook until its timeout, and the runtime then lets the call through
        with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), encoding="utf-8") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise ValueError("it is no regular file")
            doc = json.load(f)
        if not isinstance(doc, dict):
            raise ValueError("it is not a JSON object")
        return doc
    except (OSError, ValueError, RecursionError) as e:
        raise Unresolved("%s cannot be read (%s)" % (what, " ".join(str(getattr(e, "strerror", None) or e).split())[:120] or type(e).__name__))


def registered(name):
    doc = read_json(os.path.join(paths.conf(), "agents.json"), "the registry of members (agents.json)")
    projects = doc.get("projects")
    if doc.get("schema") != 2 or not isinstance(projects, dict) or not all(isinstance(ms, dict) for ms in projects.values()):
        raise Unresolved("the registry of members (agents.json) is not in the current shape")
    return {p: ms[name] for p, ms in projects.items() if name in ms}


def places(project):
    # Not the worktrees git lists: that list lies in the repository, where a member may be able to write.
    doc = read_json(os.path.join(paths.conf(), "projects", project + ".json"), "the answers of project %s" % project)
    repo, trees = doc.get("repo"), doc.get("worktrees")
    root = trees.get("root") if isinstance(trees, dict) else None
    named = (repo.get("path") if isinstance(repo, dict) else None, root or os.path.join(paths.state(), "worktrees", project))
    return [os.path.realpath(p) for p in (os.path.expanduser(p) for p in named if isinstance(p, str)) if os.path.isabs(p)]


def projects():
    try:
        return {f[:-5] for f in os.listdir(os.path.join(paths.conf(), "projects")) if f.endswith(".json") and not f.startswith(".")}
    except OSError as e:
        raise Unresolved("the answers of the projects cannot be read (%s)" % e.strerror)


def session_project(hook):
    # Never the cwd of the call or of this process, which follow the member's cd, nor a run, which the call names.
    var = hook.get("project_dir_env")
    if not var:
        raise Unresolved("the runtime's definition names no variable for the directory of the session (barrier.hook.project_dir_env)", "member-managed-hook")
    here = os.environ.get(var) or ""
    if not os.path.isabs(here):
        raise Unresolved("%s, which names the directory the session was started in, is not set to an absolute path in the environment of the hook" % var,
                         "member-managed-hook")
    here = os.path.realpath(here)
    found = {}
    for p in projects():
        for place in places(p):
            if here == place or here.startswith(place.rstrip("/") + "/"):
                found.setdefault(len(place), set()).add(p)
    return here, sorted(found[max(found)]) if found else []


def resolve(hook, data, runtime, pointer):
    if not hook.get("member_pointer"):
        raise Unresolved("the definition of the runtime %s does not say where its hook names the member (barrier.hook.member_pointer)" % runtime, "member-managed-hook")
    try:
        name = pointer(data, hook["member_pointer"])
    except TypeError:
        name = None
    if not isinstance(name, str) or not name:
        raise Unresolved("the hook's input names no member (%s is missing, empty or no text)" % hook["member_pointer"], "member-managed-hook")
    found = registered(name)
    if not found:
        raise Unresolved("no project has a member %s, so nothing says what it may do" % shown(name), "member-managed")
    if not all(PROJECT.match(p) for p in found):
        raise Unresolved("the registry of members gives %s a project with no valid name" % shown(name))
    # For a name of one project too: its own project may have renamed or removed the member that calls.
    here, near = session_project(hook)
    if len(near) != 1 or near[0] not in found:
        raise Unresolved("the directory the session was started in (%s) belongs to %s, and the member %s is one of %s"
                         % (shown(here), "no registered project" if not near else "project " + near[0] if len(near) == 1 else "more than one project (%s)" % ", ".join(near),
                            shown(name), ", ".join(sorted(found))), "member-managed-shared" if len(near) > 1 else "member-managed")
    project = near[0]
    record = found[project]
    roles = record.get("roles") if isinstance(record, dict) else None
    if not (isinstance(roles, list) and roles and all(isinstance(r, str) and ROLE.match(r) for r in roles)):
        raise Unresolved("the registry of members gives %s of project %s no valid roles" % (shown(name), project))
    renders_on(record.get("provider"), runtime, name, project)
    return Member(name, project, tuple(roles), class_of(roles))


def renders_on(provider, runtime, name, project):
    if provider == runtime:
        return
    import provider as P
    try:
        if isinstance(provider, str) and P.member_runtime(provider, project) == runtime:
            return
    except P.ProviderError:
        pass
    raise Unresolved("the member %s of project %s is not a member of the runtime %s" % (shown(name), project, runtime))


def class_of(roles):
    # As member_class of lib/agent.sh, but a role that cannot be read refuses: role_class reads its class as write then.
    import role
    classes = set()
    for r in roles:
        try:
            d = role.role_dir(r)
        except Exception:
            d = None
        if d is None:
            raise Unresolved("the role %s cannot be read, so the class of the member is not known" % r)
        cls = read_json(os.path.join(d, "role.json"), "the role %s" % r).get("class", "write")
        if not isinstance(cls, str):
            raise Unresolved("the role %s has no valid class" % r)
        classes.add(cls)
    return "read-only" if classes == {"read-only"} else ""

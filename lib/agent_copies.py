#!/usr/bin/env python3
"""User-level copies of members, and worktrees that have no project agents: what `qargi agent list` and `qargi doctor` say of them. Read only.

A runtime that keeps agent files (resources.agents in its definition: project_dir, user_dir) may load the file of its user-level directory
in a session that has no project-level agent of its own, a git worktree of a project included. The members
qargi registers live in the project (agents.json records the file of each), and qargi never writes to the user-level directory; a file there
that bears a member's name was left by qargi's old flat registry (or put there by hand) and can drift from the member file (an older model, an
older guard matcher) without anyone seeing it.

  agent_copies.py warn MEMBERS_FILE [PROJECT]     the warning lines of `agent list` (on standard output; nothing when there is nothing to say)

copies() gives the files as data for the doctor (lib/doctor.py check_user_agents). Every path comes from the
definitions of the runtimes (provider.composed: resources.agents.user_dir and project_dir, renderers.agent), never from a constant here. Nothing is
written, nothing is removed, and a member, a project or a runtime that cannot be read is left out."""
import json, os, shlex, subprocess, sys  # noqa: E401

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import provider as P  # noqa: E402

GIT_SECS = 20          # git worktree list that does not answer in this time says nothing
SHOWN = 3              # worktrees named in one line


def clean(v, n=300):
    s = "".join(c if c.isprintable() else "?" for c in str(v).strip())
    return s if len(s) <= n else s[:n - 1] + "…"


def members_of(members_file):
    """[(project, name, record)] of agents.json, in the order of the file; [] when there is none or it cannot be read."""
    try:
        with open(members_file, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    projects = doc.get("projects") if isinstance(doc, dict) else None
    for project, ms in (projects.items() if isinstance(projects, dict) else ()):
        for name, rec in (ms.items() if isinstance(ms, dict) else ()):
            if isinstance(rec, dict):
                out.append((project, name, rec))
    return out


def agents_of(prov, project):
    """(runtime, resources.agents) of the runtime that renders the members of PROV in PROJECT: PROV itself when its (composed) definition has a member
    renderer, else the one local runtime of the family PROV names that does (as lib/agent.sh render_runtime picks it); None when there is none or
    its definition keeps no agent files."""
    def has(n):
        try:
            doc = P.composed(n, "local", project)
        except P.ProviderError:
            return None
        ag = (doc.get("resources") or {}).get("agents")
        if isinstance(ag, dict) and ag.get("project_dir") and (doc.get("renderers") or {}).get("agent"):
            return ag
        return None
    ag = has(prov)
    if ag:
        return prov, ag
    try:
        others = [n for n in P.names() if n != prov and P.definition(n, "local").get("family") == prov]
    except P.ProviderError:
        return None
    for n in others:
        ag = has(n)
        if ag:
            return n, ag
    return None


def user_directory(user_dir, home):
    """The user-level directory the definition names (~/... below the home, or an absolute path), or None."""
    if not isinstance(user_dir, str) or not user_dir:
        return None
    if user_dir.startswith("~/") and len(user_dir) > 2:
        return os.path.join(home, user_dir[2:])
    return user_dir if os.path.isabs(user_dir) else None


def provider_of_member(project, rec, conf):
    prov = rec.get("provider")
    if isinstance(prov, str) and prov:
        return prov
    answers = P.project_answers(project, conf)
    try:
        return P.provider_of(answers, "local", project) if answers else None
    except P.ProviderError:
        return None


def read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def copies(members, conf, home, only_project=None):
    """[{path, name, runtime, entries: [{project, file, state}]}]: the user-level files that bear the name of a registered member (the name the
    render recorded, else NAME and the runtime's extension). A file is reported when it is a member of ONLY_PROJECT's (every project's when
    None); each entry compares it with the member file of every project that holds a member of that file's name: state equal, differs or
    unreadable (the member file is gone)."""
    groups = {}
    for project, name, rec in members:
        prov = provider_of_member(project, rec, conf)
        found = agents_of(prov, project) if prov else None
        if not found:
            continue
        runtime, ag = found
        base = user_directory(ag.get("user_dir"), home)
        rel = (rec.get("render") or {}).get("path") if isinstance(rec.get("render"), dict) else None
        if not (isinstance(rel, str) and rel and "/" not in rel and not rel.startswith(".")):
            rel = name + (ag.get("ext") or "")
        if not base or not rel or rel in (".", ".."):
            continue
        g = groups.setdefault(os.path.join(base, rel), {"path": os.path.join(base, rel), "name": name, "runtime": runtime, "entries": [], "shown": False})
        g["entries"].append({"project": project, "file": rec.get("file") if isinstance(rec.get("file"), str) else "", "name": name})
        g["shown"] = g["shown"] or only_project in (None, "", project)
    out = []
    for g in groups.values():
        if not g["shown"] or not os.path.isfile(g["path"]):
            continue
        mine = read(g["path"])
        if mine is None:
            continue
        for e in g["entries"]:
            theirs = read(e["file"]) if e["file"] else None
            e["state"] = "unreadable" if theirs is None else "equal" if theirs == mine else "differs"
        out.append({"path": g["path"], "name": g["name"], "runtime": g["runtime"], "entries": g["entries"]})
    return sorted(out, key=lambda c: c["path"])


def phrase(e):
    what = {"equal": "is equal to", "differs": "differs from", "unreadable": "cannot be compared with"}[e["state"]]
    return "%s the member file %s of project %s%s" % (what, clean(e["file"], 200) or "(none recorded)", clean(e["project"], 80),
                                                   " (not readable)" if e["state"] == "unreadable" else "")


def sources(c, project=None):
    """[(project, file)]: the member files the copy C could be refreshed from, one per distinct file: the requested project's own when PROJECT is
    given (never another project's), else every project's that holds the member."""
    out = []
    for e in c["entries"]:
        if e["file"] and (not project or e["project"] == project) and e["file"] not in [f for _p, f in out]:
            out.append((e["project"], e["file"]))
    return out


def how_to(c, project=None):
    """The two ways out as commands the user runs (nothing is run for them): the member file is the project's, the copy is the user's. A listing
    scoped to PROJECT refreshes from that project's file only; an unscoped one whose projects hold different files names no refresh command (see
    sources())."""
    path = c["path"]
    found = sources(c, project)
    member = found[0][1] if len(found) == 1 else ""
    bak = path + ".bak"
    refresh = "cp -p %s %s && cp %s %s" % (shlex.quote(path), shlex.quote(bak), shlex.quote(member), shlex.quote(path)) if member else ""
    aside = "mv %s %s" % (shlex.quote(path), shlex.quote(bak))
    return refresh, aside


def choices(c, project=None):
    """The ambiguity text for a copy whose member files differ by project (and the listing is not scoped to one), else ''."""
    found = sources(c, project)
    if len(found) < 2:
        return ""
    return "; ".join("project %s has %s" % (clean(p, 80), clean(f, 200)) for p, f in found)


def copy_line(c, project=None):
    refresh, aside = how_to(c, project)
    pick = choices(c, project)
    return ("qargi: warning: the user-level agent file %s has the name of the member %s and %s; a session of %s can load it where the project has no agents of its own "
            "(a git worktree of the project, for one), so it drifts from the member file unseen (an older model, an older guard matcher). Nothing was changed: %s"
            "or move it aside (%s)") % (
        clean(c["path"], 300), clean(c["name"], 80), "; ".join(phrase(e) for e in c["entries"]), clean(c["runtime"], 60),
        "back it up and refresh it from the member file (%s), " % refresh if refresh
        else "the member files differ by project (%s), so no copy command is given: list one project (qargi agent list --project NAME) for its own, " % pick if pick else "",
        aside)


def worktrees_of(repo):
    """The directories of the linked git worktrees of REPO (git worktree list), other than REPO itself and the ones whose directory is gone; [] when
    git cannot say."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") or k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")}
    try:
        r = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain", "-z"], capture_output=True, timeout=GIT_SECS, env=env,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    here, out = os.path.realpath(repo), []
    for f in r.stdout.split(b"\0"):
        if f.startswith(b"worktree "):
            d = os.fsdecode(f[len(b"worktree "):])
            if os.path.isdir(d) and os.path.realpath(d) != here:
                out.append(d)
    return out


def bare_worktrees(members, conf, only_project=None):
    """[{project, runtime, dir, link, repo, worktrees}]: for each project (ONLY_PROJECT's, or every one) that has members of a runtime that loads agents per
    project, the linked git worktrees of its repository that have no such directory (resources.agents.project_dir). Reports only."""
    seen, out = set(), []
    for project, _name, rec in members:
        if only_project and project != only_project:
            continue
        prov = provider_of_member(project, rec, conf)
        found = agents_of(prov, project) if prov else None
        if not found:
            continue
        runtime, ag = found
        key = (project, ag["project_dir"])
        if key in seen:
            continue
        seen.add(key)
        answers = P.project_answers(project, conf) or {}
        repo = (answers.get("repo") or {}).get("path") if isinstance(answers.get("repo"), dict) else ""
        repo = os.path.expanduser(repo) if isinstance(repo, str) else ""
        if not repo or not os.path.isdir(repo):
            continue
        rel = ag["project_dir"]
        if rel.startswith(("/", "~")) or ".." in rel.split("/"):
            continue
        missing = [d for d in worktrees_of(repo) if not os.path.isdir(os.path.join(d, rel))]
        if missing:
            link = ((ag.get("link") or {}).get("project") or "none") if isinstance(ag.get("link"), dict) else "none"
            out.append({"project": project, "runtime": runtime, "dir": rel, "link": link, "repo": repo, "worktrees": sorted(missing)})
    return out


def worktree_line(w):
    shown = ", ".join(clean(d, 200) for d in w["worktrees"][:SHOWN])
    more = len(w["worktrees"]) - SHOWN
    one = len(w["worktrees"]) == 1
    if w["link"] != "none":
        fix = "run `qargi project link %s --resource agents` inside %s to link them" % (w["project"], "it" if one else "each")
    else:
        fix = "the member files of the project are in %s: copy them there, or start the session in the checkout" % clean(os.path.join(w["repo"], w["dir"]), 200)
    return ("qargi: warning: project %s: the git worktree%s %s%s ha%s no %s, so a session of %s started there loads none of the project's members. "
            "Nothing was changed: %s") % (
        clean(w["project"], 80), "" if one else "s", shown, " and %d more" % more if more > 0 else "", "s" if one else "ve", clean(w["dir"], 80),
        clean(w["runtime"], 60), fix)


def lines(members_file, project=None):
    """The warning lines `agent list` prints (a copy first, then a worktree) for the members of PROJECT, or of every project."""
    conf = os.path.dirname(os.path.abspath(members_file))
    members = members_of(members_file)
    home = os.path.expanduser("~")
    scope = [m for m in members if not project or m[0] == project]
    out = [copy_line(c, project) for c in copies(members, conf, home, project)]
    out += [worktree_line(w) for w in bare_worktrees(scope, conf, project)]
    return out


def main(argv):
    if len(argv) in (2, 3) and argv[0] == "warn":
        try:
            for line in lines(argv[1], argv[2] if len(argv) == 3 else None):
                print(line)
        except (P.ProviderError, OSError, ValueError, KeyError, TypeError):
            return 0          # a listing never fails for the sake of a warning
        return 0
    print("usage: agent_copies.py warn MEMBERS_FILE [PROJECT]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

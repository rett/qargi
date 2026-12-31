#!/usr/bin/env python3
"""project_remove.py scan NAME: what `qargi project remove NAME` plans and what holds it back, as one JSON object; read only (lib/project.sh removes).

Holds come in a fixed order, each with its code of lib/refusals.json. What is there but cannot be read is a hold too (project-remove-unreadable), so a plan
that says nothing holds it back has read everything that could; a missing source holds nothing."""
import calendar
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths

NAME_RE = re.compile(r"^[a-z][a-z0-9]{0,23}$")
FMT = "%Y-%m-%dT%H:%M:%SZ"
CTRL = re.compile(r"[\x00-\x1f\x7f]")
MAX = 200                       # refusal.py VALUE_MAX: a longer text is cut, so the path to fix comes first in it
GIT_TIMEOUT = 20
NOTHING_LINKED = 4              # project_link.py plan --empty-status
NO_RUNTIME = 2                  # project_link.py: provider.NoProvider


def text(s):
    return CTRL.sub("?", str(s))[:MAX]


class Unreadable:
    def __init__(self):
        self.items = []

    def add(self, what, fix):
        self.items.append((text(what), text(fix)))


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        return None


def git(repo, *args):
    """None when git is not there, fails or takes too long."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    try:
        r = subprocess.run(["git", "-C", repo] + list(args), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                           env=env, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace").splitlines() if r.returncode == 0 else None


def is_repo(path):
    """A checkout or a bare repository."""
    return os.path.exists(os.path.join(path, ".git")) or (os.path.isfile(os.path.join(path, "HEAD")) and os.path.isdir(os.path.join(path, "objects")))


def repo_of(answers):
    p = (answers.get("repo") or {}).get("path") if isinstance(answers.get("repo"), dict) else ""
    p = os.path.expanduser(p) if isinstance(p, str) else ""
    return p if p and os.path.isdir(p) else ""


def inside(path, repo):
    if not path or not repo:
        return False
    root = os.path.realpath(repo)
    return os.path.realpath(path).startswith(root.rstrip(os.sep) + os.sep)


def members_of(conf, name, repo):
    """The hash is of the raw record, not of the cleaned text the plan shows: a changed record is a changed token."""
    doc = load(os.path.join(conf, "agents.json"), {})
    if doc is None or not isinstance(doc, dict):
        sys.exit("qargi: %s cannot be read as the members file; nothing was planned" % os.path.join(conf, "agents.json"))
    projects = doc.get("projects", {}) if doc else {}
    mine = projects.get(name) if isinstance(projects, dict) else None
    sha = hashlib.sha256(json.dumps(mine, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest() if mine is not None else ""
    out = []
    for n in sorted(mine or {}):
        rec = mine[n] if isinstance(mine[n], dict) else {}
        f = rec.get("file") if isinstance(rec.get("file"), str) else ""
        rp = (rec.get("render") or {}).get("path") if isinstance(rec.get("render"), dict) else ""
        copy = ""
        # a path that leaves config/agents/NAME is no copy of ours
        if isinstance(rp, str) and rp and not os.path.isabs(rp) and not {"", ".", ".."} & set(rp.split("/")):
            copy = os.path.join(conf, "agents", name, rp)
        out.append({"name": text(n), "roles": [text(r) for r in rec.get("roles", []) if isinstance(r, str)] if isinstance(rec.get("roles"), list) else [],
                    "file": text(f), "file_raw": f, "file_exists": bool(f) and os.path.isfile(f), "in_repo": inside(f, repo), "copy": text(copy), "copy_exists": bool(copy) and os.path.isfile(copy)})
    return out, sha


def features(repo, bad):
    if not repo or not is_repo(repo):
        return []
    out = git(repo, "for-each-ref", "--format=%(refname)", "refs/heads/feature/*")      # the full name: a tag of the same name changes a branch's short one
    if out is None:
        bad.add("%s: git for-each-ref failed or took over %d s" % (repo, GIT_TIMEOUT),
                "make git for-each-ref refs/heads/feature/* work in %s" % repo)
        return []
    return sorted(b[len("refs/heads/feature/"):] for b in out if b.startswith("refs/heads/feature/"))


def runs(state, name, repo, bad):
    """The last line of a run is the run's."""
    last = {}
    path = os.path.join(state, "local-runs.jsonl")
    skipped = 0
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    skipped += 1
                    continue
                if isinstance(r, dict) and isinstance(r.get("run"), str) and r["run"]:
                    last[r["run"]] = r
    except FileNotFoundError:
        return []
    except OSError as e:
        bad.add("%s: the registry of runs (%s)" % (path, e.strerror or type(e).__name__), "qargi local list reads it: make %s readable" % path)
        return []
    if skipped:
        bad.add("%s: %d line(s) of the registry are not JSON" % (path, skipped),
                "qargi local list names the lines: repair or remove them in %s" % path)
    rp = os.path.realpath(repo) if repo else ""
    out = []
    for run, r in last.items():
        mine = r.get("project") == name or (rp and isinstance(r.get("repo"), str) and r["repo"] and os.path.realpath(r["repo"]) == rp)
        if mine and not r.get("cleaned") and not r.get("closed"):
            out.append(text(run))
    return sorted(out)


def now():
    v = os.environ.get("QARGI_MARSHAL_NOW")
    try:
        return int(float(v)) if v else int(time.time())
    except ValueError:
        return int(time.time())


def listing(path, what, fix, bad):
    """[] when the directory is missing; one that cannot be listed goes to bad."""
    try:
        return sorted(os.listdir(path))
    except FileNotFoundError:
        return []
    except OSError as e:
        bad.add("%s: %s (%s)" % (path, what, e.strerror or type(e).__name__), fix)
        return []


def leases(state, name, ttl, bad):
    """A lease whose time cannot be read counts as live."""
    fdir = os.path.join(state, "features")
    out = []
    entries = listing(fdir, "the marshal records", "qargi marshal status --project %s reads it: make %s readable" % (name, fdir), bad)
    pat = re.compile(r"^%s-([a-z0-9]+(?:-[a-z0-9]+)*)\.json$" % re.escape(name))
    for fn in entries:
        m = pat.match(fn)
        if not m:
            continue
        rec = load(os.path.join(fdir, fn), None)
        if not isinstance(rec, dict):
            out.append(text(m.group(1)))
            continue
        ld = rec.get("lead")
        if not (isinstance(ld, dict) and ld.get("id")) or rec.get("status") in ("finished", "abandoned"):
            continue
        try:
            age = now() - calendar.timegm(time.strptime(rec.get("renewed_at"), FMT))
        except (TypeError, ValueError):
            out.append(text(m.group(1)))
            continue
        if age < ttl * 60:
            out.append(text(m.group(1)))
    return out


def marshal_files(state, name):
    return [p for p in (os.path.join(state, "marshal", name + ext) for ext in (".enabled", ".remote", ".signers")) if os.path.lexists(p)]


def suite_signers(state, name, bad):
    """None when there is none. Of a symbolic link the hash is of what it says, since the link itself is what goes."""
    p = os.path.join(state, "marshal", name + ".suite-signers")
    try:
        if os.path.islink(p):
            data = b"link " + os.fsencode(os.readlink(p))
        else:
            with open(p, "rb") as f:
                data = f.read()
    except FileNotFoundError:
        return None
    except OSError as e:
        bad.add("%s: the signers of the whole-suite runs (%s)" % (p, e.strerror or type(e).__name__), "make %s a readable file, or remove it" % p)
        return None
    return {"path": text(p), "sha": hashlib.sha256(data).hexdigest()}


def shared(state, name, bad):
    """The leases of a shared refs backend are in refs of the remote, so they cannot be read here, and that holds the removal."""
    sw = os.path.join(state, "marshal", name + ".enabled")
    if not os.path.lexists(sw):
        return
    doc = load(sw, None)
    if isinstance(doc, dict) and doc.get("backend") == "local":
        return
    bad.add("%s: the shared refs backend of %s (its leases are in refs of the remote)" % (sw, name),
            "qargi marshal status --project %s shows them; release each (qargi marshal release FEATURE --project %s), then qargi marshal disable --project %s" % (name, name, name))


def cuts(state, name, bad):
    rdir = os.path.join(state, "release")
    out = []
    prefix, suffix = name + "-", ".cut.json"
    for fn in listing(rdir, "the release cut records", "qargi release status --project %s reads it: make %s readable" % (name, rdir), bad):
        if not (fn.startswith(prefix) and fn.endswith(suffix)) or len(fn) <= len(prefix) + len(suffix):
            continue
        rec = load(os.path.join(rdir, fn), None)
        done = rec.get("done") if isinstance(rec, dict) else None
        if isinstance(rec, dict) and isinstance(done, dict) and done.get("finish"):
            continue
        out.append(text(fn[len(prefix):-len(suffix)]))
    return out


def linked(name, repo, bad):
    """A work tree with nothing linked, or without a runtime, holds nothing; one where project_link.py did not run or failed is unreadable."""
    if not repo or not is_repo(repo):
        return []
    trees = [repo]
    listed = git(repo, "worktree", "list", "--porcelain")
    if listed is None:
        bad.add("%s: git worktree list failed or took over %d s" % (repo, GIT_TIMEOUT),
                "make git worktree list work in %s" % repo)
        listed = []
    for line in listed:
        if line.startswith("worktree "):
            trees.append(line[len("worktree "):])
    seen, out = set(), []
    with tempfile.TemporaryDirectory() as tmp:
        for t in trees:
            real = os.path.realpath(t)
            if real in seen or not os.path.isdir(real):
                continue
            seen.add(real)
            tok = os.path.join(tmp, "token")
            if os.path.exists(tok):
                os.unlink(tok)
            try:
                r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "project_link.py"), "plan", "unlink", name, "", tok, "--empty-status"], cwd=real,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            except (OSError, subprocess.SubprocessError) as e:
                bad.add("%s: the plan of project unlink did not run (%s)" % (real, type(e).__name__),
                        "run qargi project unlink %s inside %s and see what it says" % (name, real))
                continue
            # any other failure is a plan that could not be made, not "nothing linked"
            if r.returncode not in (0, NOTHING_LINKED, NO_RUNTIME):
                bad.add("%s: the plan of project unlink failed (status %d)" % (real, r.returncode),
                        "run qargi project unlink %s inside %s and see what it says" % (name, real))
                continue
            if r.returncode == 0 and os.path.isfile(tok) and os.path.getsize(tok) > 0:
                out.append(text(real))
    return out


def bound(answers):
    c = answers.get("cloud")
    return isinstance(c, dict) and bool(c.get("profile")) and bool(c.get("workspace_id"))


def instances(conf, name, bad):
    path = os.path.join(conf, "instances.json")
    doc = load(path, {})
    if not isinstance(doc, dict):
        bad.add("%s: the registry of instances is not a JSON object" % path, "qargi instances list reads it: repair %s by hand" % path)
        return []
    return sorted(text(k) for k in doc if isinstance(k, str) and k.startswith(name + "-"))


def approved(state, name):
    """"" when the entry says it is off, None when there is no entry."""
    import suite_env as SE
    entry = SE.approved_get(name, state)
    if entry is None:
        return None
    return SE.suite_env_id(entry.get("declared")) or ""


def scan(name):
    conf, state = paths.conf(), paths.state()
    ap = os.path.join(conf, "projects", name + ".json")
    try:
        with open(ap, "rb") as f:
            raw = f.read()
    except OSError:
        sys.exit("qargi: no stored answers for %s (qargi project list)" % name)
    bad = Unreadable()
    try:
        answers = json.loads(raw)
    except ValueError:
        answers = None
    if not isinstance(answers, dict):
        answers = {}
        bad.add("%s: the stored answers are not a JSON object" % ap,
                "qargi project validate %s says what is wrong: repair %s by hand" % (name, ap))
    repo = repo_of(answers)
    mz = answers.get("marshal")
    ttl = mz.get("lease_minutes") if isinstance(mz, dict) else None
    ttl = ttl if isinstance(ttl, int) and not isinstance(ttl, bool) and 1 <= ttl <= 1440 else 15
    held = []
    for code, field, found in (("project-remove-feature", "features", features(repo, bad)), ("project-remove-run", "runs", runs(state, name, repo, bad)),
                               ("project-remove-lease", "features", leases(state, name, ttl, bad)), ("project-remove-release", "versions", cuts(state, name, bad)),
                               ("project-remove-linked", "trees", linked(name, repo, bad))):
        if found:
            held.append({"code": code, "values": {field: ",".join(x.replace(",", ";") for x in found)}})
    if bound(answers):
        held.append({"code": "project-remove-cloud", "values": {}})
    inst = instances(conf, name, bad)
    if inst:
        held.append({"code": "project-remove-instances", "values": {"instances": ",".join(x.replace(",", ";") for x in inst)}})
    shared(state, name, bad)
    runs_signers = suite_signers(state, name, bad)
    if bad.items:
        held.append({"code": "project-remove-unreadable", "values": {"what": ",".join(w.replace(",", ";") for w, _ in bad.items),
                                                                      "fix": ",".join(f.replace(",", ";") for _, f in bad.items)}})
    members, members_sha = members_of(conf, name, repo)
    rules = os.path.join(conf, "preferences", "projects", name + ".json")      # the token covers the owner's rules too
    try:
        with open(rules, "rb") as f:
            raw += b"\0" + f.read()
    except FileNotFoundError:
        pass
    except OSError as e:
        sys.exit("qargi: the owner's rules for the project cannot be read (%s): %s" % (e.strerror, rules))
    import prefs
    left = prefs.leftover(name)
    return {"project": name, "answers": ap, "answers_sha": hashlib.sha256(raw).hexdigest(), "members": members, "members_sha": members_sha,
            "approved": approved(state, name), "suite_signers": runs_signers, "rules": None if left is None else {"file": rules, "keep": left[0], "keys": left[1]}, "stays": [text(p) for p in marshal_files(state, name)], "held": held}


def main(argv):
    if len(argv) != 2 or argv[0] != "scan" or not NAME_RE.fullmatch(argv[1]):
        print("usage: project_remove.py scan NAME", file=sys.stderr)
        return 2
    print(json.dumps(scan(argv[1]), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

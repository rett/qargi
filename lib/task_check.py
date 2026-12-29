#!/usr/bin/env python3
"""The task check: the DONE of a run on the tip of its task branch, in the step sandbox (docs/flow/task-check.md). For lib/review.sh and lib/feature.sh.

  run     runs it, or prints the stored verdict: exit 0 pass, 1 fail, 3 no verdict (nothing is recorded)
  status  the stored verdict, with the same exits
  gate    the runs whose work HEAD brings into TARGET without a pass, a line each: missing|failed, run, branch, record or why, tab separated.
          Exit 0 for none, 1 with lines, 3 when it cannot be told
  block   what of the task block FILE is not as the registry line on standard input has it: missing, done, scope or nothing

A record is written once, at STATE/task-checks/TREE/DONE_SHA256.PROFILE_SHA256.json; the commit in it is information."""
import argparse
import datetime
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import done_words  # noqa: E402
import gate as GA  # noqa: E402
import gate_sandbox as GS  # noqa: E402
import paths as PA  # noqa: E402

SCHEMA = "qargi-task-check/1"
PAGE = "docs/flow/task-check.md"
DEFAULT_PROFILE = "terminal"
TAIL = 20
MAX_RECORD = 1 << 20
RECORD = re.compile(r"[0-9a-f]{64}\.[0-9a-f]{64}\.json\Z")
HEX = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")


class NoVerdict(Exception):
    pass


def out(text):
    print(text, flush=True)


def shown(text):
    return "".join(c if c.isprintable() or c == "\t" else "\\x%02x" % ord(c) for c in text)


# ---- the registry and the records -------------------------------------------------------------------------------------------------------

def rows():
    """{real path of the run: its last registry line}"""
    found = {}
    try:
        with open(os.path.join(PA.state(), "local-runs.jsonl"), encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, dict) and isinstance(o.get("run"), str) and o["run"]:
                    p = os.path.realpath(o["run"])
                    found.pop(p, None)
                    found[p] = o
    except FileNotFoundError:
        pass
    except OSError as e:
        raise NoVerdict("the lead's registry of runs cannot be read: %s" % (e.strerror or e))
    return found


def done_of(row):
    d = row.get("done")
    return d if isinstance(d, str) and d else None


def applied_of(run, row):
    """{branch, tip, base} or None. The registry line stays after `local clean`, the apply record does not."""
    a = row.get("applied_tip")
    if not isinstance(a, dict):
        try:
            with open(os.path.join(PA.state(), "apply", os.path.basename(run) + ".json"), encoding="utf-8") as f:
                a = json.load(f)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            raise NoVerdict("the apply record of %s (state/apply) cannot be read: %s" % (run, e.__class__.__name__))
        if not isinstance(a, dict) or a.get("status") not in ("built", "done"):
            return None
    if not all(isinstance(a.get(k), str) for k in ("branch", "tip", "base")) or not HEX.match(a["tip"]):
        raise NoVerdict("the apply record of %s is not one" % run)
    return a


def sha(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


class Box:
    """The sandbox profile of the project, read once: the verdict is looked up by the same bytes that a run would use."""

    def __init__(self, name):
        self.name = name or DEFAULT_PROFILE
        self._read = None

    def read(self):
        if self._read is None:
            if self.name == "none":
                raise NoVerdict("task_check.sandbox is none: a task check always runs in a sandbox")
            try:
                profile, _, digest = GS.load_profile(self.name, GA.default_profiles())
            except GS.Refused as e:
                raise NoVerdict("%s (task_check.sandbox; %s)" % (e, os.path.join(os.path.dirname(HERE), PAGE)))
            self._read = profile, digest
        return self._read

    @property
    def profile(self):
        return self.read()[0]

    @property
    def sha(self):
        return self.read()[1]


def record_base(tree, done, box_sha):
    return os.path.join(PA.state(), "task-checks", tree, sha(done) + "." + box_sha)


def stored(tree, done, box_sha):
    return read_record(record_base(tree, done, box_sha) + ".json", tree)


def records(tree):
    """Every verdict on TREE, of any command and any profile."""
    d = os.path.join(PA.state(), "task-checks", tree)
    try:
        names = sorted(n for n in os.listdir(d) if RECORD.match(n))
    except FileNotFoundError:
        return []
    except OSError as e:
        raise NoVerdict("the records in %s cannot be read: %s" % (d, e.strerror or e))
    return [r for r in (read_record(os.path.join(d, n), tree) for n in names) if r]


def elsewhere(tree, done, box):
    """What a verdict of the same command in another sandbox profile adds to a line that says there is none."""
    old = [r for r in records(tree) if r["done"] == done and r["profile"]["sha256"] != box.sha]
    return "; %s in another sandbox profile (%s) is recorded and does not count: the profile of the project is now %s, %s" % (
        "a " + " and a ".join(sorted({r["result"] for r in old})), ", ".join(sorted({"%s %s" % (r["profile"]["id"], r["profile"]["sha256"][:12]) for r in old})),
        box.name, box.sha[:12]) if old else ""


def read_record(path, tree):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise NoVerdict("the record %s cannot be read: %s" % (path, e.strerror or e))
    try:
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
                raise ValueError("not a private file of yours")
            r = json.loads(f.read(MAX_RECORD))
        ok = (r["schema"] == SCHEMA and r["tree"] == tree and r["done_sha256"] == sha(r["done"]) and isinstance(r["profile"]["id"], str)
              and os.path.basename(path) == "%s.%s.json" % (r["done_sha256"], r["profile"]["sha256"])
              and (r["result"], type(r["exit"])) in (("pass", int), ("fail", int)) and (r["result"] == "pass") == (r["exit"] == 0)
              and isinstance(r["commit"], str) and isinstance(r["log"]["path"], str))
        if not ok:
            raise ValueError("its fields are not those of this check")
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise NoVerdict("the record %s is not a record of this check (%s): look at it, and remove it only when you know where it comes from" % (path, e))
    return r


def store(rec):
    """Linked into place: whole or absent, and none is ever replaced."""
    path = record_base(rec["tree"], rec["done"], rec["profile"]["sha256"]) + ".json"
    fd, tmp = tempfile.mkstemp(prefix=".record.", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.link(tmp, path)
    finally:
        os.unlink(tmp)
    d = os.open(os.path.dirname(path), os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(d)
    finally:
        os.close(d)


# ---- the run ---------------------------------------------------------------------------------------------------------------------------

def git(repo, *args):
    rc, data, err = GA.git(repo, *args)
    if rc != 0:
        raise NoVerdict("git %s: %s" % (args[0], err or "exit status %d" % rc))
    return data.decode("utf-8", "surrogateescape")


def check_files(repo, base, commit, done):
    if not base:
        return []
    changed = [p for p in git(repo, "diff", "--name-only", "--no-renames", "-z", base, commit).split("\0") if p]
    words = {os.path.normpath(t[1]) for t in done_words.tokens(done) if t[0] == "w" and t[1]} - {"."}
    return [p for p in changed if any(p == w or p.startswith(w + "/") for w in words)]


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def history(a, tree, done, result, exit_status, started, seconds, load):
    if not a.project:
        return
    cmd = [sys.executable, "-I", os.path.join(HERE, "history_write.py"), "check", "--project", a.project, "--name=" + a.branch, "--head", a.commit, "--tree", tree,
           "--command=" + done, "--result", result, "--status", "" if exit_status is None else str(min(exit_status, 255)), "--started", started,
           "--seconds", str(seconds), "--load-start=" + load]
    subprocess.run(cmd, stdin=subprocess.DEVNULL, check=False)


def execute(a, repo, tree, done, profile, log_path):
    """-> (exit status, whether a process was left)"""
    profiles = GA.default_profiles()
    xdg = os.environ.get("XDG_RUNTIME_DIR") or None
    root = GA.CR.check_private_root(GA.CR.private_root(), [repo.top, repo.main_top, repo.common])
    d = tempfile.mkdtemp(prefix="qargi-task-check.", dir=root)
    try:
        d = os.path.realpath(d)
        protected = GS.protected_paths(profiles_dir=profiles, private_dir=d, repo_worktree=repo.top, main_worktree=repo.main_top,
                                       common_git_dir=repo.common, xdg_runtime_dir=xdg, state_dirs=GS.qargi_state_dirs() + [a.run])
        GS.check_bind_paths(profile, os.environ.get("HOME"), protected, xdg or "")
        GS.check_binds_exist(profile)
        GS.refuse_root(profile)
        GS.check_available(profile, d, home=os.environ.get("HOME"), xdg_runtime_dir=xdg or "")
        clone, home, tmp, pins = (os.path.join(d, n) for n in ("clone", "home", "tmp", "pins"))
        GA.private_clone(repo.source, clone, a.commit)
        for p in (home, tmp, pins):
            os.mkdir(p, 0o700)
        view = GS.View(clone, home, tmp, pins, objects=GS.object_dirs(repo.objects), protected=protected,
                       overlays=GS.prepare_overlays(profile, d), home=os.environ.get("HOME"), xdg_runtime_dir=xdg)
        env = GS.step_env(profile, os.environ, home, tmp, {"GATE_COMMIT": a.commit, "GATE_TREE": tree, "GATE_BASE": a.base or "root", "GATE_FROM": "",
                                                           "GATE_PINS": pins, "GATE_ENV": "none", "GATE_STEP": "task-check"})
        shell = shutil.which("bash", path=env.get("PATH")) or "/bin/bash"
        fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            res = GS.run_step(profile, view, [shell, "-c", done], env, fd)
            os.fsync(fd)
        finally:
            os.close(fd)
        if res["exit"] is None or res["reason"] not in (None, "exit", "left-processes"):
            raise NoVerdict(res["detail"] or "the sandbox ended without a result (%s)" % res["reason"])
        return res["exit"], res["left"]
    except GA.Terminated:
        GA.kill_children()                                     # before the directory they write in is removed
        raise
    finally:
        GS.remove_tree(d)


def tail(path):
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 65536))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError as e:
        return ["(the log cannot be read: %s)" % (e.strerror or e)]
    return [shown(x)[:400] for x in lines[-TAIL:]]


def sandbox_help(a, profile_id):
    path = os.path.join(GA.default_profiles(), profile_id + ".json")
    out("  the check runs in a sandbox: no network, an empty home directory, only the files of the commit. When that is why it fails, make it run there:")
    if os.path.lexists(path):
        out("    the sandbox profile of this project is %s" % path)
    else:
        out("    a project shows its tool directories and caches in a profile of its own, %s, named by: qargi project set %s task_check.sandbox NAME"
            % (os.path.join(GA.default_profiles(), "NAME.json"), a.project or "PROJECT"))
    out("    how: %s" % os.path.join(os.path.dirname(HERE), PAGE))


def verdict(a, rec, new):
    for p in rec.get("check_files_changed") or []:
        out("the check's own files changed in this series: %s" % shown(p))
    if rec["result"] == "pass":
        out("task check: pass (%s, %s)%s" % (rec["tree"][:12], shown(rec["done"]), "" if new else ", as recorded %s" % rec.get("ended")))
        return 0
    out("the last lines of the check:")
    for line in tail(rec["log"]["path"]):
        out("  | " + line)
    out("  log: %s" % rec["log"]["path"])
    sandbox_help(a, rec["profile"]["id"])
    out("  next: send the task back, or commit a fix on %s and run qargi review done %s" % (shown(a.branch), a.run))
    out("task check: FAIL (exit %d, %s)%s" % (rec["exit"], shown(rec["done"]), "; a fail is final for this tree" if new else
                                               ", as recorded %s; a fail is final for this tree, so nothing was run" % rec.get("ended")))
    return 1


def subject(a):
    row = rows().get(os.path.realpath(a.run))
    if row is None:
        raise NoVerdict("the lead's registry names no run %s" % a.run)
    done = done_of(row)
    if done is None:
        raise NoVerdict("the lead's registry has no DONE for %s: it was prepared before the task check existed" % a.run)
    repo = GA.Repo(a.repo)
    a.commit = repo.commit(a.commit)
    return repo, repo.subject(a.commit)[1], done


def verb_run(a):
    sig = GA.SIGNALS
    repo, tree, done = subject(a)
    box = Box(a.sandbox)
    base = record_base(tree, done, box.sha)
    sig.install()
    os.makedirs(os.path.dirname(base), mode=0o700, exist_ok=True)
    lock = os.open(base + ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    begun = None
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            if e.errno not in (errno.EAGAIN, errno.EACCES):
                raise
            out("another check of this tree runs: waiting for its verdict")
            fcntl.flock(lock, fcntl.LOCK_EX)
        rec = stored(tree, done, box.sha)
        if rec is not None:
            return verdict(a, rec, False)
        out("task check: %s at %s%s" % (shown(done), a.commit[:12], elsewhere(tree, done, box)))
        begun = (now(), time.monotonic(), "%.2f" % os.getloadavg()[0])
        changed = check_files(repo.path, a.base, a.commit, done)
        host, tool = GA._instance_id(), "qargi-task-check/" + GA._version()
        code, left = execute(a, repo, tree, done, box.profile, base + ".log")
        with open(base + ".log", "rb") as f:
            log_sha = hashlib.file_digest(f, "sha256").hexdigest()
        secs = int(round(time.monotonic() - begun[1]))
        rec = {"schema": SCHEMA, "result": "pass" if code == 0 else "fail", "exit": code, "tree": tree, "commit": a.commit, "branch": a.branch, "run": a.run,
               "done": done, "done_sha256": sha(done), "done_from": "registry", "profile": {"id": box.profile["id"], "sha256": box.sha}, "check_files_changed": changed,
               "started": begun[0], "ended": now(), "seconds": secs, "log": {"path": base + ".log", "sha256": log_sha}, "host": host, "tool": tool}
        with sig.held():
            store(rec)
        history(a, tree, done, rec["result"], code, begun[0], secs, begun[2])
        if left:
            out("the check left processes running; they were killed (the exit status decides)")
        return verdict(a, rec, True)
    except (NoVerdict, GA.Usage, GA.CR.UsageError, GS.Refused, OSError, ValueError) as e:
        why = str(e)
        if isinstance(e, GS.Refused):
            why += "; how a project's checks run in the sandbox: %s, and `qargi doctor` for what this machine lacks" % os.path.join(os.path.dirname(HERE), PAGE)
    except GA.Terminated as t:
        why = "stopped by signal %d" % t.signum
    finally:
        os.close(lock)
    if begun:
        history(a, tree, done, "interrupted", None, begun[0], int(round(time.monotonic() - begun[1])), begun[2])
    raise NoVerdict(why)


def verb_status(a):
    _, tree, done = subject(a)
    box = Box(a.sandbox)
    rec = stored(tree, done, box.sha)
    if rec is None:
        out("task check: none for %s (%s)%s" % (tree[:12], shown(done), elsewhere(tree, done, box)))
        return 3
    return verdict(a, rec, False)


# ---- the gate of a merge ---------------------------------------------------------------------------------------------------------------

def same_repo(row, repo, project):
    r = row.get("repo")
    return row.get("project") in (None, "", project) if not r else os.path.realpath(r) in {os.path.realpath(p) for p in (repo.top, repo.main_top, repo.common) if p}


def own_run(branch, table, applied, repo, project):
    """The run of agent/SLUG: the last one applied to it, else the last one of that slug that is not cleaned."""
    if not branch.startswith("agent/"):
        return None
    mine = [r for r, row in table.items() if row.get("class") != "read-only" and same_repo(row, repo, project)]
    hit = [r for r in mine if applied.get(r) and applied[r]["branch"] == branch]
    hit = hit or [r for r in mine if not applied.get(r) and row_slug(table[r]) == branch[len("agent/"):] and not table[r].get("cleaned")]
    return hit[-1] if hit else None


def row_slug(row):
    return row.get("slug") if isinstance(row.get("slug"), str) else None


def problems(repo, target, head, branch, project, box):
    """The task branch needs a pass on its tip. Another applied run whose tip comes in needs one there or on a commit after it: a checked fix counts."""
    table = rows()
    applied = {r: applied_of(r, row) for r, row in table.items()}
    commits = {}
    for line in git(repo.path, "rev-list", "--topo-order", "--reverse", "--no-commit-header", "--format=%H %T %P", "%s..%s" % (target, head)).splitlines():
        c, tree, *parents = line.split(" ")
        commits[c] = (tree, [p for p in parents if p])
    if head not in commits:
        return []
    own = own_run(branch, table, applied, repo, project)
    found = []
    for run, row in table.items():
        a = applied[run]
        if run == own:
            at = [head]
        elif a and a["tip"] in commits:
            above = {a["tip"]}
            for c in commits:                                  # parents first
                if above.intersection(commits[c][1]):
                    above.add(c)
            at = [c for c in commits if c in above]
        else:
            continue
        where = branch if run == own else a["branch"]
        done = done_of(row)
        if done is None:
            found.append(("missing", run, where, "its DONE is not in the registry: it was prepared before the task check existed"))
            continue
        recs = [r for r in (stored(t, done, box.sha) for t in dict.fromkeys(commits[c][0] for c in at)) if r]
        if any(r["result"] == "pass" for r in recs):
            continue
        failed = next((r for r in recs if r["tree"] == commits[at[0]][0]), None)
        found.append(("failed", run, where, record_base(failed["tree"], done, box.sha) + ".json, log " + failed["log"]["path"]) if failed
                     else ("missing", run, where, "no check of %s%s" % (at[0][:12], elsewhere(commits[at[0]][0], done, box))))
    return found


def verb_gate(a):
    repo = GA.Repo(a.repo)
    found = problems(repo, repo.commit(a.target), repo.commit(a.head), a.branch, a.project, Box(a.sandbox))
    for row in found:
        out("\t".join(shown(x).replace("\t", " ") for x in row))
    return 1 if found else 0


def verb_block(a):
    row = json.load(sys.stdin)
    done, scope = done_of(row), row.get("scope")
    if done is None or not row.get("task_block"):
        return 0
    try:
        with open(a.file, encoding="utf-8", errors="surrogateescape") as f:
            lines = f.read().rstrip("\n").split("\n")
    except OSError:
        out("missing")
        return 0
    if lines[-1] != "DONE: " + done:
        out("done")
    elif next((x for x in lines if re.match(r"[ \t]*(?:[-*][ \t]+)?SCOPE:", x)), "") != "SCOPE: " + (", ".join(scope or []) or "none"):
        out("scope")
    return 0


def main(argv):
    p = argparse.ArgumentParser(prog="task_check.py", allow_abbrev=False)
    sub = p.add_subparsers(dest="verb", required=True)
    for verb in ("run", "status", "gate"):
        s = sub.add_parser(verb)
        s.add_argument("--repo", required=True)
        s.add_argument("--branch", required=verb != "status", default="")
        for o in ("--target", "--head") if verb == "gate" else ("--run", "--commit"):
            s.add_argument(o, required=True)
        for o in ("--project", "--sandbox") + (("--base",) if verb != "gate" else ()):
            s.add_argument(o, default="")
    sub.add_parser("block").add_argument("file")
    a = p.parse_args(argv)
    try:
        return {"run": verb_run, "status": verb_status, "gate": verb_gate, "block": verb_block}[a.verb](a)
    except (NoVerdict, GA.Usage, GA.CR.UsageError) as e:
        print("qargi: %s" % ("task check: no verdict: %s; nothing was recorded" % shown(str(e)) if a.verb == "run" else shown(str(e))), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

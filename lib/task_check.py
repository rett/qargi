#!/usr/bin/env python3
"""The task check: the DONE of a task on the tip of its branch, in the step sandbox (docs/flow/task-check.md).
  run, status  the check, or its stored verdict: exit 0 pass, 1 fail. Without --run the lead names --done
  gate   what HEAD brings into TARGET: missing|failed|note|earlier|replaced, run or branch, branch, text. Exit 1: the first two
         --kind merge: into a feature; release: of a release or hotfix
  owner  the run of a branch and its DONE
  path   the entry of PATH that a check cannot be run with (exit 1)
  bars   the fail that keeps --done from standing in for another check (exit 1)
  unchecked  the runs of --project whose work TARGET holds without a pass
  block  what of the task block FILE differs from the line on stdin
Exit 3: it cannot tell."""
import argparse
import datetime
import errno
import fcntl
import glob
import hashlib
import json
import os
import re
import shlex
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
BUILT_IN = ("default", "none", "terminal")
PRIVATE = "qargi-task-check."
NOTE, EARLIER = "note", "earlier"
SAID = (NOTE, EARLIER, "replaced")             # these stop no merge
UNCHECKED = "no task check: nothing was checked at %s, and a branch with this name is asked for none"
WRONG = "; when the command itself is wrong, with --done 'COMMAND' --why TEXT behind it"
MAKEFILES = ("GNUmakefile", "Makefile", "makefile")
TAIL = 20
MAX_RECORD = 1 << 20
RECORD = re.compile(r"[0-9a-f]{64}\.[0-9a-f]{64}\.json\Z")
HEX = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")


class NoVerdict(Exception):
    pass


class BadPath(Exception):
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


def replaced(row):
    r = row.get("done_replaced")
    return [e for e in r if isinstance(e, dict) and all(isinstance(e.get(k), str) for k in ("old", "new", "why"))] if isinstance(r, list) else []


def notes(row):
    if replaced(row):
        return ["check replaced by the lead: %s -> %s (%s)" % (e["old"], e["new"], e["why"]) for e in replaced(row)]
    return ["check named by the lead: %s" % done_of(row)] if row.get("done_from") == "lead" else []


def weaker(row):
    """Did the lead put another check in the place of the first one, and leave it there? Then the finish asks the owner (lib/finish_auto.py)."""
    return bool(replaced(row)) and done_of(row) != replaced(row)[0]["old"]


def told(row):
    return [("replaced" if weaker(row) else "note", n) for n in notes(row)]


def applied_of(run, row, repo, project):
    """{branch, tip, base} or None. The registry line outlives `local clean`, the apply record does not."""
    a = row.get("applied_tip")
    if not isinstance(a, dict):
        try:
            with open(os.path.join(PA.state(), "apply", os.path.basename(run) + ".json"), encoding="utf-8") as f:
                a = json.load(f)
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:
            if not ours(row, repo, project):
                return None
            raise NoVerdict("the apply record of %s, %s, cannot be read: %s" % (run, os.path.join(PA.state(), "apply", os.path.basename(run) + ".json"), e.__class__.__name__))
        if not isinstance(a, dict) or a.get("status") not in ("built", "done"):
            return None
    if not all(isinstance(a.get(k), str) for k in ("branch", "tip", "base")) or not HEX.match(a["tip"]):
        if not ours(row, repo, project):
            return None
        raise NoVerdict("the apply record of %s is not one (applied_tip in state/local-runs.jsonl, or state/apply)" % run)
    return a


def sha(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def profiles_dir():
    """Not GA.default_profiles(): its variable would choose what the check sees without the owner's words."""
    return os.path.join(PA.conf(), "check-record", "profiles")


def load_profile(name):
    if name == "none":
        raise NoVerdict("task_check.sandbox is none: a task check always runs in a sandbox")
    own = os.path.join(profiles_dir(), name + ".json")
    if name in BUILT_IN and os.path.lexists(own):
        raise NoVerdict("%s has the name of a profile that is built into qargi, and a task check does not take it: give the file and the id in it another name" % own)
    try:
        profile, _, digest = GS.load_profile(name, None if name in BUILT_IN else profiles_dir())
    except GS.Refused as e:
        raise NoVerdict("%s (task_check.sandbox; %s)" % (e, os.path.join(os.path.dirname(HERE), PAGE)))
    return profile, digest


class Box:
    """The sandbox profile NAME or NAME@SHA256, read once: a verdict is looked up by the bytes a run would use."""

    def __init__(self, spec):
        name, _, self.approved = spec.partition("@")
        self.name = name or DEFAULT_PROFILE
        self._read = None

    def read(self):
        if self._read is None:
            profile, digest = load_profile(self.name)
            if self.name not in BUILT_IN and digest != self.approved:
                raise NoVerdict("the sandbox profile %s, %s, is not the one the owner approved for this project (its sha256 is %s, approved is %s): "
                                "qargi project set PROJECT task_check.sandbox %s shows the change and asks" % (
                                    self.name, os.path.join(profiles_dir(), self.name + ".json"), digest[:12], self.approved[:12] or "none", self.name))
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
    d = os.path.join(PA.state(), "task-checks", tree)
    try:
        names = sorted(n for n in os.listdir(d) if RECORD.match(n))
    except FileNotFoundError:
        return []
    except OSError as e:
        raise NoVerdict("the records in %s cannot be read: %s" % (d, e.strerror or e))
    return [r for r in (read_record(os.path.join(d, n), tree) for n in names) if r]


def elsewhere(tree, done, box):
    old = [r for r in records(tree) if r["done"] == done and r["profile"]["sha256"] != box.sha]
    said = "".join("; a %s in another sandbox profile (%s) is recorded and %s" % (
        kind, ", ".join(sorted({"%s %s" % (r["profile"]["id"], r["profile"]["sha256"][:12]) for r in old if r["result"] == kind})), what)
        for kind, what in (("pass", "does not count"), ("fail", "counts until this check passes in the present one")) if any(r["result"] == kind for r in old))
    return said and "%s: the profile of the project is now %s, %s" % (said, box.name, box.sha[:12])


def failures(tree, box):
    """Every fail on TREE, whatever its run, branch or profile, of a command that did not pass on it in the present profile."""
    recs = records(tree)
    good = {r["done"] for r in recs if r["result"] == "pass" and r["profile"]["sha256"] == box.sha}
    return [r for r in recs if r["result"] == "fail" and r["done"] not in good]


def barred(tree, box, dones=None, but=""):
    return next((r for r in failures(tree, box) if r["done"] != but and (dones is None or r["done"] in dones)), None)


def failed_before(repo, branch, commit, base, done, box):
    """The other checks that failed in BASE..COMMIT, or on this branch by its name, and did not pass on COMMIT. None: DONE failed itself."""
    tree = repo.subject(commit)[1]
    mine = set(git(repo.path, "log", "--format=%T", *([base + ".."] if base else []), commit).split())
    good = {r["done"] for r in records(tree) if r["result"] == "pass" and r["profile"]["sha256"] == box.sha}
    found = {}
    for path in glob.glob(os.path.join(glob.escape(os.path.join(PA.state(), "task-checks")), "*", "*.json")):
        at = os.path.basename(os.path.dirname(path))
        try:
            r = read_record(path, at)
        except NoVerdict:
            if at in mine or GA.git(repo.path, "cat-file", "-e", at)[0] == 0:
                raise
            continue                                           # the content of another repository
        if not r or r["result"] != "fail" or r["done"] in good:
            continue
        if at in mine or not r.get("run") and r.get("branch") == branch and GA.git(repo.path, "cat-file", "-e", r["commit"] + "^{commit}")[0] == 0 \
                and not (base and GA.git(repo.path, "merge-base", "--is-ancestor", r["commit"], base)[0] == 0):
            found[r["done"]] = min(str(r.get("ended")), found.get(r["done"], "~"))
    return None if done in found else sorted(found, key=lambda d: (found[d], d))


def reruns(run, table, applied, repo, project, target, brought):
    """The last fail of each check of an earlier run with the slug of RUN that no run of the slug passed since. Not for work that TARGET has."""
    def kin(r, row):
        a = applied[r]
        return r not in brought and row_slug(row) == row_slug(table[run]) and row.get("class") != "read-only" and ours(row, repo, project) \
            and not (a and GA.git(repo.path, "merge-base", "--is-ancestor", a["tip"], target)[0] == 0)
    kins = {r for r, row in table.items() if kin(r, row)} if row_slug(table[run]) else set()
    fails, passes = [], {}
    for path in sorted(glob.glob(os.path.join(glob.escape(os.path.join(PA.state(), "task-checks")), "*", "*.json"))) if kins else ():
        try:
            r = read_record(path, os.path.basename(os.path.dirname(path)))
        except NoVerdict:
            continue                                           # a note only: what comes in is read strictly by the caller
        of = os.path.realpath(r["run"]) if r and r.get("run") else None
        if r and r["result"] == "pass" and (of == run or of in kins):
            passes[r["done"]] = max(str(r.get("ended")), passes.get(r["done"], ""))
        elif r and of in kins:
            fails.append(r)
    own = done_of(table[run])
    last = {r["done"]: r for r in sorted(fails, key=lambda r: str(r.get("ended"))) if str(r.get("ended")) <= passes.get(own, "~")}
    return [r for d, r in sorted(last.items()) if d != own and str(r.get("ended")) >= passes.get(d, "")]


def earlier(row):
    return {e["old"] for e in replaced(row)} - {done_of(row)}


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
    if "make" in words:
        words.update(MAKEFILES)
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


def step_path_fault(profile, repo, run):
    path = next((e["value"] for e in profile["env"]["set"] if e["name"] == "PATH"), os.environ.get("PATH"))
    return GS.path_fault(path, [repo.top, repo.common, run, *repo.worktrees, *rows()], [os.path.join(os.path.realpath(GA.CR.private_root()), PRIVATE)])


def missing(repo, commit):
    n = sum(line.startswith(b"?") for line in GA.git(repo.path, "rev-list", "--objects", "--missing=print", "--no-walk", commit)[1].splitlines())
    return "; %d object(s) of it are not in this repository, a partial or damaged clone: git -C %s fetch --refetch --no-filter REMOTE" % (n, repo.path) if n else ""


def execute(a, repo, tree, done, profile, log_path):
    profiles = profiles_dir()
    xdg = os.environ.get("XDG_RUNTIME_DIR") or None
    root = GA.CR.check_private_root(GA.CR.private_root(), [repo.top, repo.main_top, repo.common])
    d = tempfile.mkdtemp(prefix=PRIVATE, dir=root)
    try:
        d = os.path.realpath(d)
        protected = GS.protected_paths(profiles_dir=profiles, private_dir=d, repo_worktree=repo.top, main_worktree=repo.main_top, worktrees=repo.worktrees,
                                       common_git_dir=repo.common, xdg_runtime_dir=xdg, state_dirs=GS.qargi_state_dirs() + ([a.run] if a.run else []))
        GS.check_bind_paths(profile, os.environ.get("HOME"), protected, xdg or "")
        GS.check_binds_exist(profile)
        GS.refuse_root(profile)
        GS.check_available(profile, d, home=os.environ.get("HOME"), xdg_runtime_dir=xdg or "")
        clone, home, tmp, pins = (os.path.join(d, n) for n in ("clone", "home", "tmp", "pins"))
        GA.private_clone(repo.source, clone, a.commit)
        clean = GA.clean_check(clone, a.commit, tree, [])          # git checkout exits 0 with files missing whose objects a partial clone lacks
        if clean.reason or clean.count:
            raise NoVerdict("the clone made for the check does not hold the files of the commit %s%s" % (a.commit[:12], missing(repo, a.commit)))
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
        if res.get("log_error") or res["exit"] is None or res["reason"] not in (None, "exit", "left-processes"):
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
    path = os.path.join(profiles_dir(), profile_id + ".json")
    out("  the check runs in a sandbox: no network, an empty home directory, only the files of the commit. When that is why it fails, make it run there:")
    if os.path.lexists(path):
        out("    the sandbox profile of this project is %s" % path)
    else:
        out("    a project shows its tool directories and caches in a profile of its own, %s, named by: qargi project set %s task_check.sandbox NAME"
            % (os.path.join(profiles_dir(), "NAME.json"), a.project or "PROJECT"))
    out("    how: %s" % os.path.join(os.path.dirname(HERE), PAGE))


def again(a):
    if not a.run:
        return "--branch %s --done %s" % (shown(a.branch), shlex.quote(shown(a.done)))
    return "%s%s" % (a.run, " --at " + shown(a.at) if a.at else "")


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
    out("  next: commit a fix on %s and run qargi review done %s" % (shown(a.branch), again(a)))
    if a.run:
        out("        or send the task back as a new run based on %s, apply it, and run qargi review done %s --at agent/SLUG with the branch of the new run%s" % (
            shown(a.branch), a.run, WRONG))
    if rec["exit"] in (126, 127):
        out("  exit %d: a program %s. Either the command names it wrongly, or the sandbox does not show it (the log says which program); it counts as a failure all the same" % (
            rec["exit"], "was not found" if rec["exit"] == 127 else "was found and could not be run"))
    out("task check: FAIL (exit %d, %s)%s" % (rec["exit"], shown(rec["done"]), "; a fail is final for this tree" if new else
                                               ", as recorded %s; a fail is final for this tree, so nothing was run" % rec.get("ended")))
    return 1


def subject(a):
    row = rows().get(os.path.realpath(a.run)) if a.run else {"done": a.done, "done_from": "lead"}
    if row is None:
        raise NoVerdict("the lead's registry names no run %s" % a.run)
    done = done_of(row)
    if done is None:
        raise NoVerdict("the lead's registry has no DONE for %s, since it was prepared before the task check existed: name its check, qargi review done %s --done 'COMMAND'"
                        % (a.run, again(a)))
    repo = GA.Repo(a.repo)
    a.commit = repo.commit(a.commit)
    return repo, repo.subject(a.commit)[1], done, row


def bar(tree, done, box):
    """What keeps DONE from being run on TREE. A command that failed there itself stands in for no other."""
    return None if any(r["done"] == done and r["result"] == "fail" for r in records(tree)) else barred(tree, box, but=done)


def verb_run(a):
    sig = GA.SIGNALS
    repo, tree, done, row = subject(a)
    box = Box(a.sandbox)
    fault = step_path_fault(box.profile, repo, a.run)
    if fault:
        raise BadPath(fault)
    if not a.run:
        rec = stored(tree, done, box.sha)
        if a.why and rec and rec["result"] == "pass" and not rec.get("replaced"):
            raise NoVerdict("%s passed on this content before without a reason, and a record is never changed, so --why is not taken: a check that failed "
                            "still counts. Run that one again (--done), or commit a change and give the reason there" % done)
        olds = [] if rec or bar(tree, done, box) else failed_before(repo, a.branch, a.commit, a.base, done, box) or []
        if olds and not a.why:
            raise NoVerdict("%s failed on this branch before, and another check in its place needs a reason (--why)" % olds[0])
        row["done_replaced"] = rec.get("replaced") if rec else [{"old": d, "new": done, "why": a.why} for d in olds]
    for line in notes(row):
        out(shown(line))
    old = bar(tree, done, box)
    if old:
        out("another check of this tree failed before, and %s does not stand in for it: that one has to pass on a commit with other content, qargi review done --branch %s --done %s" % (
            shown(done), shown(a.branch), shlex.quote(shown(old["done"]))))
        return verdict(a, old, False)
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
               "done": done, "done_sha256": sha(done), "done_from": row.get("done_from") or "registry", "replaced": replaced(row), "profile": {"id": box.profile["id"], "sha256": box.sha}, "check_files_changed": changed,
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


def verb_path(a):
    try:
        fault = step_path_fault(Box(a.sandbox).profile, GA.Repo(a.repo), a.run)
    except NoVerdict:
        return 0                                               # the run says why it has no verdict
    if fault:
        out(shown(fault))
    return 1 if fault else 0


def verb_status(a):
    _, tree, done, _ = subject(a)
    box = Box(a.sandbox)
    rec = bar(tree, done, box) or stored(tree, done, box.sha)
    if rec is None:
        out("task check: none for %s (%s)%s" % (tree[:12], shown(done), elsewhere(tree, done, box)))
        return 3
    return verdict(a, rec, False)


# ---- the gate of a merge ---------------------------------------------------------------------------------------------------------------

def same_repo(row, repo, project):
    r = row.get("repo")
    return row.get("project") in (None, "", project) if not r else os.path.realpath(r) in {os.path.realpath(p) for p in (repo.top, repo.main_top, repo.common) if p}


def ours(row, repo, project):
    """The path of the repository in ROW is the one of the time it was prepared, and repo.path may name another now."""
    return bool(project) and row.get("project") == project or same_repo(row, repo, project)


def own_run(branch, table, applied, repo, project, commits=()):
    """The last run applied to this branch, whatever its name, else for agent/SLUG the last one of that slug that is not cleaned. A feature belongs to no run."""
    if branch.startswith("feature/"):
        return None
    mine = [r for r, row in table.items() if row.get("class") != "read-only"]
    hit = [r for r in mine if applied.get(r) and applied[r]["branch"] == branch and (applied[r]["tip"] in commits or ours(table[r], repo, project))]
    if not hit and branch.startswith("agent/"):
        hit = [r for r in mine if not applied.get(r) and row_slug(table[r]) == branch[len("agent/"):] and not table[r].get("cleaned") and ours(table[r], repo, project)]
    return hit[-1] if hit else None


def row_slug(row):
    return row.get("slug") if isinstance(row.get("slug"), str) else None


def by_hand(tree, commit, branch, box):
    recs = records(tree)
    here = [r for r in recs if r["profile"]["sha256"] == box.sha]
    failed = barred(tree, box) if any(r["result"] == "pass" for r in here) else next(iter(here), None)
    if failed:
        return [("failed", branch, branch, "%s, log %s" % (failed["done"], failed["log"]["path"]))]
    if not here:
        return [("missing", branch, branch, "no check of %s%s; qargi review done --branch %s --done 'COMMAND'" % (
            commit[:12], "".join(elsewhere(tree, d, box) for d in dict.fromkeys(r["done"] for r in recs)), branch))]
    return [(k, branch, branch, n) for r in here for k, n in by_hand_told(r, here)]


def by_hand_told(rec, beside):
    good = {r["done"] for r in beside if r["result"] == "pass"}
    return told({"done": rec["done"], "done_from": rec.get("done_from"), "done_replaced": [e for e in replaced({"done_replaced": rec.get("replaced")}) if e["old"] not in good]})


def above(commits, tip):
    got = {tip}
    for c in commits:
        if got.intersection(commits[c][1]):
            got.add(c)
    return [c for c in commits if c in got]


def later(commits, tip, box):
    return [r for c in above(commits, tip) if c != tip for r in records(commits[c][0]) if r["profile"]["sha256"] == box.sha]


def standing(commits, box, rowed):
    """[(commit, record)]: the checks that failed on the content of COMMITS and passed neither there nor later. Later, where the content differs, the pass
    of the command that the lead put in its place counts too."""
    found = []
    for c, (tree, _) in commits.items():
        fails = failures(tree, box)
        if not fails:
            continue
        good = set()
        for at in above(commits, c):
            for r in records(commits[at][0]):
                if r["result"] == "pass" and r["profile"]["sha256"] == box.sha:
                    good.add(r["done"])
                    if commits[at][0] != tree:
                        good.update(e["old"] for e in replaced({"done_replaced": r.get("replaced")}))
                        good.update(d for row in rowed if done_of(row) == r["done"] for d in earlier(row))
        found += [(c, r) for r in fails if r["done"] not in good]
    return found


def problems(repo, target, head, branch, project, box, kind=""):
    """What standing() has against HEAD, and the work without a check. The task branch needs a pass on its tip. Another applied run whose tip
    comes in needs one there or on a commit after it: a checked fix counts.
    A branch that is no feature and no run's own (a task branch under a new name) brings runs in too, and its head then needs the pass of one of them.
    The project names its release branches, so KIND tells one: it is asked what a feature is."""
    whole = kind == "release" or branch.startswith("feature/")
    table = rows()
    applied = {r: applied_of(r, row, repo, project) for r, row in table.items()}
    commits = {}
    for line in git(repo.path, "rev-list", "--topo-order", "--reverse", "--no-commit-header", "--format=%H %T %P", "%s..%s" % (target, head)).splitlines():
        c, tree, *parents = line.split(" ")
        commits[c] = (tree, [p for p in parents if p])
    if head not in commits:
        return []
    hand = [("replaced", b, b, n) for c, (tree, _) in commits.items() for recs in [records(tree)] for r in recs if r["result"] == "pass" and not r.get("run") and r.get("replaced")
            for b in [str(r.get("branch"))] for k, n in by_hand_told(r, recs + later(commits, c, box)) if k == "replaced"]
    hand = list(dict.fromkeys(hand))
    own = None if whole else own_run(branch, table, applied, repo, project, commits)
    brought, found, named, passed = [], [], set(), []
    for run, row in table.items():
        a = applied[run]
        if run == own:
            at = [head]
        elif a and a["tip"] in commits:
            at = above(commits, a["tip"])
        else:
            continue
        brought.append(run)
        where = branch if run == own else a["branch"]
        done = done_of(row)
        there = "" if run == own else " --at " + branch
        if done is None:
            found.append(("missing", run, where, "it was prepared before the task check existed, so no check is recorded: name one with "
                                                 "qargi review done %s --done 'COMMAND'%s" % (run, there)))
            continue
        olds = earlier(row)
        recs = [r for r in ((barred(t, box, olds) if olds else None) or stored(t, done, box.sha) for t in dict.fromkeys(commits[c][0] for c in at)) if r]
        if any(r["result"] == "pass" for r in recs):
            found += [(k, run, where, n) for k, n in told(row)]
            passed.append((run, where, done))
            continue
        failed = next((r for r in recs if r["tree"] == commits[at[0]][0]), None)
        named.add(failed["done"] if failed else done)
        found.append(("failed", run, where, "%s, log %s; once a fix is in %s: qargi review done %s%s%s" % (failed["done"], failed["log"]["path"], branch, run, there, WRONG)) if failed
                     else ("missing", run, where, "no check of %s%s; qargi review done %s%s" % (at[0][:12], elsewhere(commits[at[0]][0], done, box), run, there)))
    if own is None and not brought and not whole:
        found = by_hand(commits[head][0], head, branch, box)
        if not branch.startswith("agent/"):
            found = [(NOTE, f[1], f[2], UNCHECKED % head[:12]) if f[0] == "missing" else f for f in found]
    if whole and kind == "merge" and not brought and not any(records(tree) for tree, _ in commits.values()):
        found.append((NOTE, branch, branch, UNCHECKED % head[:12]))
    if own is None and brought and not whole and all(f[0] in SAID for f in found):
        recs = [r for r in (stored(commits[head][0], done_of(table[run]), box.sha) for run in brought) if r]
        if not any(r["result"] == "pass" for r in recs):
            why = "%s, log %s" % (recs[0]["done"], recs[0]["log"]["path"]) if recs else "no check of %s, the tip that would be merged" % head[:12]
            named.update(r["done"] for r in recs)
            found.append(("failed" if recs else "missing", brought[-1], branch, "%s; qargi review done %s --at %s" % (why, brought[-1], branch)))
    if any(f[0] not in SAID and f[1] not in table for f in found):
        named.update(r["done"] for r in failures(commits[head][0], box))
    for c, r in standing(commits, box, [table[run] for run in brought]):
        if r["done"] not in named:
            named.add(r["done"])
            found.append(("failed", r.get("run") or str(r.get("branch")), str(r.get("branch")), "%s at %s, log %s; once a fix is in %s: qargi review done --branch %s --done %s" % (
                r["done"], c[:12], r["log"]["path"], branch, branch, shlex.quote(r["done"]))))
    for run, where, done in passed:
        found += [(EARLIER, run, where, "another check than the run of this task before it: %s failed for %s, log %s; this run has %s, which passed" % (
            r["done"], r["run"], r["log"]["path"], done)) for r in reruns(run, table, applied, repo, project, target, brought) if r["done"] not in named]
    return found + [h for h in hand if h not in found]


def verb_gate(a):
    repo = GA.Repo(a.repo)
    found = problems(repo, repo.commit(a.target), repo.commit(a.head), a.branch, a.project, Box(a.sandbox), a.kind)
    for row in found:
        out("\t".join(shown(x).replace("\t", " ") for x in row))
    return 1 if any(row[0] not in SAID for row in found) else 0


def unchecked(repo, target, project, box, only=None):
    """[(kind, run, branch, why)]: the applied runs of PROJECT whose work TARGET holds without a pass, for a project whose merges qargi cannot stop. A pass on
    the applied tip counts, and one on a commit after it that TARGET holds."""
    def holds(old, new):
        return GA.git(repo.path, "merge-base", "--is-ancestor", old, new)[0] == 0
    found = []
    for run, row in rows().items():
        if (only and run != only) or row.get("class") == "read-only" or row.get("project") != project:
            continue
        a = applied_of(run, row, repo, project)
        if not a or not holds(a["tip"], target):
            continue
        done = done_of(row)
        if done is None:
            found.append(("missing", run, a["branch"], "no check is recorded; qargi review done %s --done 'COMMAND'" % run))
            continue
        tree = repo.subject(a["tip"])[1]
        recs = [r for r in (stored(tree, done, box.sha),) if r]
        for path in sorted(glob.glob(os.path.join(glob.escape(os.path.join(PA.state(), "task-checks")), "*", sha(done) + "." + box.sha + ".json"))):
            other = os.path.basename(os.path.dirname(path))
            r = read_record(path, other) if other != tree else None
            if r and HEX.match(r["commit"]) and holds(a["tip"], r["commit"]) and holds(r["commit"], target):
                recs.append(r)
        recs = [barred(r["tree"], box) or r for r in recs]
        if any(r["result"] == "pass" for r in recs):
            continue
        if recs:
            found.append(("failed", run, a["branch"], "%s, log %s" % (recs[0]["done"], recs[0]["log"]["path"])))
        else:
            found.append(("missing", run, a["branch"], "no check of %s%s; qargi review done %s" % (a["tip"][:12], elsewhere(tree, done, box), run)))
    return found


def verb_unchecked(a):
    repo = GA.Repo(a.repo)
    found = unchecked(repo, repo.commit(a.target), a.project, Box(a.sandbox), os.path.realpath(a.run) if a.run else None)
    for row in found:
        out("\t".join(shown(x).replace("\t", " ") for x in row))
    return 1 if found else 0


def verb_owner(a):
    table = rows()
    repo = GA.Repo(a.repo)
    run = own_run(a.branch, table, {r: applied_of(r, row, repo, a.project) for r, row in table.items()}, repo, a.project)
    if run:
        out("%s\t%s" % (run, shown(done_of(table[run]) or "")))
    return 0


def verb_failed(a):
    repo, box = GA.Repo(a.repo), Box(a.sandbox)
    commit = repo.commit(a.commit)
    olds = failed_before(repo, a.branch, commit, a.base, a.done, box)
    if olds is None or stored(repo.subject(commit)[1], a.done, box.sha):
        return 4
    for d in olds:
        out(shown(d))
    return 0


def verb_bars(a):
    repo = GA.Repo(a.repo)
    old = barred(repo.subject(repo.commit(a.commit))[1], Box(a.sandbox), but=a.done)
    if old:
        out("%s: %s" % (shown(old["done"]), old["log"]["path"]))
    return 1 if old else 0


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
    if lines[-1] != "DONE: " + (replaced(row) or [{"old": done}])[0]["old"]:
        out("done")
    elif next((x for x in lines if re.match(r"[ \t]*(?:[-*][ \t]+)?SCOPE:", x)), "") != "SCOPE: " + (", ".join(scope or []) or "none"):
        out("scope")
    return 0


def main(argv):
    p = argparse.ArgumentParser(prog="task_check.py", allow_abbrev=False)
    sub = p.add_subparsers(dest="verb", required=True)
    for verb, wants in (("run", "repo branch commit"), ("status", "repo commit"), ("gate", "repo branch target head"), ("owner", "repo branch"), ("path", "repo"), ("bars", "repo commit done"), ("failed", "repo branch commit done"),
                        ("unchecked", "repo target project")):
        s = sub.add_parser(verb)
        for o in ("repo", "branch", "target", "head", "run", "commit", "done", "project", "sandbox", "base", "at", "why", "kind"):
            s.add_argument("--" + o, required=o in wants.split(), default="")
    sub.add_parser("block").add_argument("file")
    a = p.parse_args(argv)
    try:
        return {"run": verb_run, "status": verb_status, "gate": verb_gate, "block": verb_block, "owner": verb_owner, "bars": verb_bars, "failed": verb_failed,
                "unchecked": verb_unchecked, "path": verb_path}[a.verb](a)
    except BadPath as e:
        print("qargi: task check: PATH has %s: no check was run and nothing was recorded" % shown(str(e)), file=sys.stderr)
        return 2
    except (NoVerdict, GA.Usage, GA.CR.UsageError) as e:
        print("qargi: %s" % ("task check: no verdict: %s; nothing was recorded" % shown(str(e)) if a.verb == "run" else shown(str(e))), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

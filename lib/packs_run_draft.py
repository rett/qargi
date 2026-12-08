#!/usr/bin/env python3
"""The take-in of a member's draft: `qargi skill|tool import --from-run RUN --path .qargi-drafts/... --compatible LIST [--capability CAP]`.

A member writes a skill or a tool draft in its clone, under .qargi-drafts/ (a skill: .qargi-drafts/skills/NAME/, a tool:
.qargi-drafts/tools/NAME.tool.json with, optionally, the server's tool listing beside it as NAME.tools-list.json), and returns it as patches like
any other work. The lead takes the run in as usual (qargi local verify, qargi review apply). This verb then reads the draft and hands it to the
library transaction of lib/packs_txn.py: the one canonical review, a plan with its token, and with --plan TOKEN --approved WORDS the store.

What is read, and from where:

- Who may: a member's run is refused (member-lead-verb) before anything is read or planned, with the test `packs member-skills` uses.
- The path is judged first (import-path-form): relative, no `..`, no leading `-`, no control character (lib/packs_origin.py check_path), and of
  the one form of its kind, under .qargi-drafts/ (problem outside-drafts otherwise).
- The run is resolved through the lead's private state only (lib/attempts.py, under the run's lifecycle lock): the registered run, its current
  verified generation (the saved copy the lifecycle accepted) and the lead's apply record of the run, which must say `done`. A run that is not in
  the registry, not verified, not applied, or whose apply is `started` or `built` is refused (draft-run-unverified, naming the state). The run's own
  `applied` file is a mirror a member can write: it is never read.
- The generation the apply built is the current one: the series of the current verified saved copy is, byte for byte, the series the apply
  applied (the digest lib/review.sh records in the apply record, the sha256 of the patches' own sha256 in order; a record without that digest
  names no generation and is refused too), the patch ids of that series are those of the commits of the apply record's base..tip, in order
  (stale-generation otherwise), and the branch the apply made is still at the recorded tip (moved otherwise, also when it is gone). A stable
  patch id alone ignores whitespace: a re-verified series whose bytes differ only there is another generation, never the applied one.
- The draft is read from the RECORDED TIP in the lead's repository, never from a branch name or from the member's clone, with the confinement of
  lib/packs_origin.py: every git is the trusted git with an environment built from nothing and the hardening configuration; the listing of the
  path at the tip is judged before any content is read (only modes 100644 and 100755: a symbolic link, a gitlink or any other entry is refused;
  the names; at most 100 files and 2 MB by the listed sizes); only then are the blobs written to a private stage, the executable bit from the
  tree mode. A git tree has no hard links: a file that was a second name of another in the member's clone is the blob that was committed, and
  nothing outside the tip is read.
- Every file read lies inside the run's SCOPE: the SCOPE line of the task block in the verified saved copy (the lead's state) with the paths
  qargi review widen added (the lead's registry line). A path outside it is refused (import-path-form, problem outside-scope), and so is
  a task block with no SCOPE.
- A tool draft starts with no vault binding, no write_ok and every policy always_ask (lib/tool_lint.py draft_problems): draft-binding,
  draft-write-ok, draft-policy otherwise, before any plan. A skill draft is checked by the canonical review (the strict reader, lib/skill_meta.py,
  with NAME as the pack's name).

The record gets origin {type: authored, run, generation, tip, branch, path, requested: {member, runtime, model}, observed: {member, runtime,
model}, fetched, baseline}: requested is what the lead's registry line and the run's prepared request asked for (the member's profile, the runtime,
the model id), observed what a lead-owned record shows the runtime was; no such record exists yet, so every observed value is `unknown`, and an
unknown requested value stays `unknown` too, never guessed. The plan binds run, generation and tip besides the lines of every import plan. The
scratch branch of the run is printed: a draft is never merged (qargi feature merge refuses a branch that adds .qargi-drafts/), the branch is
deleted once the draft is imported.

With --capability CAP and no --research, a research report the capability records is of the registry or index candidate its interpretation
named, never of the draft, which has no registry entry: it is refused (research-entry-mismatch, differs: entry) before the run is read, until
the lead names --research DIGEST, held to the draft as any import holds it, or --research none.

  packs_run_draft.py import KIND --from-run RUN --path PATH --compat JSON [--capability CAP] [--research DIGEST|none] OPTIONS

The same registry decides what an ordinary import (lib/packs_txn.py cmd_import) refuses as a member's draft read from a working copy
(draft-live-source, live_source): a SOURCE or --path with a .qargi-drafts component, or a local SOURCE in or at a run directory it names.

RUN is the run directory or its id (qargi.XXXXXX); OPTIONS are those of lib/packs_txn.py (--packs --state --conf --plan --approved --asked
--plan-out). Called by lib/packs.sh with descriptor 7 closed: the run's lifecycle lock is taken on it."""
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import packs_txn as T  # noqa: E402
import refusal  # noqa: E402

DRAFTS = ".qargi-drafts"
PACK_NAME = r"[a-z0-9][a-z0-9-]{0,40}"
SKILL_PATH = re.compile(r"\.qargi-drafts/skills/(%s)\Z" % PACK_NAME)
TOOL_PATH = re.compile(r"\.qargi-drafts/tools/(%s)\.tool\.json\Z" % PACK_NAME)
RUN_ID = re.compile(r"qargi\.[A-Za-z0-9]{6}\Z")
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}\Z")
GIT_SECONDS = 60
TEXT_MAX = 1 << 20                  # a task block, a git answer that is a few lines
LOG_MAX = 256 * 1024 * 1024         # the diff of the applied series, as git writes it to a file
REGISTRY_MAX = 8 * 1024 * 1024
LOCK_FD = 7
USAGE = "usage: packs_run_draft.py import skill|tool --from-run RUN --path PATH --compat JSON [--capability CAP] [--research DIGEST|none] [OPTIONS]"


# ------------------------------------------------------------------------------------------------------------------------------ refusals

def unverified(verb, run, state):
    """draft-run-unverified: the run gives no draft to import, nothing was read."""
    sys.stdout.flush()
    raise T.Stop(refusal.refuse("draft-run-unverified", [("verb", verb), ("run", run), ("state", state)]))


def path_refused(verb, problem, why=None):
    sys.stdout.flush()
    if why:
        sys.stderr.write("qargi: %s: %s\n" % (verb, why))
    raise T.Stop(refusal.refuse("import-path-form", [("verb", verb), ("problem", problem)]))


def draft_refused(verb, code, tool):
    """The first draft rule the tool draft breaks; a literal refusal.refuse("CODE", ...) for each code (the lint of lib/refusal.py reads them)."""
    sys.stdout.flush()
    pairs = [("verb", verb), ("tool", tool)]
    if code == "draft-binding":
        raise T.Stop(refusal.refuse("draft-binding", pairs))
    if code == "draft-write-ok":
        raise T.Stop(refusal.refuse("draft-write-ok", pairs))
    raise T.Stop(refusal.refuse("draft-policy", pairs))


def origin_refused(e):
    """A refusal of lib/packs_origin.py (the path, a tree entry, a limit) ends the verb."""
    import packs_origin as PO
    sys.stdout.flush()
    raise T.Stop(PO._refuse(e))


# ------------------------------------------------------------------------------------------------------------------------------ the path

def draft_path(kind, path, verb):
    """(the normalised path, the pack's name) of the draft: .qargi-drafts/skills/NAME for a skill, .qargi-drafts/tools/NAME.tool.json for a tool.
    Refused import-path-form otherwise, before the run is looked at."""
    import packs_origin as PO
    try:
        sub = PO.check_path(path, verb)
    except PO.Refused as e:
        origin_refused(e)
    m = (SKILL_PATH if kind == "skill" else TOOL_PATH).match(sub)
    if not m:
        want = ".qargi-drafts/skills/NAME" if kind == "skill" else ".qargi-drafts/tools/NAME.tool.json"
        path_refused(verb, "outside-drafts", "a %s draft is read from %s of the run (NAME: lower-case letters, digits and -)" % (kind, want))
    return sub, m.group(1)


# ------------------------------------------------------------------------------------------------------------------------------ the run

def shown_run(arg):
    """The run as a refusal names it: its id, or `?` for what is not one."""
    base = os.path.basename(os.path.normpath(arg)) if isinstance(arg, str) else ""
    return base if RUN_ID.match(base) else "?"


def registry_runs(state, rid):
    """The run paths the lead's registry names for the id rid (read only to find the path of an id; lib/attempts.py reads it again, under its lock)."""
    try:
        fd = os.open(os.path.join(state, "local-runs.jsonl"), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        return []
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > REGISTRY_MAX:
            return []
        data = os.read(fd, REGISTRY_MAX + 1)
    finally:
        os.close(fd)
    found = []
    for line in data.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("run"), str) and os.path.basename(row["run"]) == rid:
            found.append(row["run"])
    return found


def run_of(arg, verb):
    """The run directory as the registry names it (its real path), for a run directory or an id; refused unregistered otherwise."""
    import paths
    if RUN_ID.match(arg):
        found = registry_runs(paths.state(), arg)
        if len(found) != 1:
            unverified(verb, arg, "unregistered")
        return found[0]
    real = os.path.realpath(arg)
    if not RUN_ID.match(os.path.basename(real)):
        unverified(verb, shown_run(arg), "unregistered")
    return real


def take_lock(store, verb, rid):
    """The run's lifecycle lock, exclusive, on descriptor 7 (the descriptor lib/attempts.py checks): held until the verb ends, so no verify, apply or
    clean of the run changes what is read meanwhile. A run whose lock another verb holds is not waited for."""
    try:
        os.fstat(LOCK_FD)
    except OSError:
        pass
    else:
        T.fail("internal: descriptor %d is open, so the lifecycle lock of %s cannot be taken on it (lib/packs.sh closes it); nothing was read" % (LOCK_FD, rid), 70)
    fd = store.open_lock()
    try:
        os.dup2(fd, LOCK_FD, inheritable=False)
    finally:
        os.close(fd)
    try:
        fcntl.flock(LOCK_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        T.fail("%s: another verb holds the lifecycle lock of run %s (a verify, an apply or a clean): run this again when it is done; nothing was read"
               % (verb, rid))


def ident(v):
    return v if isinstance(v, str) and IDENT.match(v) else "unknown"


def resolve(arg, verb):
    """What the lead's private state says of the run: {run, id, row, record, saved, applied, generation, repo}; refused
    draft-run-unverified naming the state the run is in otherwise. Nothing of the run directory is read."""
    import attempts as A
    run = run_of(arg, verb)
    rid = os.path.basename(run)
    try:
        store = A.Store(run)
        row = store.authority()
    except A.Legacy:
        unverified(verb, rid, "unverified")          # a run with no lifecycle has no verified generation
    except (A.Refuse, OSError, ValueError, TypeError):
        unverified(verb, rid, "unregistered")
    take_lock(store, verb, rid)
    try:
        record = store.show()
        current = A.current_verified(store)
    except (A.Refuse, OSError, ValueError, TypeError, KeyError):
        current = False
    if not current:
        unverified(verb, rid, "unverified")
    try:
        saved = store.saved_copy()
    except (A.Refuse, OSError, ValueError, TypeError, KeyError):
        unverified(verb, rid, "unverified")
    try:
        applied = A.applied_record(store)
    except (A.Refuse, OSError, ValueError, TypeError):
        applied = None                               # an apply record that cannot be read proves nothing
    if applied is None:
        unverified(verb, rid, "unapplied")
    if applied["status"] != "done":
        unverified(verb, rid, applied["status"])     # started or built
    if not (isinstance(applied.get("base"), str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", applied["base"])):
        unverified(verb, rid, "unapplied")
    a = record["attempts"][-1]
    generation = "a%d.%s" % (a["n"], a["verified"]["nonce"][:12])
    repo = repo_of(row)
    if not repo:
        T.fail("%s: the lead's registry and the project's answers name no repository of run %s, so its tip cannot be read; nothing was read" % (verb, rid))
    return {"run": run, "id": rid, "row": row, "record": record, "saved": saved, "applied": applied, "generation": generation, "repo": repo}


def repo_of(row):
    """The lead's repository the run was applied in: the registry's real path of it, else (a run made from a URL) the stored project's repo.path."""
    rep = row.get("repo")
    if isinstance(rep, str) and os.path.isabs(rep):
        return os.path.realpath(rep)
    import paths
    proj = row.get("project")
    if not (isinstance(proj, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", proj)):
        return None
    try:
        with open(os.path.join(paths.conf(), "projects", proj + ".json"), "rb") as f:
            doc = json.loads(f.read(TEXT_MAX).decode("utf-8"))
        p = doc["repo"]["path"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return os.path.realpath(p) if isinstance(p, str) and os.path.isabs(p) else None


def requested_of(rs):
    """The identity the lead asked for: the member's profile, the runtime and the model id of the registry line and the prepared request."""
    row = rs["row"]
    req = rs["record"]["prepared"].get("request") or {}
    return {"member": ident(row.get("profile") or req.get("profile")), "runtime": ident(row.get("runtime") or req.get("runtime")),
            "model": ident(req.get("model_id") or row.get("model"))}


def observed_of(rs):
    """The identity a lead-owned record shows the runtime was. The outcome receipt keeps that field reserved and no record carries it yet, so every
    value is unknown: a member's own claim (its manifest, its transcript) is not an observation."""
    return {"member": "unknown", "runtime": "unknown", "model": "unknown"}


# ------------------------------------------------------------------------------------------------------------------------------ a live draft

def registered_runs(state, verb):
    """The real paths of every run directory the lead's registry of runs names (its `run` field, a cleaned or closed run included: its path
    may hold a copy of the clone). A registry that is there but cannot be read ends the verb: then it is not known which directory is a run."""
    path = os.path.join(state, "local-runs.jsonl")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    except OSError as e:
        T.fail("%s: the lead's registry of runs %s cannot be read (%s), so it is not known whether the source is a member's run; nothing was read"
               % (verb, T.esc(path), e.strerror or e))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > REGISTRY_MAX:
            T.fail("%s: the lead's registry of runs %s is not a regular file of at most %d bytes, so it is not known whether the source is a "
                   "member's run; nothing was read" % (verb, T.esc(path), REGISTRY_MAX))
        os.set_blocking(fd, True)
        data = os.read(fd, REGISTRY_MAX + 1)
    finally:
        os.close(fd)
    runs = []
    for line in data.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("run"), str) and os.path.isabs(row["run"]):
            runs.append(os.path.realpath(row["run"]))
    return runs


def live_source(src, sub, state, verb):
    """The recognition rule of a member's draft that an ordinary import (lib/packs_txn.py cmd_import) refuses (draft-live-source), decided before
    anything of the source is read: `drafts-path` when --path SUB or the local SOURCE (as given, and as its real path, with SUB) has a path
    component .qargi-drafts; `run-directory` when the local SOURCE, or SOURCE/SUB, lies in or at a run directory that the lead's registry of runs
    names (as given, or by its real path: a link into a run counts). None otherwise. src is None for a URL source (only SUB is judged)."""
    def parts(p):
        return [x for x in p.replace(os.sep, "/").split("/") if x]
    if sub is not None and DRAFTS in parts(sub):
        return "drafts-path"
    if src is None:
        return None
    given = [os.path.abspath(src)] + ([os.path.abspath(os.path.join(src, sub))] if sub else [])
    seen = given + [os.path.realpath(p) for p in given]
    if any(DRAFTS in parts(p) for p in seen):
        return "drafts-path"
    if not state:
        import paths
        state = paths.state()
    for run in registered_runs(state, verb):
        if any(p == run or p.startswith(run.rstrip("/") + "/") for p in seen):
            return "run-directory"
    return None


# ------------------------------------------------------------------------------------------------------------------------------ git

class Git:
    """git in the lead's repository with the confinement of lib/packs_origin.py: the trusted git, an environment built from nothing, the hardening
    configuration on its command line, its own process group and a time limit; its output goes to a file in the private work directory."""

    def __init__(self, repo, work):
        import packs_origin as PO
        self.PO = PO
        self.git = PO.trusted_git()
        self.repo, self.work, self.n = repo, work, 0
        home = os.path.join(work, "home")
        os.mkdir(home, 0o700)
        self.env = PO.git_env(home, os.path.dirname(repo.rstrip("/")) or "/")

    def __call__(self, args, stdin=None):
        """(exit status, path of the standard output, standard error text)."""
        self.n += 1
        out = os.path.join(self.work, "out.%d" % self.n)
        err = os.path.join(self.work, "err.%d" % self.n)
        cmd = [self.git] + [x for c in self.PO.HARDENING for x in ("-c", c)] + ["-C", self.repo] + list(args)
        try:
            with open(out, "wb") as fo, open(err, "wb") as fe:
                p = subprocess.Popen(cmd, cwd=self.work, env=self.env, stdin=stdin if stdin is not None else subprocess.DEVNULL, stdout=fo, stderr=fe,
                                     start_new_session=True, close_fds=True)
                try:
                    rc = p.wait(timeout=GIT_SECONDS)
                except BaseException:
                    self.PO._kill(p)
                    raise
        except subprocess.TimeoutExpired:
            T.fail("git did not finish in %d seconds in %s; nothing was stored" % (GIT_SECONDS, T.esc(self.repo)))
        with open(err, "rb") as fe:
            text = fe.read(4096).decode("utf-8", "replace")
        return rc, out, text

    def text(self, args):
        rc, out, _ = self(args)
        with open(out, "rb") as f:
            return rc, f.read(TEXT_MAX).decode("utf-8", "replace").strip()


def patch_ids(git, f):
    """The stable patch ids of the patches in the open file f (a patch of the series, or git's diff of the applied commits), in order."""
    rc, out, err = git(["patch-id", "--stable"], stdin=f)
    if rc != 0:
        T.fail("git patch-id could not read a patch (%s); nothing was stored" % T.esc(err.strip()[:200]))
    with open(out, "rb") as f:
        return [line.split()[0] for line in f.read(TEXT_MAX * 16).decode("ascii", "replace").splitlines() if line.split()]


def saved_series(saved, git, verb, rid):
    """(the patch ids, the series digest) of the series of the verified saved copy (out/patches/*.patch, the regular files, in the order of their
    names: what review apply applied), read through descriptors that follow no link. The digest is the one lib/review.sh records in the apply
    record: the sha256 of the lines "SHA256 of a patch" in that order, so it changes with any byte of any patch, whitespace included."""
    try:
        dfd = os.open(os.path.join(saved, "out", "patches"), T.NOFOLLOW_DIR)
    except OSError:
        unverified(verb, rid, "stale-generation")
    ids, lines = [], []
    try:
        for n in sorted(os.listdir(dfd), key=os.fsencode):
            if not n.endswith(".patch"):
                continue
            st = os.stat(n, dir_fd=dfd, follow_symlinks=False)
            if not stat.S_ISREG(st.st_mode):
                continue
            fd = os.open(n, T.NOFOLLOW_FILE, dir_fd=dfd)
            try:
                os.set_blocking(fd, True)
                with os.fdopen(fd, "rb", closefd=False) as f:
                    h = hashlib.sha256()
                    for chunk in iter(lambda: f.read(1 << 20), b""):
                        h.update(chunk)
                    lines.append(h.hexdigest() + "\n")
                    f.seek(0)
                    ids += patch_ids(git, f)
            finally:
                os.close(fd)
    finally:
        os.close(dfd)
    return ids, hashlib.sha256("".join(lines).encode("ascii")).hexdigest()


def check_generation(rs, git, verb):
    """The apply record names the current generation: the series it applied is the series of the current verified saved copy byte for byte (the
    digest the apply recorded; a record without one is of no generation this can name), the branch it made is at its tip, and the commits of
    base..tip are that series, patch for patch. Refused stale-generation or moved otherwise."""
    ap, rid = rs["applied"], rs["id"]
    tip, base, branch = ap["tip"], ap["base"], ap["branch"]
    ids, series = saved_series(rs["saved"], git, verb, rid)
    if not (isinstance(ap.get("series"), str) and re.fullmatch(r"[0-9a-f]{64}", ap["series"])) or ap["series"] != series:
        unverified(verb, rid, "stale-generation")
    rc, _, _ = git(["cat-file", "-e", tip + "^{commit}"])
    if rc != 0:
        unverified(verb, rid, "moved")
    rc, at = git.text(["rev-parse", "--verify", "--quiet", "--end-of-options", "refs/heads/" + branch])
    if rc != 0 or at != tip:
        unverified(verb, rid, "moved")
    rc, _, _ = git(["merge-base", "--is-ancestor", base, tip])
    if rc != 0:
        unverified(verb, rid, "stale-generation")
    rc, log, err = git(["log", "-p", "--reverse", "--binary", "-M", "--no-ext-diff", "--no-textconv", "--no-color", "--no-show-signature",
                        "--diff-algorithm=myers", "--src-prefix=a/", "--dst-prefix=b/", "--format=commit %H", "%s..%s" % (base, tip)])
    if rc != 0 or os.path.getsize(log) > LOG_MAX:
        T.fail("%s: git could not show the commits of the apply of %s (%s); nothing was read" % (verb, rid, T.esc(err.strip()[:200])))
    with open(log, "rb") as f:
        applied = patch_ids(git, f)
    if not applied or applied != ids:
        unverified(verb, rid, "stale-generation")


# ------------------------------------------------------------------------------------------------------------------------------ the scope

def task_scope(saved):
    """The paths of the SCOPE line of the task block in the verified saved copy, or None (the same reading as lib/review_check.py task_scope)."""
    try:
        fd = os.open(os.path.join(saved, "task.md"), T.NOFOLLOW_FILE)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        os.set_blocking(fd, True)
        text = os.read(fd, TEXT_MAX).decode("utf-8", "replace")
    finally:
        os.close(fd)
    m = re.search(r"(?m)^[ \t]*(?:[-*][ \t]+)?SCOPE:[ \t]*(.*)$", text)
    paths = [p for p in re.split(r"[,\s]+", m.group(1)) if p] if m else []
    return None if paths in ([], ["none"]) else paths


def widened(row):
    """The paths qargi review widen added to the run's SCOPE (the lead's registry line, scope_widened)."""
    recs = row.get("scope_widened")
    out = []
    for r in recs if isinstance(recs, list) else []:
        if isinstance(r, dict) and isinstance(r.get("added"), list):
            out += [p for p in r["added"] if isinstance(p, str) and p]
    return out


def in_scope(path, scope):
    """lib/review_check.py in_scope: a pattern with a wildcard matches the whole path, any other entry is the path or a directory above it."""
    import fnmatch
    for s in scope:
        s = s[2:] if s.startswith("./") else s
        if any(c in s for c in "*?["):
            if fnmatch.fnmatchcase(path, s):
                return True
        elif path == s.rstrip("/") or path.startswith(s.rstrip("/") + "/"):
            return True
    return False


# ------------------------------------------------------------------------------------------------------------------------------ the draft

def listing(git, tip, sub, verb):
    """[(mode, type, oid, size, path in the repository)] of the entry sub of the tip and, for a tree, everything below it, judged before any content
    is read (lib/packs_origin.py _judge_listing). [] when the tip holds no such path."""
    import packs_origin as PO
    rc, out, err = git(["ls-tree", "-l", "-z", "--full-tree", tip, "--", sub])
    if rc != 0:
        T.fail("%s: git could not list %s at %s (%s)" % (verb, T.esc(sub), tip[:12], T.esc(err.strip()[:200])))
    with open(out, "rb") as f:
        top = [e for e in PO._parse_listing(f.read(1 << 16)) if e[4] == sub]
    if not top:
        return []
    mode, typ, oid, size, _ = top[0]
    try:
        if typ == "tree" and mode == "040000":
            rc, out, err = git(["ls-tree", "-r", "-l", "-z", "--full-tree", oid])
            if rc != 0:
                T.fail("%s: git could not list the tree of %s (%s)" % (verb, T.esc(sub), T.esc(err.strip()[:200])))
            found = PO._count_records(out)
            if found > PO.FILES_MAX:
                raise PO._too_large(verb, "files", found, PO.FILES_MAX)
            with open(out, "rb") as f:
                entries = PO._parse_listing(f.read())
            PO._judge_listing(entries, verb, PO.LIMITS)
            return [(m, t, o, s, sub + "/" + rel) for m, t, o, s, rel in entries]
        PO._judge_listing([(mode, typ, oid, size, os.path.basename(sub))], verb, PO.LIMITS)
        return [(mode, typ, oid, size, sub)]
    except PO.Refused as e:
        origin_refused(e)


def extract(git, entries, strip, stage, verb):
    """Write the blobs of entries to the stage (a new directory in a private one), each at its path less the prefix strip, with the mode of the tree.
    Returns (files {path: sha256}, exec [paths])."""
    import packs_origin as PO
    out_stage = PO._Stage(stage)
    files, execs = {}, []
    try:
        out_stage.make()
        for mode, _, oid, size, path in sorted(entries, key=lambda e: e[4]):
            rel = path[len(strip):]
            rc, out, err = git(["cat-file", "blob", oid])
            if rc != 0 or os.path.getsize(out) != size:
                T.fail("%s: git could not read the content of %s (%s)" % (verb, T.esc(path), T.esc(err.strip()[:200])))
            with open(out, "rb") as f:
                data = f.read(size)
            files[rel] = out_stage.write(rel, data, PO.MODES[mode])
            if mode == "100755":
                execs.append(rel)
    finally:
        out_stage.close()
    return files, sorted(execs)


def capability_research(o, verb, name):
    """--capability CAP without --research: the report the capability records (lib/capability.py selected_research) is of the candidate its
    interpretation named, an entry of a registry or a skills index. A draft from a run has no such entry, so that report describes another
    candidate than the draft: it is refused (research-entry-mismatch, differs: entry) before the run is read and before the review and the
    plan, until the lead names one, --research DIGEST (held to the draft as any import holds it) or --research none. A capability that no
    record holds, or that records no report, selects none, and the review says so."""
    if o.research is not None or o.capability is None or not o.state:
        return
    import capability as CAPS
    found, r = CAPS.selected_research(o.capability, os.path.abspath(o.state))
    if not found:
        T.say("research: none (capability %s is in no project's record)" % T.esc(o.capability))
    elif r is None:
        T.say("research: none (capability %s records no research report)" % T.esc(o.capability))
    else:
        T.say("research: report %s, which capability %s records for %s, describes that candidate, not this draft: name a report with "
              "--research DIGEST, or go on with --research none" % (r["report"][:16], T.esc(o.capability), T.esc(r["candidate"])))
        T.refuse("research-entry-mismatch", [("verb", verb), ("report", r["report"][:12]), ("name", name), ("moved", "entry")], verb)


def cmd_import(o, kind, run_arg, path):
    verb = "%s import" % kind
    compat = T.compat_given(o)
    T.check_capability(o)
    sub, name = draft_path(kind, path, verb)
    capability_research(o, verb, name)          # before the run is read: the report a capability records is of another candidate
    research = T.check_research(o, verb)        # --research DIGEST: loaded here, held to the draft by the import (research_check)
    rs = resolve(run_arg, verb)
    rid, ap = rs["id"], rs["applied"]
    work = T.private_dir("qargi-draft.")
    o.cleanup.append(work)
    import packs_origin as PO
    try:
        git = Git(rs["repo"], work)
    except PO.OriginError as e:
        T.fail("%s: %s; nothing was read" % (verb, e))
    check_generation(rs, git, verb)
    tip = ap["tip"]
    entries = listing(git, tip, sub, verb)
    if not entries:
        T.fail("%s: the tip %s of run %s holds no %s; nothing was read" % (verb, tip[:12], rid, T.esc(sub)))
    if kind == "skill" and (len(entries) == 1 and entries[0][4] == sub):
        T.fail("%s: a skill draft is a directory %s with SKILL.md; nothing was read" % (verb, T.esc(sub)))
    if kind == "tool" and entries[0][4] != sub:
        T.fail("%s: a tool draft is one file %s; nothing was read" % (verb, T.esc(sub)))
    listed = []
    if kind == "tool":
        lpath = ".qargi-drafts/tools/%s.tools-list.json" % name
        listed = listing(git, tip, lpath, verb)
        if listed and (len(listed) != 1 or listed[0][4] != lpath):
            T.fail("%s: the tool listing of a draft is one file %s; nothing was read" % (verb, lpath))
    scope = task_scope(rs["saved"])
    if scope is None:
        path_refused(verb, "outside-scope", "the task block of run %s records no SCOPE, so no draft of it lies inside one; nothing was read" % rid)
    scope = scope + [p for p in widened(rs["row"]) if p not in scope]
    outside = [e[4] for e in entries + listed if not in_scope(e[4], scope)]
    if outside:
        path_refused(verb, "outside-scope", "%s lies outside the SCOPE of run %s (%s); nothing was read"
                     % (T.esc(outside[0]), rid, T.esc(", ".join(scope))))
    stage = os.path.join(work, "stage")
    if kind == "skill":
        files, execs = extract(git, entries, sub + "/", stage, verb)
    else:
        files, execs = extract(git, entries, os.path.dirname(sub) + "/", stage, verb)
    if listed:
        lst = os.path.join(work, "listing")
        extract(git, listed, os.path.dirname(sub) + "/", lst, verb)
        o.tool_list_file = os.path.join(lst, os.path.basename(listed[0][4]))
    content_res = {"type": "authored", "entry": "tree" if kind == "skill" else "blob", "files": files, "exec": execs}
    content = T.content_of(kind, stage, content_res, verb)
    if kind == "tool":
        import packs_check as C
        import tool_lint
        broken = tool_lint.draft_problems(C.read_tool(content))
        if broken:
            draft_refused(verb, broken[0], name)
    requested, observed = requested_of(rs), observed_of(rs)
    o.name = name
    draft = {"run": rid, "generation": rs["generation"], "tip": tip}

    def origin_for(base):
        return {"type": "authored", "run": rid, "generation": rs["generation"], "tip": tip, "branch": ap["branch"], "path": sub,
                "requested": requested, "observed": observed, "fetched": T.now(), "baseline": base}
    T.say("draft of run %s: generation %s, read from the tip %s that its apply recorded (branch %s), not from a branch name or a clone"
          % (rid, rs["generation"], tip, T.esc(ap["branch"])))
    T.say("requested: member %s, runtime %s, model %s" % (requested["member"], requested["runtime"], requested["model"]))
    T.say("observed: member %s, runtime %s, model %s (no lead-owned record shows the identity of the runtime)"
          % (observed["member"], observed["runtime"], observed["model"]))
    srcrec = "run %s generation %s tip %s path %s" % (rid, rs["generation"], tip[:12], sub)
    rc = T.import_content(o, kind, verb, content, content_res, compat, research, srcrec, origin_for, draft=draft)
    if rc == 0:
        T.say("scratch branch: %s holds the draft and is never merged (qargi feature merge refuses it); once the draft is stored, delete it: "
              "git branch -D %s" % (T.esc(ap["branch"]), T.esc(ap["branch"])))
    return rc


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) < 2 or argv[0] != "import" or argv[1] not in ("skill", "tool"):
        sys.stderr.write(USAGE + "\n")
        return 2
    kind = argv[1]
    verb = "%s import" % kind
    o = None
    try:
        T.require_lead(verb)                  # a member's run is refused before the arguments are read
        rest, run_arg, path = [], None, None
        i = 2
        while i < len(argv):
            a = argv[i]
            if a in ("--from-run", "--path"):
                if i + 1 >= len(argv) or (run_arg if a == "--from-run" else path) is not None:
                    T.fail("%s needs a value, once" % a, 2)
                if a == "--from-run":
                    run_arg = argv[i + 1]
                else:
                    path = argv[i + 1]
                i += 2
            else:
                rest.append(a)
                i += 1
        o = T.Opts(rest)
        if o.args or not run_arg or path is None:
            T.fail("import --from-run takes no SOURCE and needs --from-run RUN and --path PATH (%s)" % USAGE, 2)
        given = [k for k in ("name", "ref", "commit", "tool_list_file", "set_origin", "source", "registry_entry") if getattr(o, k) is not None]
        if given:
            T.fail("import --from-run takes no --%s: the draft's path names the pack, and its tool listing is the draft's own NAME.tools-list.json"
                   % given[0].replace("_", "-"), 2)
        if o.compat is None:
            T.fail("import --from-run needs --compat", 2)
        return cmd_import(o, kind, run_arg, path)
    except T.Stop as e:
        return e.code
    finally:
        import shutil
        for d in (o.cleanup if o else []):
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.exit(code)

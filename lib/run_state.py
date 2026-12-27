#!/usr/bin/env python3
"""The state of the local runs, as the lead's registry ($STATE/local-runs.jsonl) and each run's own evidence give it: the one reader of it.

open_runs lists the runs of a project that still need the lead, with what each waits for (prepared, not verified; verified, not applied;
applied, not merged; inspection failed; nested run hold), and closing gives the command that settles one, or the advice to preserve and
inspect it where its evidence does not support a command. lib/lead_usage.py (compact-check, open-runs, the advice line) and lib/lead_state.py
(move-check) read the runs here, and feature finish refuses on what open-runs lists (lib/feature.sh open_run_gate parses its lines).

read gives every run of the registry that a caller selects, attached to its stored project, with its stage:
  prepared, verified, applied, merged     the run waits for verify, for its work to be taken in, for that work to be merged; merged: it waits only for a clean
  closed, cleaned                          the registry marks it (local close --applied-by-am, local clean); nothing else is read for it
  held                                     a nested run hold: its RUN or TMP holds another registration (or the other way round)
  inspection-failed                        its evidence cannot be read or does not agree: preserve it and inspect it
  gone                                     a legacy run (no lifecycle mark) whose directory is not here
OPEN are the stages that still need the lead, the ones open_runs lists; open_runs and read share one classification of a row (stage_of).

Which record decides. For a row the registry marks lifecycle, the lead's private records decide: the lifecycle record (STATE/attempts/ID), the
saved copy's attempt marker (STATE/runs/ID/attempt) and the private apply record (STATE/apply/ID.json); the stage is read from them only
through the registry line that is the run's own authority (lib/attempts.py registry_row: exactly one line with the id, under the same path, and
no line that does not parse and names the id). When the registry and the lifecycle record disagree (no such line, a second one, a record of
another run, a request that names another project, class or profile than the line), the run is inspection-failed, never a stage of either. The
marks cleaned and closed of the line decide without any other read. The files in RUN are the member's to write: nothing in them decides a
stage of a lifecycle run. What a Run shows beside its stage from them (output: the status of RUN/out/manifest.json of a prepared run, marked
as the member's; liveness: RUN/dispatch.json, as lib/local_list.py reads it) decides nothing; a verified run's output is read from the lead's
saved copy. A legacy row is staged from its marker files (RUN/applied, RUN/verified), as the gate has always staged it, and its text says so.

The authority of a read (authority=):
  per-row   the path of the gates: each lifecycle row is observed through its own authority (lib/attempts.py observe_apply, which reads the
            registry again under its shared lock), and a registry line that cannot be read is an error of the whole read (OpenRunsError).
            open_runs (feature finish, compact-check, move-check, the advice line) reads only this way; read() reads this way unless asked.
  snapshot  for display only, and no gate reads it: the registry is read once, under one hold of its shared lock (no lock file is made; a
            registry no writer ever locked is read without one), and each row's authority is found in those same bytes by the same
            registry_row, so every run gets the stage the per-row path gives it on the same state (tests/test_run_state.py pins it). It does not
            read the registry again for each row, so it costs one registry read and one record read for each selected row that is not cleaned
            or closed. lenient=True, only with it: a line the strict read refuses is passed over and counted in Runs.unread (a run that only
            such a line names is not shown; a run whose id such a line also holds is inspection-failed, as its own authority makes it), so a
            list built on it says how many lines it did not read and never shows fewer runs without saying so. An unreadable registry file
            is an error in every mode.
Moving a gate to the snapshot path is not done here; it would change what a gate reads.

Each lifecycle row's merged test is lib/merged.py's, which local list and local clean ask too: it is asked for each applied run in the registry's
order, with the ref journal read once and the repository's journal key resolved once for all of them, against the repository of the stored
project the row belongs to (a row of no stored project is tested against its own repository, and its Run says project None).

Read-only; python3 -I, standard library only. The command line is for local list:
  run_state.py stages --state S --conf C [--lenient]   NUL-ended run directories on standard input; for each, NUL-ended, the directory and its
                                                       stage (a snapshot read; the projects of C/projects/*.json); a directory the registry
                                                       does not name gets the word unregistered (not a stage). Exit 0; 2 when the registry
                                                       cannot be read, with the reason on standard error, or for a usage error."""
import argparse, fcntl, json, os, re, shlex, stat, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))


def clean(s):
    return re.sub(r"[\x00-\x1f\x7f]", "", s) if isinstance(s, str) else ""


def git(repo, *args):
    if not repo:
        return None
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", repo] + list(args), capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env=env, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


class OpenRunsError(Exception):
    """A fixed refusal reason safe to show when enumeration failed."""


REGISTRY = "local-runs.jsonl"
UNREAD = "cannot read the open-run registry (unreadable or malformed records)"


def _registry_bytes(path):
    """The bytes of the registry at PATH as the listing reads it (a link is followed), or None when there is none (a link that names nothing is an error)."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        if not os.path.lexists(path):
            return None
        raise OpenRunsError("cannot read the open-run registry (dangling registry)") from None
    except OSError:
        raise OpenRunsError("cannot read the open-run registry") from None
    try:
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise OpenRunsError("cannot read the open-run registry (not a regular file)")
            return f.read()
    except OSError:
        raise OpenRunsError(UNREAD) from None


def _decode(data, lenient=False):
    """The text of the registry's bytes. Strict: a byte that is not UTF-8 makes the whole registry unreadable. Lenient: it is kept as an escaped
    surrogate, which makes only its own line unreadable (_rows)."""
    try:
        return data.decode("utf-8", "surrogateescape" if lenient else "strict")
    except ValueError:
        raise OpenRunsError(UNREAD) from None


def _rows(snapshot, strict=True, lenient=False):
    """(rows, unread) of the registry's text. Strict about every line unless LENIENT: then a line it would refuse is passed over and counted."""
    sys.path.insert(0, HERE)
    import attempts as A
    rows, unread = [], 0

    def text(value):
        return isinstance(value, str) and bool(value.strip()) and clean(value) == value

    def row_of(line):
        line.encode("utf-8")  # A byte that is not UTF-8 (read for a lenient snapshot as an escaped surrogate) makes the line unreadable.
        r = A.decode(line)
        if not isinstance(r, dict) or not text(r.get("run")) or not os.path.isabs(r["run"]):
            raise ValueError()
        # Compact can display runs without all the labels required by the
        # finish TSV, but neither reader can safely skip a damaged line.
        if strict and not (text(r.get("base")) and text(r.get("slug")) and text(r.get("ability") or r.get("role"))):
            raise ValueError()
        for key in ("run", "repo", "url", "base", "slug", "ability", "role", "cleaned", "closed"):
            value = r.get(key)
            if value is None:
                continue
            if not isinstance(value, str) or clean(value) != value:
                raise ValueError()
            value.encode("utf-8")  # Reject escaped lone surrogates before path lookup or output.
        if not (text(r.get("repo")) or text(r.get("url"))):
            # Identity is needed to attribute work that can still exist.
            # Confirm absence without following a final link; an unreadable
            # path is not absent. No record is rewritten or granted authority.
            if os.path.normpath(r["run"]) != r["run"]:
                raise ValueError()
            try:
                os.lstat(r["run"])
            except FileNotFoundError:
                pass
            else:
                raise ValueError()
        if r.get("answers") is not None and not isinstance(r["answers"], dict):
            raise ValueError()
        return r

    try:
        for line in snapshot.splitlines():
            try:
                rows.append(row_of(line))
            except (A.Refuse, OSError, ValueError, RecursionError):
                if not lenient:
                    raise
                unread += 1
        if strict:  # Only an identical registered name replaces a row. Links can change.
            rows = list({r["run"]: r for r in rows}.values())
        return rows, unread
    except (A.Refuse, OSError, ValueError, RecursionError):
        raise OpenRunsError(UNREAD) from None


def registry_snapshot(state, *, strict=True):
    """Parse and validate one complete snapshot; a missing new registry is empty."""
    data = _registry_bytes(os.path.join(state, REGISTRY))
    return [] if data is None else _rows(_decode(data), strict)[0]


def registry(state, strict=False):
    return registry_snapshot(state, strict=strict)


class Journal:
    """The records of the lead's ref journal (lib/merged.py journal_records), read when a merged test first needs them and kept for the
    others: a list of them iterates as the file read again would."""

    def __init__(self, M, state):
        self.M, self.state, self.recs = M, state, None

    def __iter__(self):
        if self.recs is None:
            self.recs = list(self.M.journal_records(self.state))
        return iter(self.recs)


def merged_check(state):
    """A function with the arguments of lib/merged.py merged (repo, tip, state, branch, answers) and its answers, for all the runs one open_runs
    reads: the ref journal is parsed once, the journal key of each repository resolved once (journal_keys), and the refs that settle nothing
    built once for each set of answers, as merged_batch shares them. Each run is still asked at its own place in the order, so a failure
    of git for one run is that run's, as it was."""
    sys.path.insert(0, HERE)
    import merged as M
    recs, skips, keys = Journal(M, state), {}, {}

    def merged(repo, tip, state, branch=None, answers=None):
        """True when the run's applied tip is merged: lib/merged.py, the test local list and local clean use too (a tip the lead rewrote counts by its new
        commit; the tip the lead's journal records for BRANCH's review:apply replaces the file's; a bridge branch and a ref the run's answers declare
        owned settle nothing)."""
        if not repo:
            return False
        try:
            key = json.dumps(answers)
        except (TypeError, ValueError, RecursionError):
            skip = M.excluder(answers)
        else:
            if key not in skips:
                skips[key] = M.excluder(answers)
            skip = skips[key]
        return M.merged_tip(repo, tip, state, branch, answers, recs, skip, keys) == 0
    return merged


INSPECTION_FAILED = "inspection failed"
NESTED_HOLD = "nested run hold"


def nested_holds(records):
    """Indices whose RUN or TMP contains another registration, including an equal path.

    Reserve both spellings before filtering. Closed runs can still have evidence.
    Each ancestor records the sole row below it, or None for multiple rows. This
    counts a run and its own TMP together and never probes paths pairwise.
    """
    from attempts import ancestors, registered_paths
    roots, owners = {}, {}
    try:
        for i, row in enumerate(records):
            if row.get("cleaned"):
                continue
            # A shared parent link is a dependency, never a removal root.
            roots[i], paths = registered_paths(row)
            for name in paths:
                for path in ancestors(name):
                    if owners.setdefault(path, i) != i:
                        owners[path] = None
    except (OSError, ValueError, RecursionError):
        raise OpenRunsError("cannot inspect registered RUN and TMP paths; preserve the runs and inspect the registry") from None
    return {i for i, paths in roots.items() if any(owners[path] is None for path in paths)}


class OpenRun(tuple):
    """(run dir, slug, role, base, what), with registry and private apply evidence for closing advice."""
    cls = None
    apply_status = private_tip = private_branch = repo = None


STAGES = ("prepared", "verified", "applied", "merged", "closed", "cleaned", "held", "inspection-failed", "gone")
OPEN = ("prepared", "verified", "applied", "held", "inspection-failed")
WHAT = {"prepared": "prepared, not verified", "verified": "verified, not applied", "applied": "applied, not merged",
        "held": NESTED_HOLD, "inspection-failed": INSPECTION_FAILED}       # the words open_runs gives (the finish gate parses them)
TEXT = dict(WHAT, merged="merged, not cleaned", closed="closed, not cleaned", cleaned="cleaned", gone="a legacy run whose directory is gone")
REPORT_TEXT = "verified (a report): read it, then clean"                  # a verified read-only run: a report is never applied
LEGACY_TEXT = " (a legacy run: read from the marker files in its directory, which the member can write)"
RUN_ID = re.compile(r"qargi\.[A-Za-z0-9]{6}")


def per_row(state):
    """observe(row) of the gate: (store, private apply record, whether the current attempt is verified), each lifecycle row through its own authority."""
    sys.path.insert(0, HERE)
    import attempts as A

    def observe(r):
        store, applied = A.observe_apply(state, r)
        verified = not applied and "lifecycle" in r and A.current_verified(store)
        return store, applied, verified
    return observe


def stage_of(state, r, held, merged, repo, observe):
    """(stage, private apply record or None, store or None, legacy) of a registry row that is neither cleaned nor closed: the one classification
    of open_runs and read. OBSERVE gives the row's evidence through its authority (per_row, or a snapshot's); MERGED is merged_check's test, asked
    against REPO. Only the lead's records decide a lifecycle row; a legacy row is read from its marker files, as it has always been."""
    sys.path.insert(0, HERE)
    import attempts as A
    d = r["run"]
    try:
        store, applied, verified = observe(r)
        if held:
            return "held", None, None, False
        if applied:
            if applied["status"] != "done" or not merged(repo, applied["tip"], state, answers=r.get("answers")):
                return "applied", applied, store, False
            return "merged", applied, store, False
        if "lifecycle" in r:
            return ("verified" if verified else "prepared"), None, store, False
    except (A.Refuse, OSError, ValueError):
        return "inspection-failed", None, None, False
    if not os.path.isdir(d):
        return "gone", None, None, False
    if os.path.exists(os.path.join(d, "applied")):
        try:
            with open(os.path.join(d, "applied"), errors="replace") as f:
                words = f.read().split()
        except OSError:
            words = []
        tip, branch = (words[1] if len(words) > 1 else ""), (words[0] if words else None)
        if not merged(repo, tip, state, branch, r.get("answers") if isinstance(r.get("answers"), dict) else None):
            return "applied", None, None, True
        return "merged", None, None, True
    if os.path.exists(os.path.join(d, "verified")):
        return "verified", None, None, True
    return "prepared", None, None, True


def open_runs(state, repo, url, records=None, feature=None):
    """The runs of this project that still need the lead: [OpenRun (run dir, slug, role, base, what)]."""
    sys.path.insert(0, HERE)
    import attempts  # noqa: F401  (nested_holds imports from it)
    rp = os.path.realpath(repo) if repo else ""
    records = registry(state) if records is None else list(records)
    held = nested_holds(records)
    merged = merged_check(state)
    observe = per_row(state)
    res = []
    for i, r in enumerate(records):
        if r.get("cleaned") or r.get("closed"):
            continue                                      # cleaned, or closed (local close --applied-by-am: taken in by hand)
        if feature is not None and r.get("base") != "feature/" + feature:
            continue
        local = r.get("repo") and rp and os.path.realpath(r["repo"]) == rp
        same = local or (r.get("url") and url and r["url"] == url)
        if not same:
            continue
        stage, applied, _, _ = stage_of(state, r, i in held, merged, repo, observe)
        if stage not in OPEN:
            continue                                      # merged, or a legacy run whose directory is gone
        res.append(_open_run(OpenRun, r, WHAT[stage], applied, rp if local else None))
    return res


def _open_run(kind, r, what, applied, repo):
    base, slug, role = clean(str(r.get("base") or "")), clean(str(r.get("slug") or "")), clean(str(r.get("ability") or r.get("role") or ""))
    run = kind((r["run"], slug, role, base, what))
    run.cls = r.get("class") if r.get("class") in ("write", "read-only") else None
    if applied:
        run.apply_status = applied["status"]
        if run.apply_status in ("built", "done"):
            run.private_tip = applied["tip"]
            run.private_branch = applied["branch"]
            run.repo = repo
    return run


# ---- the display reader ------------------------------------------------------------------------------------------------


class Runs(list):
    """The Runs of a read, in the registry's order. unread: the lines of the registry a lenient snapshot passed over (0 in every other read)."""
    unread = 0


class Run(OpenRun):
    """One registry row as read() reads it, for display. A tuple like OpenRun (run dir, slug, role, base, what: the words open_runs gives an
    open run, TEXT of the stage for another), so closing() advises on an open one as on the gate's, with:
      run, slug, role, base, cls, url, started (the registry's time of prepare)
      project       the stored project the row is attached to; None: no stored project, and its merged test used the row's own repository
      repo          the real path of that repository, when the row names it (as OpenRun)
      stage, text   STAGES; what a display shows: TEXT of the stage, REPORT_TEXT for a verified read-only run, LEGACY_TEXT added for a legacy run
      legacy        staged from the marker files in RUN, which the member can write (a legacy row whose directory is here)
      verified_at   the time of the current verification of a verified lifecycle run
      apply_status, private_tip, private_branch   from the lead's private apply record (as OpenRun)
      directory     whether RUN is a directory here; None for a cleaned or closed run, which is not looked at
      saved         the lead's saved copy of a verified lifecycle run
      output        {status: DONE, BLOCKED or unreadable, source: saved or member}, None when there is no manifest
      liveness      lib/local_list.py's STATE of a prepared run with a directory (prepared, waiting, running, ended, unknown)
    Output and liveness are read from files the member can write (a verified run's output: from the saved copy) and decide nothing."""
    project = url = started = stage = text = verified_at = directory = saved = output = liveness = None
    legacy = False

    @property
    def run(self):
        return self[0]

    @property
    def slug(self):
        return self[1]

    @property
    def role(self):
        return self[2]

    @property
    def base(self):
        return self[3]



class _Snapshot:
    """One read of the registry, under one hold of its shared lock: the bytes the rows are parsed from (raw, None when there is no registry), the
    bytes in which each row's authority is found (data, None when there is none), or the refusal that Store.registry would raise on this state for
    every row (error).

    The bytes are read as Store.registry reads them (lib/attempts.py: the state directory anchored with no link followed, the lock a plain file of
    the lead, the registry a private plain file of at most MAX_REGISTRY bytes), and parsed from the same read when that read succeeds. When it
    does not, the rows are read as the per-row path reads them (registry_snapshot), still under the lock when it was taken. The lock file is never
    made and its mode never changed: a display writes nothing."""

    def __init__(self, state, A):
        self.data, self.error, lock, fd = None, None, None, None
        path = os.path.join(state, REGISTRY)
        try:
            try:
                fd = A.directory(os.path.realpath(state))
            except (A.Refuse, OSError) as e:
                self.error = e
            if fd is not None:
                try:
                    lock = os.open(REGISTRY + ".lock", os.O_RDWR | A.NOFOLLOW, dir_fd=fd)
                except FileNotFoundError:
                    pass                                  # no writer ever locked it; Store.registry would make the lock and read
                except OSError as e:
                    self.error = e
                else:
                    st = os.fstat(lock)
                    if not (stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.geteuid()):
                        self.error = A.Refuse("not an owner-owned plain registry lock")
                    else:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_SH)
                        except OSError as e:
                            self.error = e
            if fd is not None and self.error is None:
                try:
                    self.data = A.read_at(fd, REGISTRY, A.MAX_REGISTRY, 0o600)
                except FileNotFoundError:
                    pass
                except (A.Refuse, OSError) as e:
                    self.error = e
            self.raw = self.data if self.data is not None else _registry_bytes(path)
        finally:
            if lock is not None:
                os.close(lock)
            if fd is not None:
                os.close(fd)


def _snapshot_store(A):
    class SnapshotStore(A.Store):
        """A Store whose registry is a snapshot's bytes (registry_row, the function Store.registry asks), and whose record is read once."""

        def __init__(self, run, snapshot):
            super().__init__(run)
            self.snapshot, self.record = snapshot, None

        def registry(self, require_file=False):
            snap = self.snapshot
            if snap.error is not None:
                raise snap.error.with_traceback(None)
            if snap.data is None:
                A.need(not require_file, "registry file is missing")
                return None
            return A.registry_row(snap.data, self.id, self.run)

        def show(self):
            if self.record is None:
                self.record = super().show()
            return self.record
    return SnapshotStore


def snapshot_observe(state, snapshot):
    """observe(row) of a snapshot: what lib/attempts.py observe_apply and current_verified do, with the authority found in the snapshot's bytes."""
    sys.path.insert(0, HERE)
    import attempts as A
    Store = _snapshot_store(A)

    def observe(r):
        if "lifecycle" not in r and not RUN_ID.fullmatch(os.path.basename(r["run"])):
            return None, None, False                      # legacy paths without a lifecycle id
        store = Store(r["run"], snapshot)
        A.need(store.root == os.path.realpath(state), "state root mismatch")
        if "lifecycle" in r:
            store.show()
        else:
            store.check_no_remnants()
        applied = A.applied_record(store)
        if applied:
            A.need(type(applied.get("schema", 1)) is int and applied.get("schema", 1) == 1, "unsupported private apply record")
        verified = not applied and "lifecycle" in r and A.current_verified(store)
        return store, applied, verified
    return observe


MAX_MANIFEST = 1 << 20


def output_of(directory, source):
    """{status, source} of DIRECTORY/out/manifest.json: DONE or BLOCKED, else unreadable; None when there is none. No link is followed on the way
    (the directory, out, the manifest), only a regular file of at most 1 MiB is read: the member's files are read as data, never trusted."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    fds = []
    try:
        fds.append(os.open(directory, flags | os.O_DIRECTORY))
        fds.append(os.open("out", flags | os.O_DIRECTORY, dir_fd=fds[-1]))
        fds.append(os.open("manifest.json", flags, dir_fd=fds[-1]))
        st = os.fstat(fds[-1])
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_MANIFEST:
            status = "unreadable"
        else:
            data = os.read(fds[-1], MAX_MANIFEST + 1)
            doc = json.loads(data.decode("utf-8")) if len(data) <= MAX_MANIFEST else None
            status = doc.get("status") if isinstance(doc, dict) else None
            status = status if status in ("DONE", "BLOCKED") else "unreadable"
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError):
        status = "unreadable"
    finally:
        for fd in fds:
            os.close(fd)
    return {"status": status, "source": source}


def projects_of(conf):
    """[(name, repo, url)] of the stored projects (CONF/projects/NAME.json), by name, read as the open-runs command reads one: answers whose project
    is the name and whose repo is an object with a path or a url of plain text. A file that is not such answers attaches no run."""
    found = []
    try:
        names = sorted(os.listdir(os.path.join(conf, "projects")))
    except OSError:
        return found
    for f in names:
        name = f[:-5] if f.endswith(".json") else ""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            continue
        try:
            with open(os.path.join(conf, "projects", f), encoding="utf-8") as stream:
                answers = json.load(stream)
        except (OSError, ValueError, RecursionError):
            continue
        if not isinstance(answers, dict) or answers.get("project") != name or not isinstance(answers.get("repo"), dict):
            continue
        identity = answers["repo"]
        path, url = identity.get("path"), identity.get("url")
        if any(v is not None and (not isinstance(v, str) or clean(v) != v) for v in (path, url)):
            continue
        repo = os.path.expanduser(path) if isinstance(path, str) else ""
        url = url or ""
        if repo.strip() or url.strip():
            found.append((name, repo, url))
    return found


def read(state, projects, select=None, authority="per-row", lenient=False):
    """Runs: a Run for each registry row of STATE that SELECT keeps, in the registry's order.

    PROJECTS: [(name, repo, url)] (projects_of): a row belongs to the first whose repository is the row's (by real path) or whose url is the row's,
    as open_runs attaches a row to its project; its merged test asks that project's repository. SELECT(run, project, base) -> bool, asked before
    anything of the row is read; cleaned and closed rows are read no further. AUTHORITY: "per-row" (the gates' path, the default) or "snapshot"
    (display only: one registry read; see the module text). LENIENT, only with the snapshot: pass over and count the lines a strict read refuses.
    Raises OpenRunsError when the registry cannot be read (or, unless lenient, when a line of it cannot)."""
    sys.path.insert(0, HERE)
    import attempts as A
    if authority == "per-row":
        if lenient:
            raise ValueError("a lenient read is the display snapshot's alone")
        records, unread, observe = registry(state), 0, per_row(state)
    elif authority == "snapshot":
        snap = _Snapshot(state, A)
        records, unread = ([], 0) if snap.raw is None else _rows(_decode(snap.raw, lenient), strict=False, lenient=lenient)
        observe = snapshot_observe(state, snap)
    else:
        raise ValueError("authority is per-row or snapshot")
    attach = [(name, os.path.realpath(repo) if repo else "", repo, url) for name, repo, url in projects]
    held = nested_holds(records)
    merged = merged_check(state)
    res = Runs()
    res.unread = unread
    real = {}                                              # the real path of each repository a row names, resolved once
    for i, r in enumerate(records):
        own = r.get("repo") or None
        if own and own not in real:
            real[own] = os.path.realpath(own)
        project, repo, rp, local = None, own, real.get(own, ""), bool(own)
        for name, prp, prepo, purl in attach:
            mine = bool(own and prp and real[own] == prp)
            if mine or (r.get("url") and purl and r["url"] == purl):
                project, repo, rp, local = name, prepo, prp, mine
                break
        if select is not None and not select(r["run"], project, r.get("base")):
            continue
        if r.get("cleaned") or r.get("closed"):
            stage, applied, store, legacy = ("cleaned" if r.get("cleaned") else "closed"), None, None, False
        else:
            stage, applied, store, legacy = stage_of(state, r, i in held, merged, repo, observe)
        text = TEXT[stage]
        if stage == "verified" and r.get("class") == "read-only":
            text = REPORT_TEXT
        run = _open_run(Run, r, WHAT.get(stage, TEXT[stage]), applied, rp if local else None)
        run.stage, run.text, run.legacy, run.project = stage, text + (LEGACY_TEXT if legacy else ""), legacy, project
        run.url = clean(r["url"]) if isinstance(r.get("url"), str) else None
        run.started = clean(r["started"]) if isinstance(r.get("started"), str) else None
        if stage in ("cleaned", "closed"):
            res.append(run)
            continue
        run.directory = os.path.isdir(r["run"])
        if stage == "verified" and store is not None and not legacy:
            try:
                run.verified_at = store.show()["attempts"][-1]["verified"]["at"]
            except (A.Refuse, OSError, ValueError, KeyError, TypeError):
                pass
            run.saved = os.path.join(store.root, "runs", store.id)
            run.output = output_of(run.saved, "saved")
        elif stage == "prepared" and run.directory:
            run.output = output_of(r["run"], "member")
            import local_list
            run.liveness = local_list.state_of(r["run"])[0]
        res.append(run)
    return res


def read_only(d, cls=None):
    """True when the lead's registry identifies a read-only run."""
    return cls == "read-only"


def has_report(d):
    sys.path.insert(0, HERE)
    import reports
    return reports.present(os.path.join(d, "out"))


def closing(run):
    """Give a closing command only when the run's evidence supports it."""
    d, slug, role, base, what = run
    if what == INSPECTION_FAILED:
        return "preserve the run, keep its output and inspect the private attempt and apply records"
    if what == NESTED_HOLD:
        return "preserve RUN, TMP and their contents and inspect the overlapping registrations"
    if getattr(run, "cls", None) not in ("write", "read-only"):
        return "the lead's registry has no valid class for %s; inspect the registry" % d
    if read_only(d, getattr(run, "cls", None)):
        if has_report(d):
            return "qargi local clean %s" % d
        return "qargi local clean %s (once the member has written OUT/report.md; --discard drops the run)" % d
    name = base[len("feature/"):] if base.startswith("feature/") else "NAME"
    if what == "prepared, not verified":
        return "qargi local verify %s (then take its work in, or drop it with qargi local clean %s --discard)" % (d, d)
    if what == "verified, not applied":
        return "qargi local close %s --applied-by-am (when you applied its patches by hand with git am); else qargi review apply %s, qargi feature merge %s agent/%s, qargi local clean %s" % (d, d, name, slug, d)
    if run.apply_status in ("started", "built"):
        return "preserve and inspect the unfinished private apply" + (" at " + run.private_tip if run.private_tip else "")
    if not run.private_tip:
        return "preserve the run and inspect the applied marker and ref journal"
    branch = run.private_branch
    if (run.repo and base.startswith("feature/") and branch.isprintable() and not branch.startswith("-")
            and git(run.repo, "show-ref", '--verify', '--hash', "refs/heads/" + branch) == run.private_tip + "\n"):
        return "qargi feature merge %s %s, then qargi local clean %s" % tuple(map(shlex.quote, (name, branch, d)))
    return "preserve and inspect applied commit %s before merging" % run.private_tip


def cmd_stages(a):
    """run_state.py stages: the stage of each run directory on standard input, by real path (the registry's last row for it wins, as local list's)."""
    wanted = [os.fsdecode(p) for p in sys.stdin.buffer.read().split(b"\0") if p]
    keys = {os.path.realpath(d) for d in wanted}
    try:
        runs = read(a.state, projects_of(a.conf), select=lambda run, project, base: os.path.realpath(run) in keys,
                    authority="snapshot", lenient=a.lenient)
    except OpenRunsError as e:
        print("qargi: " + str(e), file=sys.stderr)
        return 2
    stage = {os.path.realpath(run.run): run.stage for run in runs}
    if runs.unread:
        print("qargi: %d line%s of the lead's registry of local runs cannot be read; a run that only %s names shows as unregistered"
              % (runs.unread, "" if runs.unread == 1 else "s", "it" if runs.unread == 1 else "they"), file=sys.stderr)
    out = sys.stdout.buffer
    for d in wanted:
        for field in (d, stage.get(os.path.realpath(d), "unregistered")):
            out.write(os.fsencode(field) + b"\0")
    out.flush()
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="run_state.py", allow_abbrev=False)
    sub = p.add_subparsers(dest="verb", required=True)
    st = sub.add_parser("stages", allow_abbrev=False)
    st.add_argument("--state", required=True)
    st.add_argument("--conf", required=True)
    st.add_argument("--lenient", action="store_true")
    a = p.parse_args(argv)
    return cmd_stages(a)


if __name__ == "__main__":
    sys.exit(main())

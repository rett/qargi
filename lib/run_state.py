"""The state of the local runs, as the lead's registry ($STATE/local-runs.jsonl) and each run's own evidence give it: the one reader of it.

open_runs lists the runs of a project that still need the lead, with what each waits for (prepared, not verified; verified, not applied;
applied, not merged; inspection failed; nested run hold), and closing gives the command that settles one, or the advice to preserve and
inspect it where its evidence does not support a command. lib/lead_usage.py (compact-check, open-runs, the advice line) and lib/lead_state.py
(move-check) read the runs here, and feature finish refuses on what open-runs lists (lib/feature.sh open_run_gate parses its lines).

Each lifecycle row is observed through its own authority (lib/attempts.py observe_apply, which reads the registry again under its shared
lock and refuses an ambiguous run id): the path of the gate, the same for every caller. Whether applied work is merged is lib/merged.py's
test, which local list and local clean ask too: open_runs asks it for each applied run in the registry's order, with the ref journal read
once and the repository's journal key resolved once for all of them.

Read-only; python3 -I, standard library only. No command line of its own: lib/lead_usage.py is the one."""
import json, os, re, shlex, stat, subprocess, sys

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


def registry_snapshot(state, *, strict=True):
    """Parse and validate one complete snapshot; a missing new registry is empty."""
    sys.path.insert(0, HERE)
    import attempts as A
    path = os.path.join(state, "local-runs.jsonl")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        if not os.path.lexists(path):
            return []
        raise OpenRunsError("cannot read the open-run registry (dangling registry)") from None
    except OSError:
        raise OpenRunsError("cannot read the open-run registry") from None
    try:
        with os.fdopen(fd, encoding="utf-8") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise OpenRunsError("cannot read the open-run registry (not a regular file)")
            snapshot = f.read()
        rows = []
        def text(value):
            return isinstance(value, str) and bool(value.strip()) and clean(value) == value
        for line in snapshot.splitlines():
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
            rows.append(r)
        if strict:  # Only an identical registered name replaces a row. Links can change.
            return list({r["run"]: r for r in rows}.values())
        return rows
    except (A.Refuse, OSError, ValueError, RecursionError):
        raise OpenRunsError("cannot read the open-run registry (unreadable or malformed records)") from None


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
    reads: the ref journal is parsed once, the journal key of each repository resolved once (git_common), and the refs that settle nothing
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


def open_runs(state, repo, url, records=None, feature=None):
    """The runs of this project that still need the lead: [OpenRun (run dir, slug, role, base, what)]."""
    sys.path.insert(0, HERE)
    import attempts as A
    rp = os.path.realpath(repo) if repo else ""
    records = registry(state) if records is None else list(records)
    held = nested_holds(records)
    merged = merged_check(state)
    res = []
    for i, r in enumerate(records):
        d = r["run"]
        if r.get("cleaned") or r.get("closed"):
            continue                                      # cleaned, or closed (local close --applied-by-am: taken in by hand)
        if feature is not None and r.get("base") != "feature/" + feature:
            continue
        local = r.get("repo") and rp and os.path.realpath(r["repo"]) == rp
        same = local or (r.get("url") and url and r["url"] == url)
        if not same:
            continue
        base, slug, role = clean(str(r.get("base") or "")), clean(str(r.get("slug") or "")), clean(str(r.get("ability") or r.get("role") or ""))

        def add(what, applied=None):
            run = OpenRun((d, slug, role, base, what))
            run.cls = r.get("class") if r.get("class") in ("write", "read-only") else None
            if applied:
                run.apply_status = applied["status"]
                if run.apply_status in ("built", "done"):
                    run.private_tip = applied["tip"]
                    run.private_branch = applied["branch"]
                    run.repo = rp if local else None
            res.append(run)
        try:
            store, applied = A.observe_apply(state, r)
            verified = not applied and "lifecycle" in r and A.current_verified(store)
            if i in held:
                add(NESTED_HOLD)
                continue
            if applied:
                if applied["status"] != "done" or not merged(repo, applied["tip"], state, answers=r.get("answers")):
                    add("applied, not merged", applied)
                continue
            if "lifecycle" in r:
                add("verified, not applied" if verified else "prepared, not verified")
                continue
        except (A.Refuse, OSError, ValueError):
            add(INSPECTION_FAILED)
            continue
        if not os.path.isdir(d):
            continue
        if os.path.exists(os.path.join(d, "applied")):
            try:
                with open(os.path.join(d, "applied"), errors="replace") as f:
                    words = f.read().split()
            except OSError:
                words = []
            tip, branch = (words[1] if len(words) > 1 else ""), (words[0] if words else None)
            if not merged(repo, tip, state, branch, r.get("answers") if isinstance(r.get("answers"), dict) else None):
                add("applied, not merged")
        elif os.path.exists(os.path.join(d, "verified")):
            add("verified, not applied")
        else:
            add("prepared, not verified")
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

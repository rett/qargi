#!/usr/bin/env python3
"""The open local runs of a project, read from the lead's registry ($STATE/local-runs.jsonl). Read-only.
The lead's private records decide a lifecycle row (lib/attempts.py observe_apply): nothing the member can write in RUN does. Only a legacy row is staged from its marker files."""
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
    """A fixed text without the words of a record."""


REGISTRY = "local-runs.jsonl"
UNREAD = "cannot read the open-run registry (unreadable or malformed records)"


def _registry_bytes(path):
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


def _rows(data, strict=True):
    """One line or byte that cannot be read makes the whole registry unreadable."""
    sys.path.insert(0, HERE)
    import attempts as A

    def text(value):
        return isinstance(value, str) and bool(value.strip()) and clean(value) == value

    def row_of(line):
        r = A.decode(line)
        if not isinstance(r, dict) or not text(r.get("run")) or not os.path.isabs(r["run"]):
            raise ValueError()
        if strict and not (text(r.get("base")) and text(r.get("slug")) and text(r.get("ability") or r.get("role"))):
            raise ValueError()
        for key in ("run", "repo", "url", "base", "slug", "ability", "role", "cleaned", "closed"):
            value = r.get(key)
            if value is None:
                continue
            if not isinstance(value, str) or clean(value) != value:
                raise ValueError()
            value.encode("utf-8")  # an escaped lone surrogate
        if not (text(r.get("repo")) or text(r.get("url"))):
            # A row that names no repository passes only when its run is surely gone.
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
        rows = [row_of(line) for line in data.decode("utf-8").splitlines()]
    except (A.Refuse, OSError, ValueError, RecursionError):
        raise OpenRunsError(UNREAD) from None
    # A row replaces only one of the same spelling: links can change.
    return list({r["run"]: r for r in rows}.values()) if strict else rows


def registry_snapshot(state, *, strict=True):
    data = _registry_bytes(os.path.join(state, REGISTRY))
    return [] if data is None else _rows(data, strict)


def registry(state, strict=False):
    return registry_snapshot(state, strict=strict)


class Journal:
    """The lead's ref journal, read once, when first needed."""

    def __init__(self, M, state):
        self.M, self.state, self.recs = M, state, None

    def __iter__(self):
        if self.recs is None:
            self.recs = list(self.M.journal_records(self.state))
        return iter(self.recs)


def merged_check(state):
    sys.path.insert(0, HERE)
    import merged as M
    recs, skips, keys = Journal(M, state), {}, {}

    def merged(repo, tip, state, branch=None, answers=None):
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
    """The indices of the rows whose RUN or TMP holds another registration. Closed rows count."""
    sys.path.insert(0, HERE)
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
    """(run dir, slug, role, base, what)"""
    cls = None
    apply_status = private_tip = private_branch = repo = None


WHAT = {"prepared": "prepared, not verified", "verified": "verified, not applied", "applied": "applied, not merged",
        "held": NESTED_HOLD, "inspection-failed": INSPECTION_FAILED}       # lib/feature.sh parses these words


def per_row(state):
    """observe(row) -> (private apply record, whether the current attempt is verified)."""
    sys.path.insert(0, HERE)
    import attempts as A

    def observe(r):
        store, applied = A.observe_apply(state, r)
        verified = not applied and "lifecycle" in r and A.current_verified(store)
        return applied, verified
    return observe


def stage_of(state, r, held, merged, repo, observe):
    """(a key of WHAT, merged or gone; the private apply record)."""
    sys.path.insert(0, HERE)
    import attempts as A
    d = r["run"]
    try:
        applied, verified = observe(r)
        if held:
            return "held", None
        if applied:
            if applied["status"] != "done" or not merged(repo, applied["tip"], state, answers=r.get("answers")):
                return "applied", applied
            return "merged", applied
        if "lifecycle" in r:
            return ("verified" if verified else "prepared"), None
    except (A.Refuse, OSError, ValueError):
        return "inspection-failed", None
    if not os.path.isdir(d):
        return "gone", None
    if os.path.exists(os.path.join(d, "applied")):
        try:
            with open(os.path.join(d, "applied"), errors="replace") as f:
                words = f.read().split()
        except OSError:
            words = []
        tip, branch = (words[1] if len(words) > 1 else ""), (words[0] if words else None)
        if not merged(repo, tip, state, branch, r.get("answers") if isinstance(r.get("answers"), dict) else None):
            return "applied", None
        return "merged", None
    if os.path.exists(os.path.join(d, "verified")):
        return "verified", None
    return "prepared", None


def open_runs(state, repo, url, records=None, feature=None):
    rp = os.path.realpath(repo) if repo else ""
    records = registry(state) if records is None else list(records)
    held = nested_holds(records)
    merged = merged_check(state)
    observe = per_row(state)
    res = []
    for i, r in enumerate(records):
        if r.get("cleaned") or r.get("closed"):
            continue
        if feature is not None and r.get("base") != "feature/" + feature:
            continue
        local = r.get("repo") and rp and os.path.realpath(r["repo"]) == rp
        same = local or (r.get("url") and url and r["url"] == url)
        if not same:
            continue
        stage, applied = stage_of(state, r, i in held, merged, repo, observe)
        if stage not in WHAT:
            continue
        res.append(_open_run(r, WHAT[stage], applied, rp if local else None))
    return res


def _open_run(r, what, applied, repo):
    base, slug, role = clean(str(r.get("base") or "")), clean(str(r.get("slug") or "")), clean(str(r.get("ability") or r.get("role") or ""))
    run = OpenRun((r["run"], slug, role, base, what))
    run.cls = r.get("class") if r.get("class") in ("write", "read-only") else None
    if applied:
        run.apply_status = applied["status"]
        if run.apply_status in ("built", "done"):
            run.private_tip = applied["tip"]
            run.private_branch = applied["branch"]
            run.repo = repo
    return run


def read_only(d, cls=None):
    return cls == "read-only"


def has_report(d):
    sys.path.insert(0, HERE)
    import reports
    return reports.present(os.path.join(d, "out"))


def closing(run):
    """A command only where the run's evidence supports it."""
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

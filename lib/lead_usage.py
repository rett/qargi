#!/usr/bin/env python3
"""The lead session's context: how much of it is in use, and whether it is safe to compact.

  lead_usage.py usage         [--project P] [--session ID | --transcript FILE] [--json]
  lead_usage.py compact-check [--project P] [--advise] [--json]
  lead_usage.py advice        [--project P] [--feature NAME]        (the one line the stage verbs print)
  lead_usage.py open-runs     [--project P] --feature NAME          (the open runs of feature/NAME, one per line: run, slug, role, state, advice; exit 1 when there are some)

The lead's own context is the cost the owner cares about most, so qargi measures it and says when a compact (the owner's /compact; no
hook can run it) is safe. Where the transcripts are and how to read the context in use from one come from the project's local runtime
(resources.transcripts of lib/providers/NAME.json, lib/provider.py): a directory of JSON-line files named for the session id, and
JSON pointers that pick the last assistant turn and add up its input, cache-read and cache-creation tokens. The window is the answer
lead.context_window, else the one the runtime's definition (resources.transcripts.windows) gives for the model id of that turn, else the
definition's single window, which is only assumed. An assumed window is a guess, so no line shows a percentage of it and none advises a
compact: each prints the tokens in use and says "window unknown; set lead.context_window" (when the tokens exceed the guess it adds that
they do, since the real window is larger). A window a model id gave is taken for an assumed one as soon as the tokens exceed it: the table is
wrong for that id, so it is no more than a guess. --json says which window in window_source: "answer", "model" or "assumed"; while it is assumed
percent is null (the window is the guess, kept for reference) and window_exceeded says whether the tokens are beyond it (only the answer is
never doubted). Nothing is written;
a transcript that cannot be found or read is "unknown" (exit 0).

compact-check exits 0 when a compact is safe and 1 when it is not, naming every reason: a local run prepared and not verified, a run
verified and not applied (or applied and not merged: lib/merged.py, the test local list and local clean use, so a tip rewritten with a recorded rewrite counts by its new commit), a merge waiting in the conflicts directory (a parked worktree, or the .done mark of a resolved one; the .master bookkeeping file of a release finish is not a merge), a whole-suite run in progress
(a live pid file in $STATE/busy, which feature verify and release verify keep), a handoff note (the file `marshal handoff --write` records
in $STATE/handoff/PROJECT.json) older than the last merge of the ref journal, and a release or hotfix branch that is open. Either way it
prints the restart block: what the lead reads again after the compact to resume from stored state. --advise adds the verdict on the
context: "compact advised" from 50% and "compact strongly advised" from 70% (when safe; when not, it says what to clear first); with
an assumed window it gives no verdict, only the tokens and the way to set the window, so it never says to compact.

advice prints one line when the context is at or above the answer lead.compact_advice_pct (default 40; 0 disables; with an assumed window the
guess only decides when to speak): that a compact is safe now, or why not; with an assumed window only the tokens and that the window is unknown. With --feature NAME it prints only when no open run of feature/NAME is left. It never fails.

Environment: QARGI_LEAD (the session id, which names the transcript), QARGI_LEAD_NOW (epoch seconds; tests). Run through lib/lead.sh;
python3 -I, standard library only."""
import argparse, importlib.util, json, os, re, shlex, stat, subprocess, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
SESSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
ADVISED, STRONG = 50, 70          # percent of the window: compact advised, strongly advised
DEFAULT_PCT = 40                  # lead.compact_advice_pct
SCAN_MAX = 64 * 1024 * 1024       # bytes of a transcript read from the end while looking for the last assistant turn
BLOCK = 1024 * 1024
MERGE_VERBS = (":merge", ":sync", ":finish")


class Soft(Exception):
    """Something that makes the usage unknown: said in one line, never an error."""


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def now():
    v = os.environ.get("QARGI_LEAD_NOW")
    try:
        return int(float(v)) if v else int(time.time())
    except ValueError:
        return int(time.time())


def clean(s):
    return re.sub(r"[\x00-\x1f\x7f]", "", s) if isinstance(s, str) else ""


def answers_of(conf, project):
    try:
        with open(os.path.join(conf, "projects", project + ".json")) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def lead_answer(answers, key, default, low):
    """lead.KEY of the answers as an integer of at least low, else the default."""
    v = (answers.get("lead") or {}).get(key) if isinstance(answers.get("lead"), dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= low else default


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


def repo_of(answers):
    r = (answers.get("repo") or {}).get("path") if isinstance(answers.get("repo"), dict) else ""
    return os.path.expanduser(r) if isinstance(r, str) else ""


# ---- the transcript ------------------------------------------------------------------------------------------------

def pointer(rec, ptr):
    """The value at the JSON pointer in rec, or None."""
    node = rec
    for part in ptr.split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return None
    return node


def turn_of(line, rule):
    """(tokens, model) when the line is a turn the rule picks and that used tokens, else None."""
    try:
        rec = json.loads(line)
    except ValueError:
        return None
    if not isinstance(rec, dict):
        return None
    if any(pointer(rec, k) != v for k, v in (rule.get("select") or {}).items()):
        return None
    if any(pointer(rec, k) == v and pointer(rec, k) is not None for k, v in (rule.get("skip") or {}).items()):
        return None
    counts = pointer(rec, rule.get("tokens") or "")
    if not isinstance(counts, dict):
        return None
    total = 0
    for f in rule.get("fields") or ():
        n = counts.get(f)
        if isinstance(n, int) and not isinstance(n, bool) and n > 0:
            total += n
    if total <= 0:
        return None
    model = pointer(rec, rule["model"]) if rule.get("model") else None
    return total, (clean(model)[:80] if isinstance(model, str) else "")


def last_turn(path, rule):
    """(tokens, model) of the last turn the rule picks, reading the file from its end; None when there is none."""
    with open(path, "rb") as f:
        size = f.seek(0, os.SEEK_END)
        pos, tail, scanned = size, b"", 0
        while pos > 0 and scanned < SCAN_MAX:
            step = min(BLOCK, pos)
            pos -= step
            f.seek(pos)
            chunk = f.read(step) + tail
            scanned += step
            lines = chunk.split(b"\n")
            tail = lines[0] if pos > 0 else b""         # the first piece may be the end of a line that starts earlier
            for raw in reversed(lines[1:] if pos > 0 else lines):
                if raw.strip():
                    t = turn_of(raw.decode("utf-8", "replace"), rule)
                    if t:
                        return t
    return None


def checkouts(a, answers):
    """The directories a session of this lead may have been started in: here, the work tree around here, the repository."""
    cwd = os.path.realpath(a.cwd or os.getcwd())
    out = [cwd]
    top = git(cwd, "rev-parse", '--show-toplevel')
    if top and top.strip():
        out.append(os.path.realpath(top.strip()))
    repo = repo_of(answers)
    if repo:
        out.append(os.path.realpath(repo))
    return list(dict.fromkeys(out))


def find_transcript(a, answers, tr_for):
    """-> (path, session id, why not): the transcript to read."""
    if a.transcript:
        p = os.path.abspath(a.transcript)
        return (p, os.path.basename(p).rsplit(".", 1)[0], "") if os.path.isfile(p) else (None, "", "no such file %s" % clean(a.transcript))
    want = a.session or os.environ.get("QARGI_LEAD") or ""
    if a.session and not SESSION_RE.match(a.session):
        raise Soft("%s is not a session id" % clean(a.session))
    seen = []
    for co in checkouts(a, answers):
        tr = tr_for(co)
        d, ext = tr["dir"], tr["ext"]
        seen.append(d)
        if want and SESSION_RE.match(want):
            p = os.path.join(d, want + ext)
            if os.path.isfile(p):
                return p, want, ""
        if want:
            continue                                        # a named session has no other transcript: the newest is another session's
        try:
            files = [os.path.join(d, n) for n in os.listdir(d) if n.endswith(ext) and os.path.isfile(os.path.join(d, n))]
        except OSError:
            continue
        if files:
            p = max(files, key=lambda x: (os.path.getmtime(x), x))
            return p, os.path.basename(p)[:-len(ext)], ""
    if want:
        return None, clean(want), "no transcript of session %s in %s" % (clean(want), clean(seen[0]) if seen else "?")
    return None, "", "no transcript under %s" % (clean(seen[0]) if seen else "?")


def measure(a, conf):
    """-> the usage as a dict; known is False with why when it cannot be read."""
    out = {"known": False, "tokens": None, "window": None, "window_source": "", "window_exceeded": False, "percent": None, "model": "", "session": "", "transcript": "", "bytes": None, "why": ""}
    try:
        project = a.project
        if not project:
            raise Soft("no project, so no runtime to read a transcript with (--project NAME)")
        answers = answers_of(conf, project)
        if not answers:
            raise Soft("no stored answers for project %s" % clean(project))
        P = load("provider")
        try:
            prov = P.provider_of(answers, "local", project)
            tr_for = lambda co: P.transcripts(prov, co, conf=conf)             # noqa: E731
            tr0 = tr_for(os.getcwd())
        except P.ProviderError as e:
            raise Soft(clean(str(e)))
        out["window"] = lead_answer(answers, "context_window", None, 1000)
        out["window_source"] = "answer" if out["window"] else ""
        path, sid, why = find_transcript(a, answers, tr_for)
        out["session"] = sid
        if not path:
            raise Soft(why)
        out["transcript"] = path
        out["bytes"] = os.path.getsize(path)
        t = last_turn(path, tr0["usage"])
        if not t:
            raise Soft("no turn with a token count in the transcript yet")
        out["tokens"], out["model"] = t
        if not out["window"]:
            out["window"], out["window_source"] = P.transcript_window(tr0, out["model"])
        if out["window_source"] == "model" and t[0] > out["window"]:
            out["window_source"] = "assumed"                              # tokens beyond the window a model id gave: the table is wrong for this id, so it is a guess too
        out["window_exceeded"] = out["window_source"] == "assumed" and t[0] > out["window"]
        out["percent"] = None if out["window_source"] == "assumed" else round(t[0] * 100.0 / out["window"], 1)     # a share of a guess is not a fact
        out["known"] = True
    except Soft as e:
        out["why"] = str(e)
    except OSError as e:
        out["why"] = "cannot read the transcript (%s)" % (e.strerror or e.__class__.__name__)
    return out


def human_bytes(n):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return "%d %s" % (n, unit) if unit == "B" else "%.1f %s" % (n, unit)
        n /= 1024.0


def unknown_note(u):
    """What stands for a percentage while the window is only assumed: the window is unknown and the answer that sets it (more when the tokens in
    use are beyond the guess: the real window is larger)."""
    return "window unknown%s; set lead.context_window" % (" (tokens exceed the assumed %s)" % format(u["window"], ",") if u.get("window_exceeded") else "")


def short(n):
    """A token count in a few characters: 950, 180k, 1.2M."""
    if n >= 1000000:
        return ("%.1f" % (n / 1e6)).rstrip("0").rstrip(".") + "M"
    return "%dk" % round(n / 1000.0) if n >= 1000 else str(n)


def show_usage(u):
    if not u["known"]:
        print("context: unknown (%s)" % u["why"])
        if u["transcript"]:
            print("transcript: %s" % clean(u["transcript"]))
        return
    if u["window_source"] == "assumed":
        print("context: %s tokens in use; %s" % (format(u["tokens"], ","), unknown_note(u)))
    else:
        print("context: %s of %s tokens in use (%s%%)" % (format(u["tokens"], ","), format(u["window"], ","), ("%.1f" % u["percent"]).rstrip("0").rstrip(".")))
    print("transcript: %s (%s)" % (clean(u["transcript"]), human_bytes(u["bytes"])))
    if u["model"]:
        print("model: %s" % u["model"])


# ---- is it safe to compact -----------------------------------------------------------------------------------------

class OpenRunsError(Exception):
    """A fixed refusal reason safe to show when enumeration failed."""


def registry_snapshot(state, *, strict=True):
    """Parse and validate one complete snapshot; a missing new registry is empty."""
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
            r = json.loads(line)
            if not isinstance(r, dict) or not text(r.get("run")) or not os.path.isabs(r["run"]):
                raise ValueError()
            # Compact can display runs without all the labels required by the
            # finish TSV, but neither reader can safely skip a damaged line.
            if strict and not (text(r.get("base")) and text(r.get("slug")) and text(r.get("ability") or r.get("role"))):
                raise ValueError()
            for key in ("repo", "url", "ability", "role", "cleaned", "closed"):
                if r.get(key) is not None and (not isinstance(r[key], str) or clean(r[key]) != r[key]):
                    raise ValueError()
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
        if strict:  # Finish uses the same last-record rule as the shell registry.
            return list({os.path.realpath(r["run"]): r for r in rows}.values())
        return rows
    except (OSError, ValueError, RecursionError):
        raise OpenRunsError("cannot read the open-run registry (unreadable or malformed records)") from None


def registry(state, strict=False):
    return registry_snapshot(state, strict=strict)


def merged(repo, tip, state, branch=None, answers=None):
    """True when the run's applied tip is merged: lib/merged.py, the test local list and local clean use too (a tip the lead rewrote counts by its new commit; the tip
    the lead's journal records for BRANCH's review:apply replaces the file's; a bridge branch and a ref the run's answers declare owned settle nothing)."""
    return (sys.modules.get("merged") or load("merged")).merged(repo, tip, state, branch, answers)


INSPECTION_FAILED = "inspection failed"
NESTED_HOLD = "nested run hold"


def nested_holds(records):
    """Indices whose RUN or TMP contains another registration, including an equal path.

    Reserve both spellings before filtering. Closed runs can still have evidence.
    Each ancestor records the sole row below it, or None for multiple rows. This
    counts a run and its own TMP together and never probes paths pairwise.
    """
    roots, owners = {}, {}
    try:
        for i, row in enumerate(records):
            if row.get("cleaned"):
                continue
            roots[i] = set()
            for key in ("run", "tmpdir"):
                if key not in row:
                    continue
                path = row[key]
                if not isinstance(path, str) or not os.path.isabs(path) or clean(path) != path:
                    raise ValueError()
                resolved = os.path.realpath(path, strict=getattr(os.path, "ALLOW_MISSING", False))
                roots[i].update((os.path.normpath(path), resolved))
            for path in roots[i]:
                while True:
                    if owners.setdefault(path, i) != i:
                        owners[path] = None
                    parent = os.path.dirname(path)
                    if parent == path:
                        break
                    path = parent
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


def live(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def busy(state, project):
    """The whole-suite runs in progress: pid files $STATE/busy/PROJECT.KIND.NAME.pid whose process is alive."""
    d, out = os.path.join(state, "busy"), []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for n in names:
        if not (n.startswith(project + ".") and n.endswith(".pid")):
            continue
        try:
            pid = int(open(os.path.join(d, n)).read().split()[0])
        except (OSError, ValueError, IndexError):
            continue
        if pid > 0 and live(pid):
            out.append((n[len(project) + 1:-4], pid))
    return out


MERGE_KINDS = ("feature", "detached", "release", "hotfix")   # the KIND of an entry PROJECT-KIND-... that lib/gitflow.sh merge_step parks (feature.sh and release.sh build the keys)


def mine(name, project):
    """True when the entry NAME of the conflicts directory is a merge of PROJECT: PROJECT-KIND-... with a KIND that qargi parks. The prefix PROJECT- alone would also take the
    merges of a project whose name continues after a hyphen (app-web for app)."""
    return name.startswith(project + "-") and name[len(project) + 1:].split("-", 1)[0] in MERGE_KINDS


def conflicts(state, project):
    """The merges of the project that wait: a parked worktree (a directory under STATE/conflicts, PROJECT-KIND-NAME: see mine) or the mark of one that was resolved and is not applied
    yet (PROJECT-KEY.done). The other files there are bookkeeping, not a merge: the .master file of a release finish (the master merge commit its second merge takes, kept
    beside the worktree when that merge conflicts, and left by a finish that stopped after it), so it is not listed; nor is anything outside this directory, such as the
    records of finish-intent/."""
    d = os.path.join(state, "conflicts")
    try:
        return sorted(n for n in os.listdir(d) if mine(n, project) and (n.endswith(".done") or os.path.isdir(os.path.join(d, n))))
    except OSError:
        return []


def last_merge(state, project):
    """The epoch of the last merge the ref journal records for the project (0 when none)."""
    best = 0
    try:
        with open(os.path.join(state, "ref-journal.jsonl"), errors="replace") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get("project") == project and isinstance(r.get("epoch"), int) and str(r.get("verb", "")).endswith(MERGE_VERBS):
                    best = max(best, r["epoch"])
    except OSError:
        pass
    return best


def handoff_of(state, project):
    try:
        with open(os.path.join(state, "handoff", project + ".json")) as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get("epoch"), int) else None
    except (OSError, ValueError):
        return None


def stamp(t):
    return time.strftime("%Y-%m-%d %H:%M:%SZ", time.gmtime(t))


def release_branches(repo, answers):
    pats = ["release/{version}", "hotfix/{version}"]
    try:
        M = load("methodology")
        b = M.load(answers.get("methodology") or "gitflow")[2]["branches"]
        pats = [b.get("release", pats[0]), b.get("hotfix", pats[1])]
    except (Exception, SystemExit):                   # noqa: BLE001  (a missing methodology is not a reason to fail the check)
        pass
    refs = []
    for p in pats:
        if "{version}" in p:
            refs += (git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/" + p.split("{version}")[0] + "*") or "").split()
    return sorted(set(refs))


def features_of(repo):
    return sorted(b[len("feature/"):] for b in (git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/feature/*") or "").split())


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


def check(a, conf, state):
    """-> {safe, reasons, restart: [lines], open_runs, features}"""
    project = a.project
    answers = answers_of(conf, project)
    repo = repo_of(answers)
    url = (answers.get("repo") or {}).get("url") if isinstance(answers.get("repo"), dict) else ""
    reasons, registry_error = [], False
    try:
        runs = open_runs(state, repo, url)
    except OpenRunsError as e:
        reasons.append(str(e))
        registry_error = True
        runs = []
    for run in runs:
        d, slug, role, base, what = run
        if what == INSPECTION_FAILED:
            reasons.append("local run inspection failed for %s (%s %s on %s). %s" % (d, role, slug, base, closing(run).capitalize()))
        elif what == NESTED_HOLD:
            reasons.append("%s for %s (%s %s on %s): %s" % (what, d, role, slug, base, closing(run)))
        elif run.cls not in ("write", "read-only"):
            reasons.append("a local run has an unknown class: %s; the lead's registry has no valid class" % d)
        elif read_only(d, run.cls):
            reasons.append("a read-only local run is open: %s (%s %s on %s, %s); read its report, then close it: %s" % (d, role, slug, base, what, closing(run)))
        elif what == "prepared, not verified":
            reasons.append("a local run is prepared and not verified: %s (%s %s on %s); verify it (qargi local verify %s) or discard it" % (d, role, slug, base, d))
        elif what == "verified, not applied":
            reasons.append("a local run is verified and not applied: %s (%s %s on %s); apply it (qargi review apply %s BRANCH) and merge it, or close it if you applied it by hand (qargi local close %s --applied-by-am), or clean it" % (d, role, slug, base, d, d))
        else:
            reasons.append("a local run is applied and not merged: %s (%s %s on %s); %s" % (d, role, slug, base, closing(run)))
    for n in conflicts(state, project):
        reasons.append("a merge waits to be resolved or applied (%s under the conflicts directory): resolve it and run the same command with --resolved, or abandon it" % clean(n))
    for what, pid in busy(state, project):
        reasons.append("the whole suite is running (%s, pid %d): wait for it" % (clean(what), pid))
    h, lm = handoff_of(state, project), last_merge(state, project)
    if h and lm > h["epoch"]:
        reasons.append("the handoff note (written %s) is older than the last merge (%s): write it again (qargi marshal handoff --write FILE)" % (stamp(h["epoch"]), stamp(lm)))
    rel = release_branches(repo, answers)
    if rel:
        reasons.append("a release is in progress (%s): finish it first (qargi release finish)" % ", ".join(clean(r) for r in rel))
    feats = features_of(repo)
    restart = ["After the compact, resume from stored state, not from memory:"]
    if h and h.get("file"):
        restart.append("  1. read the handoff note: %s (written %s)" % (clean(str(h["file"])), stamp(h["epoch"])))
    else:
        restart.append("  1. no handoff note is recorded: write one first (qargi marshal handoff%s --write FILE)" % (" " + feats[0] if len(feats) == 1 else ""))
    restart.append("  2. qargi marshal status --all --brief   (who leads what; your lease)")
    for f in feats:
        restart.append("  3. qargi feature status %s" % f)
    if not feats:
        restart.append("  3. no feature branch is open")
    if runs:
        restart.append("  4. open runs (qargi local list): " + "; ".join("%s %s [%s]" % (r[2], r[1], r[4]) for r in runs))
    elif registry_error:
        restart.append("  4. open runs: unknown")
    else:
        restart.append("  4. open runs: none")
    return {"safe": not reasons, "reasons": reasons, "restart": restart, "open_runs": [{"run": r[0], "slug": r[1], "role": r[2], "base": r[3], "state": r[4]} for r in runs], "features": feats}


def verdict(u, safe, pct_advised=ADVISED, pct_strong=STRONG):
    """The advice on the context (a string), from the usage and whether a compact is safe. An assumed window gives no advice: it is a guess."""
    if not u["known"]:
        return "context unknown (%s): no advice on compacting" % u["why"]
    if u["window_source"] == "assumed":
        return "no advice on compacting: %s tokens in use, %s" % (short(u["tokens"]), unknown_note(u))
    p = u["percent"]
    if p >= pct_strong:
        word = "compact strongly advised"
    elif p >= pct_advised:
        word = "compact advised"
    else:
        return "no compact needed (%s%%, %s tokens of the context)" % ("%.0f" % p, short(u["tokens"]))
    return "%s (%s%%, %s tokens of the context)%s" % (word, "%.0f" % p, short(u["tokens"]), "" if safe else ", but not safe yet: clear the reasons above first")


def cmd_usage(a, conf, state):
    u = measure(a, conf)
    if a.json:
        print(json.dumps(u, indent=1))
    else:
        show_usage(u)
    return 0


def cmd_check(a, conf, state):
    if not a.project:
        print("qargi: which project? Give --project NAME or run this inside its repository", file=sys.stderr)
        return 2
    if not answers_of(conf, a.project):
        print("qargi: no stored answers for project %s" % clean(a.project), file=sys.stderr)
        return 2
    c = check(a, conf, state)
    u = measure(a, conf) if a.advise else None
    if a.json:
        o = dict(c)
        if u:
            o["usage"], o["advice"] = u, verdict(u, c["safe"])
        print(json.dumps(o, indent=1))
        return 0 if c["safe"] else 1
    print("compact is safe now" if c["safe"] else "do not compact now:")
    for r in c["reasons"]:
        print("  - " + r)
    if u:
        show_usage(u)
        print(verdict(u, c["safe"]))
    print()
    print("\n".join(c["restart"]))
    return 0 if c["safe"] else 1


def cmd_open_runs(a, conf, state):
    """The open runs of feature/NAME, which finishing the feature refuses on: "RUN<TAB>SLUG<TAB>ROLE<TAB>STATE<TAB>ADVICE" each; exit 1 when there are some."""
    try:
        if not a.project or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", a.project):
            raise OpenRunsError("open-run project identity is unknown")
        answers = answers_of(conf, a.project)
        identity = answers.get("repo")
        if answers.get("project") != a.project or not isinstance(identity, dict):
            raise OpenRunsError("open-run project answers are missing or malformed")
        for key in ("path", "url"):
            value = identity.get(key)
            if value is not None and (not isinstance(value, str) or clean(value) != value):
                raise OpenRunsError("open-run project repository identity is malformed")
        repo, url = repo_of(answers), identity.get("url") or ""
        if not (repo.strip() or url.strip()):
            raise OpenRunsError("open-run project repository identity is unknown")
        records = registry(state, strict=True)
        found = open_runs(state, repo, url, records=records, feature=a.feature)
    except OpenRunsError as e:
        print("qargi: " + str(e), file=sys.stderr)
        return 2
    for run in found:
        d, slug, role, base, what = run
        print("%s\t%s\t%s\t%s\t%s" % (d, slug, role, what, closing(run)))
    return 1 if found else 0


def cmd_advice(a, conf, state):
    """The one line of a stage verb. Never fails, prints nothing when there is nothing to say."""
    try:
        answers = answers_of(conf, a.project or "")
        pct = lead_answer(answers, "compact_advice_pct", DEFAULT_PCT, 0)
        if not answers or pct == 0:
            return 0
        if a.feature:
            repo = repo_of(answers)
            url = (answers.get("repo") or {}).get("url") if isinstance(answers.get("repo"), dict) else ""
            if open_runs(state, repo, url, feature=a.feature):
                return 0
        ns = argparse.Namespace(project=a.project, session=None, transcript=None, cwd=a.cwd, json=False, advise=False)
        u = measure(ns, conf)
        if not u["known"]:
            return 0
        share = u["percent"] if u["percent"] is not None else u["tokens"] * 100.0 / u["window"]     # the rounded percent on a known window; an assumed one only decides when to speak, by the raw ratio
        if share < pct:
            return 0
        if u["window_source"] == "assumed":
            print("lead: %s tokens of context, %s" % (short(u["tokens"]), unknown_note(u)))     # no percentage, no word of compacting
            return 0
        c = check(ns, conf, state)
        p = "%.0f%%, %s tokens of context" % (u["percent"], short(u["tokens"]))
        if c["safe"]:
            print("lead: %s; compact is safe now: compact the session" % p)
        else:
            print("lead: %s; compact is not safe yet: %s (qargi lead compact-check)" % (p, c["reasons"][0].split(":")[0]))
    except Exception:                                # noqa: BLE001  (an advice line never blocks a verb)
        pass
    return 0


def main(argv):
    # flags are single-quoted: tests/test_help.py treats a double-quoted option string as a user-facing option that commands.py must
    # describe; --state, --conf, --cwd and --feature are only passed by lib/lead.sh and the stage verbs
    p = argparse.ArgumentParser(prog="lead_usage.py", allow_abbrev=False)
    p.add_argument("verb", choices=["usage", "compact-check", "advice", "open-runs"])
    p.add_argument('--state', required=True)
    p.add_argument('--conf', required=True)
    p.add_argument('--project', default="")
    p.add_argument('--cwd', default="")
    p.add_argument('--feature', default="")
    p.add_argument("--session")
    p.add_argument("--transcript")
    p.add_argument("--json", action="store_true")
    p.add_argument("--advise", action="store_true")
    a = p.parse_args(argv)
    try:
        return {"usage": cmd_usage, "compact-check": cmd_check, "advice": cmd_advice, "open-runs": cmd_open_runs}[a.verb](a, a.conf, a.state)
    except Soft as e:
        if a.verb == "open-runs":
            print("qargi: open-run enumeration failed", file=sys.stderr)
            return 2
        print("context: unknown (%s)" % e)
        return 0 if a.verb != "compact-check" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

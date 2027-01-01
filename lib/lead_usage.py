#!/usr/bin/env python3
"""The lead session's context: how much of it is in use, and whether it is safe to compact. Read only; python3 -I.

lead_usage.py usage         [--project P] [--session ID | --transcript FILE] [--json]     an unreadable transcript is "unknown", exit 0
lead_usage.py compact-check [--project P] [--advise] [--json]                             exit 0 when safe, 1 when not
lead_usage.py advice        [--project P] [--feature NAME]                                one line or nothing; never fails
lead_usage.py open-runs     [--project P] --feature NAME                                  exit 1 when there are some
An assumed window is a guess: no line shows a percentage of it and none advises a compact."""
import argparse, importlib.util, json, os, re, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
SESSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
ADVISED, STRONG = 50, 70
DEFAULT_PCT = 40
SCAN_MAX = 64 * 1024 * 1024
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


RS = sys.modules.get("run_state") or load("run_state")
clean, git = RS.clean, RS.git


def now():
    v = os.environ.get("QARGI_LEAD_NOW")
    try:
        return int(float(v)) if v else int(time.time())
    except ValueError:
        return int(time.time())


def answers_of(conf, project):
    try:
        with open(os.path.join(conf, "projects", project + ".json")) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def lead_answer(answers, key, default, low):
    v = (answers.get("lead") or {}).get(key) if isinstance(answers.get("lead"), dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= low else default


def repo_of(answers):
    r = (answers.get("repo") or {}).get("path") if isinstance(answers.get("repo"), dict) else ""
    return os.path.expanduser(r) if isinstance(r, str) else ""


def pointer(rec, ptr):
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
    try:
        rec = json.loads(line)
    except (ValueError, RecursionError):                 # not JSON, or nested deeper than the parser goes: not a turn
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
            tr_for = lambda co: P.transcripts(prov, co, conf=conf)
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
            out["window_source"] = "assumed"                              # tokens beyond the window a model id gave: the table is wrong for this id
        out["window_exceeded"] = out["window_source"] == "assumed" and t[0] > out["window"]
        out["percent"] = None if out["window_source"] == "assumed" else round(t[0] * 100.0 / out["window"], 1)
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
    return "window unknown%s; set lead.context_window" % (" (tokens exceed the assumed %s)" % format(u["window"], ",") if u.get("window_exceeded") else "")


def short(n):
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


def live(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def busy(state, project):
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


MERGE_KINDS = ("feature", "detached", "release", "hotfix")   # the KINDs that lib/gitflow.sh merge_step parks


def mine(name, project):
    """Is NAME a merge of PROJECT? The prefix PROJECT- alone would also take those of app-web for app."""
    return name.startswith(project + "-") and name[len(project) + 1:].split("-", 1)[0] in MERGE_KINDS


def conflicts(state, project):
    """The merges that wait: a parked worktree or the .done mark of a resolved one. The other files there (.master of a release finish) are no merge."""
    d = os.path.join(state, "conflicts")
    try:
        return sorted(n for n in os.listdir(d) if mine(n, project) and (n.endswith(".done") or os.path.isdir(os.path.join(d, n))))
    except OSError:
        return []


def last_merge(state, project):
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
    except (Exception, SystemExit):                   # a missing methodology is no reason to fail the check
        pass
    refs = []
    for p in pats:
        if "{version}" in p:
            refs += (git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/" + p.split("{version}")[0] + "*") or "").split()
    return sorted(set(refs))


def features_of(repo):
    return sorted(b[len("feature/"):] for b in (git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/feature/*") or "").split())


def check(a, conf, state):
    project = a.project
    answers = answers_of(conf, project)
    repo = repo_of(answers)
    url = (answers.get("repo") or {}).get("url") if isinstance(answers.get("repo"), dict) else ""
    reasons, registry_error = [], False
    try:
        runs = RS.open_runs(state, repo, url)
    except RS.OpenRunsError as e:
        reasons.append(str(e))
        registry_error = True
        runs = []
    for run in runs:
        d, slug, role, base, what = run
        if what == RS.INSPECTION_FAILED:
            reasons.append("local run inspection failed for %s (%s %s on %s). %s" % (d, role, slug, base, RS.closing(run).capitalize()))
        elif what == RS.NESTED_HOLD:
            reasons.append("%s for %s (%s %s on %s): %s" % (what, d, role, slug, base, RS.closing(run)))
        elif run.cls not in ("write", "read-only"):
            reasons.append("a local run has an unknown class: %s; the lead's registry has no valid class" % d)
        elif RS.read_only(d, run.cls):
            reasons.append("a read-only local run is open: %s (%s %s on %s, %s); read its report, then close it: %s" % (d, role, slug, base, what, RS.closing(run)))
        elif what == "prepared, not verified":
            reasons.append("a local run is prepared and not verified: %s (%s %s on %s); verify it (qargi local verify %s) or discard it" % (d, role, slug, base, d))
        elif what == "verified, not applied":
            reasons.append("a local run is verified and not applied: %s (%s %s on %s); apply it (qargi review apply %s BRANCH) and merge it, or close it if you applied it by hand (qargi local close %s --applied-by-am), or clean it" % (d, role, slug, base, d, d))
        else:
            reasons.append("a local run is applied and not merged: %s (%s %s on %s); %s" % (d, role, slug, base, RS.closing(run)))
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
    restart.append("  2. qargi marshal status --all --brief   (who leads what; your lease); the owner's rules come with the start text (no start hook: qargi role card lead)")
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
    """Prints "RUN<TAB>SLUG<TAB>ROLE<TAB>STATE<TAB>ADVICE" each; exit 1 when there are some."""
    try:
        if not a.project or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", a.project):
            raise RS.OpenRunsError("open-run project identity is unknown")
        answers = answers_of(conf, a.project)
        identity = answers.get("repo")
        if answers.get("project") != a.project or not isinstance(identity, dict):
            raise RS.OpenRunsError("open-run project answers are missing or malformed")
        for key in ("path", "url"):
            value = identity.get(key)
            if value is not None and (not isinstance(value, str) or clean(value) != value):
                raise RS.OpenRunsError("open-run project repository identity is malformed")
        repo, url = repo_of(answers), identity.get("url") or ""
        if not (repo.strip() or url.strip()):
            raise RS.OpenRunsError("open-run project repository identity is unknown")
        records = RS.registry(state, strict=True)
        found = RS.open_runs(state, repo, url, records=records, feature=a.feature)
    except RS.OpenRunsError as e:
        print("qargi: " + str(e), file=sys.stderr)
        return 2
    for run in found:
        d, slug, role, base, what = run
        print("%s\t%s\t%s\t%s\t%s" % (d, slug, role, what, RS.closing(run)))
    return 1 if found else 0


def cmd_advice(a, conf, state):
    try:
        answers = answers_of(conf, a.project or "")
        pct = lead_answer(answers, "compact_advice_pct", DEFAULT_PCT, 0)
        if not answers or pct == 0:
            return 0
        if a.feature:
            repo = repo_of(answers)
            url = (answers.get("repo") or {}).get("url") if isinstance(answers.get("repo"), dict) else ""
            if RS.open_runs(state, repo, url, feature=a.feature):
                return 0
        ns = argparse.Namespace(project=a.project, session=None, transcript=None, cwd=a.cwd, json=False, advise=False)
        u = measure(ns, conf)
        if not u["known"]:
            return 0
        share = u["percent"] if u["percent"] is not None else u["tokens"] * 100.0 / u["window"]
        if share < pct:
            return 0
        if u["window_source"] == "assumed":
            print("lead: %s tokens of context, %s" % (short(u["tokens"]), unknown_note(u)))
            return 0
        c = check(ns, conf, state)
        p = "%.0f%%, %s tokens of context" % (u["percent"], short(u["tokens"]))
        if c["safe"]:
            print("lead: %s; compact is safe now: compact the session" % p)
        else:
            print("lead: %s; compact is not safe yet: %s (qargi lead compact-check)" % (p, c["reasons"][0].split(":")[0]))
    except Exception:                                # an advice line never blocks a verb
        pass
    return 0


def main(argv):
    # single-quoted flags: tests/test_help.py takes a double-quoted option string for a user-facing option that commands.py must describe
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

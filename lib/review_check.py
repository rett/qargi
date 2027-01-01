#!/usr/bin/env python3
"""review_check.py OUT [--allow-empty] [--lead]: the structure of a member's returned patches or report. It is no review of what the patches do.
Exit 1 on any FAIL, or on a report whose verdict is revise without --lead; 2 on a usage error. OUT is RUN/out (RUN is accepted).
The hard limits: SCOPE and DONE are those of RUN/task.md, never the member's own; a red check of the member's, a missing or skipped secret scan and an uncommitted change
to a tracked file are failures; no judge overrides them. Only a BLOCKED manifest may report a red check.
What a member claims is checked again: a prepared run's series is applied in a throw-away clone and scanned here (rescan_problems)."""
import hashlib, json, os, re, stat, sys
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import reports
from reports import registry_line
from scope_match import in_scope
from email.utils import parsedate_to_datetime

args = [a for a in sys.argv[1:] if not a.startswith("--")]
unknown = [a for a in sys.argv[1:] if a.startswith("--") and a not in ("--allow-empty", "--lead")]
if unknown or len(args) > 1:
    print("qargi: %s\nusage: review_check.py OUT [--allow-empty] [--lead]" % ("unknown option " + unknown[0] if unknown else "one OUT directory, not %d" % len(args)), file=sys.stderr)
    sys.exit(2)
allow_empty = "--allow-empty" in sys.argv   # a team member may return no commits (blocked, or nothing to change)
lead_reads = "--lead" in sys.argv   # without it a `verdict: revise` is exit 1, so that a script never takes a request for changes as a pass
run = args[0] if args else "."
fails, warns, notes = [], [], []
F = lambda m: fails.append("FAIL " + m)
W = lambda m: warns.append("WARN " + m)
N = lambda m: notes.append("NOTE " + m)
def task_done(out):
    """(command, None), (None, cause) or (None, None) without a task block. Only the line that ends the block is the lead's DONE; the guard keeps a member from writing the block."""
    path = os.path.join(os.path.dirname(os.path.abspath(out)), "task.md")
    try:
        lines = open(path, errors="replace").read().rstrip("\n").split("\n")
    except FileNotFoundError:
        return None, None
    except OSError as e:
        return None, "the task block %s cannot be read (%s), so the DONE the lead set cannot be compared" % (path, e.__class__.__name__)
    if lines[-1].startswith("DONE: "):
        return lines[-1][len("DONE: "):], None
    return None, ("the task block %s does not end with its `DONE: ` line: an older or hand-written layout, whose DONE this check does not read; "
                  "re-prepare the run (qargi local prepare --task-file FILE --done CMD)" % path)

def write_facts(text, verdict_line, rman):
    """Only for the lead's `qargi review check` (QARGI_REVIEW_FACTS names the file), never in a member's check. A failure to write them is no failure of the check."""
    dest = os.environ.get("QARGI_REVIEW_FACTS")
    if not dest or os.environ.get("QARGI_MEMBER_RUN"):
        return
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import marshal_refs
    if marshal_refs.in_member_run():                  # a member of the lead's own session has no QARGI_MEMBER_RUN: its directory is in a run
        return
    try:
        digest = hashlib.sha256(text.encode()).hexdigest()
        with open(dest, "w") as f:
            json.dump({"verdict": verdict_line.split(": ", 1)[1], "report_sha256": digest, "tests_run": rman.get("tests_run") if isinstance(rman, dict) else None}, f)
    except (OSError, ValueError, TypeError, IndexError):
        pass

def done_problem(man, out):
    """None, or ("FAIL"|"WARN", text). A block whose DONE cannot be read fails."""
    want, cause = task_done(out)
    if cause:
        return ("FAIL", cause)
    if want is None:
        return None
    d = man.get("done") if isinstance(man, dict) else None
    got = d.get("command") if isinstance(d, dict) else None
    short = lambda t: t if len(t) <= 80 else t[:77] + "..."
    if not isinstance(got, str) or not got.strip():
        return None if claims_done(man) else ("WARN", "manifest has no done.command; the DONE of the task block is `%s`" % short(want))   # DONE: proof_problems
    if got.strip() != want.strip():
        return ("FAIL", "the manifest's done.command (`%s`) is not the DONE of the task block (`%s`): run the check the lead set, verbatim, and quote it" % (short(got.strip()), short(want.strip())))
    return None

def claims_done(man):
    return isinstance(man, dict) and str(man.get("status", "")).strip().upper() == "DONE"

def proof_problems(man, out):
    """A manifest that says DONE without the proof contract/write.md asks for. Not asked of a report-only run, nor of a prepared run without a task block, whose lead recorded no DONE."""
    if not claims_done(man):
        return []
    if task_done(out) == (None, None) and os.path.lexists(os.path.join(os.path.dirname(os.path.abspath(out)), "refs.before")):
        return []
    d = man.get("done")
    if d is not None and not isinstance(d, dict):
        return []
    d = d or {}
    missing = [] if isinstance(d.get("command"), str) and d["command"].strip() else ["done.command"]
    missing += ["done.exit_code"] if d.get("exit_code") is None else []
    if not missing:
        return []
    return ["the manifest reports status DONE with no %s: a DONE without its proof is no finished task; run the DONE of the task block, verbatim, and report the command "
            "and its exit status 0 in done, or report BLOCKED instead of DONE" % " and no ".join(missing)]

def clean_text(t):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(t))[:80]

GATE_RESULTS = ("pass", "not run")   # contract/write.md: gates[] {result pass|fail|not run}; only these two claim no failure
SECRET_SCAN_NAME = re.compile(r"(?:qargi )?(?:secret scan(?:ner)?|gitleaks)(?: .*)?")
SECRET_SCAN_PASS = "secret-scan pass "   # as lib/secret_scan.py starts it

def secret_scan_gate(g):
    """A check whose name only holds the words (`tests/test_secret_scan.py`) is not one."""
    name = g.get("name") if isinstance(g, dict) else None
    return isinstance(name, str) and bool(SECRET_SCAN_NAME.fullmatch(re.sub(r"[-_\s]+", " ", name.strip().lower())))

def class_of_run(out):
    """None when no class is recorded. The lead's class comes before the run's mirror, which a member can change."""
    cls = registry_line(out).get("class")
    if cls in ("read-only", "write"):
        return cls
    run_dir = os.path.dirname(os.path.abspath(out))
    def word(name):
        try:
            return reports.read(os.path.join(run_dir, name), 200).decode().strip()
        except (OSError, ValueError):
            return ""
    if word("class") == "read-only" or word("ability") == "review":
        return "read-only"
    return "write" if word("class") == "write" else None

def check_scan(out, selected, man):
    """A started member gets the structural part only: its sandbox masks the lead's record. Only the mark decides this, never the state of the record."""
    import report_scan
    from attempts import Refuse
    if member:
        N("binding to the lead's record: not checked (a member's structural check reads the report and RUN/dispatch.json; the lead's check compares them with its private record)")
    try:
        report_scan.check(out, registry_line(out), selected, man, member=bool(member))
    except (Refuse, OSError, ValueError, KeyError, TypeError) as e:
        F("report secret scan: %s" % clean_text(e))


def missing_scan_problems(man):
    """Only write products reach this check. red_problems judges the result of a gate that is present."""
    if not isinstance(man, dict) or str(man.get("status", "")).strip().upper() == "BLOCKED":
        return []
    gates = man.get("gates")
    if isinstance(gates, list) and any(secret_scan_gate(g) for g in gates):
        return []
    st = man.get("status")
    st = clean_text(st) if isinstance(st, str) and st.strip() else "(none)"
    return ["the manifest of a write run reports status %s with no secret-scan gate in gates[]: a missing secret scan is a failed check; run `qargi secret-scan "
            "--project PROJECT --range BASE_SHA..HEAD` and report its verdict line as the gate secret-scan, or report BLOCKED instead of DONE" % st]

def task_field(out, key):
    try:
        text = open(os.path.join(os.path.dirname(os.path.abspath(out)), "task.md"), errors="replace").read()
    except OSError:
        return None
    m = re.search(r"(?m)^%s:[ \t]*(\S+)[ \t]*$" % re.escape(key), text)
    return m.group(1) if m else None

def run_base(out, reg, man):
    """BASE_SHA of the task block, else what RUN/refs.before records for the base branch; None when none is known."""
    sha = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
    b = task_field(out, "BASE_SHA")
    if b:
        return b if sha.fullmatch(b) else None
    names = [x for x in (reg.get("base"), (man.get("base") or {}).get("branch") if isinstance(man.get("base"), dict) else None) if isinstance(x, str) and x]
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(out)), "refs.before"), errors="replace") as f:
            words = [line.split() for line in f]
        refs = {w[2]: w[1] for w in words if len(w) == 3 and w[0] == "remote"}
        refs.update({w[1]: w[2] for w in words if len(w) == 3 and w[0] == "local"})
    except OSError:
        return None
    for name in names:
        if sha.fullmatch(refs.get("refs/heads/" + name, "")):
            return refs["refs/heads/" + name]
    return None

def project_repo(project):
    """[repo.path] of the project's answers, or []: a run of a URL is applied to its project's repository."""
    if not project or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]*", project):
        return []
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import paths
    try:
        with open(os.path.join(paths.conf(), "projects", project + ".json"), encoding="utf-8") as f:
            rp = (json.load(f).get("repo") or {}).get("path")
    except (OSError, ValueError, AttributeError):
        return []
    return [rp] if isinstance(rp, str) and rp else []

def url_project(url):
    """As review apply compares two URLs: without a trailing / and .git."""
    if not isinstance(url, str) or not url:
        return None
    same = lambda u: re.sub(r"/$", "", re.sub(r"\.git$", "", u.rstrip("/")))
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import paths
    d = os.path.join(paths.conf(), "projects")
    found = []
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return None
    for n in names:
        try:
            with open(os.path.join(d, n), encoding="utf-8") as f:
                u = (json.load(f).get("repo") or {}).get("url")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(u, str) and u and same(u) == same(url):
            found.append(n[:-len(".json")])
    return found[0] if len(found) == 1 else None

def rescan_problems(out, patches, man):
    """The member's secret-scan gate is a claim, so the series is applied as review apply applies it (same order, git am --3way --keep-cr, hooks off) and its commits are scanned.
A scan that cannot be run fails the check. The commits made here are new ones, so only key entries of the allowlist can allow a finding."""
    if not patches or not isinstance(man, dict) or str(man.get("status", "")).strip().upper() == "BLOCKED":
        return []
    pre = "the secret scan this check runs on the returned series "
    rd = os.path.dirname(os.path.abspath(out))
    if not os.path.lexists(os.path.join(rd, "refs.before")):
        # review apply refuses such a directory (it needs RUN/refs.before), so nothing of it is applied
        N("%s is not beside a run qargi local prepare made (no RUN/refs.before), so this check runs no secret scan of its series; review apply takes in "
          "only a prepared run, and its check scans the series" % out)
        return []
    reg = registry_line(out)
    base = run_base(out, reg, man)
    if not base:
        return [pre + "cannot run: the run gives no base commit to apply the patches on (no BASE_SHA in its task block, RUN/task.md, and no entry of its "
                "base branch in RUN/refs.before), and a scan that cannot run is a failed check"]
    project = task_field(out, "PROJECT") or (reg.get("project") if isinstance(reg.get("project"), str) and reg.get("project") else None) \
        or url_project(reg.get("url"))
    cands = ([reg["repo"]] if isinstance(reg.get("repo"), str) and reg.get("repo") else []) + project_repo(project) + [os.path.join(rd, "bare.git")]
    try:
        with open(os.path.join(rd, "repo.path"), errors="replace") as f:
            cands.append(f.readline().strip())
    except OSError:
        pass
    repo = None
    for c in cands:
        c = os.path.expanduser(c) if c else c
        if c and os.path.isdir(c):
            r, why = git(["-C", c, "cat-file", "-e", base + "^{commit}"])
            if not why and r.returncode == 0:
                repo = c
                break
    if not repo:
        return [pre + "cannot run: no repository of the run (the registry's, its project's, RUN/bare.git, RUN/repo.path) holds its base commit %s, and a scan that "
                "cannot run is a failed check" % base[:12]]
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import secret_scan, tempfile
    project = project or secret_scan.project_of(repo)
    t = os.path.join(tempfile.mkdtemp(dir=git_dir()), "t")
    r, why = git("clone -q --shared --no-checkout --".split() + [repo, t])
    if not why and r.returncode == 0:
        r, why = git(["-C", t] + "-c advice.detachedHead=false checkout -q --detach".split() + [base])
    if why or r.returncode:
        return [pre + "cannot run: %s" % (why or git_error(r, "a temporary checkout of %s" % base[:12]))]
    am = ("-c core.hooksPath=/dev/null -c commit.gpgsign=false -c user.name=qargi-review-check -c user.email=review-check@localhost "
          "am -q --3way --keep-cr --patch-format=mbox").split()
    for p in patches:
        r, why = git(["-C", t] + am + [os.path.abspath(p)])
        if why or r.returncode:
            return [pre + "cannot run: %s does not apply on %s (%s)" % (os.path.basename(p), base[:12], why or git_error(r, "git am"))]
    res = secret_scan.scan(t, range=base + "..HEAD", project=project if project and secret_scan.PROJECT_RE.match(project) else None)
    if res.ok:
        print("secret scan of the returned series (project %s): %s" % (project or "none: an empty allowlist", res.line()))
        return []
    way = "take the secret out of the series" if res.findings else "make the scan run"
    return [pre + "did not pass (project %s): %s; the gate in the manifest is a claim, and this scan decides: %s, or report "
            "BLOCKED" % (project or "none: an empty allowlist", res.line(), way)]

def exactly_zero(code):
    """The number 0 or the string "0": 0.5, 0.0, false, "00" only read as 0 after a conversion."""
    return (type(code) is int and code == 0) or (type(code) is str and code == "0")

def red_problems(man):
    """A malformed value proves no green check: every gate must be exactly `pass` or `not run` with exit code 0 when given, a secret-scan gate a pass of `qargi secret-scan`.
BLOCKED is exempt. What is absent is asked for by proof_problems and missing_scan_problems."""
    if not isinstance(man, dict) or str(man.get("status", "")).strip().upper() == "BLOCKED":
        return []
    reasons = []
    status = man.get("status")
    st = clean_text(status) if isinstance(status, str) and status.strip() else "(none)"
    d = man.get("done")
    if d is not None and not isinstance(d, dict):
        reasons.append("the manifest reports status %s, but its done is %s, not an object: a malformed DONE proves no green check; report BLOCKED instead of DONE"
                       % (st, clean_text(json.dumps(d))))
    code = d.get("exit_code") if isinstance(d, dict) else None
    if code is not None and not exactly_zero(code):
        reasons.append("the manifest reports status %s, but its done.exit_code is %s (not 0): a member's own red DONE stops the take-in; report BLOCKED instead of DONE"
                       % (st, clean_text(json.dumps(code))))
    gates = man.get("gates")
    if gates is not None and not isinstance(gates, list):
        reasons.append("the manifest reports status %s, but its gates is %s, not a list: a malformed gate list proves no green check; report BLOCKED instead of DONE"
                       % (st, clean_text(json.dumps(gates))))
    for i, g in enumerate(gates if isinstance(gates, list) else []):
        if not isinstance(g, dict):
            reasons.append("the gate %d is %s, not an object: a malformed gate proves no green check; report BLOCKED instead of DONE" % (i, clean_text(json.dumps(g))))
            continue
        result, gcode = g.get("result"), g.get("exit_code")
        if secret_scan_gate(g):
            verdict = g.get("verdict_line")
            if result == "pass" and (gcode is None or exactly_zero(gcode)) and isinstance(verdict, str) and verdict.startswith(SECRET_SCAN_PASS):
                continue
            reasons.append("the secret-scan gate `%s` is no pass of qargi secret-scan (result %s, exit_code %s, verdict_line %s): a missing, skipped or failed secret scan "
                           "is a failed check; run `qargi secret-scan --project PROJECT --range BASE_SHA..HEAD` and quote its verdict line, or report BLOCKED instead of DONE"
                           % (clean_text(g.get("name")), clean_text(json.dumps(result)), clean_text(json.dumps(gcode)), clean_text(json.dumps(verdict))))
            continue
        if result in GATE_RESULTS and (gcode is None or exactly_zero(gcode)):
            continue
        what = "failed" if result == "fail" else "is red"
        reasons.append("the gate `%s` %s (result %s, exit_code %s; a green gate is result pass or not run, its exit_code 0 when given): a member's own red gate stops the take-in; report BLOCKED instead of DONE"
                       % (clean_text(g.get("name", "?")), what, clean_text(json.dumps(result)), clean_text(json.dumps(gcode))))
    return reasons

# RUN_DIR was given where RUN_DIR/out is meant, unless the directory is an OUT itself
requested = os.path.abspath(run)
try:
    run = reports.output(requested)
except (ValueError, OSError) as e:
    sys.exit("FAIL cannot select OUT: %s" % clean_text(e))
if run != requested:
    N("checked %s (a run directory was given; the output directory is RUN_DIR/out)" % run)

member = os.environ.get("QARGI_MEMBER_RUN")
if member and os.path.realpath(member) != os.path.dirname(os.path.realpath(run)):
    print("qargi: member marker does not match the inspected run; structural check refused", file=sys.stderr)
    sys.exit(3)

def clone_changes(out, reasons):
    """(tracked, untracked) or None. worktree_changes runs nothing the member put in the clone's git configuration."""
    clone = os.path.join(os.path.dirname(os.path.abspath(out)), "clone")
    if not os.path.isdir(os.path.join(clone, ".git")):
        reasons.append("clone Git metadata is missing or not a directory")
        return None
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    from local_run import worktree_changes
    return worktree_changes(clone, reasons)

def uncommitted(out, status):
    if os.environ.get("QARGI_MEMBER_RUN"):
        N("clone inspection: not run (a member's structural check; the lead checks it)")
        return
    reasons = []
    ch = clone_changes(out, reasons)
    if ch is None:
        clone = os.path.join(os.path.dirname(os.path.abspath(out)), "clone")
        if os.path.lexists(clone):
            (N if status == "BLOCKED" else F)("%s worktree state is unknown: clone inspection failed: %s" % (clone, "; ".join(reasons)))
        return
    if not (ch[0] or ch[1]):
        return
    clone = os.path.join(os.path.dirname(os.path.abspath(out)), "clone")
    names = lambda ps: ", ".join(ps[:5]) + (" ..." if len(ps) > 5 else "")
    if ch[0] and status != "BLOCKED":
        F("%s holds %d uncommitted change(s) to tracked files (%s) and OUT holds no patches: that is a refusal, not a finished task. Commit and collect the work "
          "(git format-patch --binary --ignore-submodules=none into OUT/patches), or report BLOCKED with the reason" % (clone, len(ch[0]), names(ch[0])))
    elif ch[0]:
        N("%s holds %d uncommitted change(s) to tracked files (%s); the run is BLOCKED and returns no patches" % (clone, len(ch[0]), names(ch[0])))
    if ch[1]:
        W("%s holds %d untracked file(s) no commit has (%s) and OUT holds no patches" % (clone, len(ch[1]), names(ch[1])))

def patch_inventory(out):
    """The set review apply takes: every regular *.patch, one that starts with a dot included. An entry apply passes over (a link, a directory) and a directory that cannot be read fail:
a failed read is never a series with no patch. OUT/patches is opened without following a link, as find would list nothing below one."""
    d = os.path.join(out, "patches")
    try:
        fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []
    except OSError as e:
        if os.path.islink(d):
            F("%s is a link: review apply and the scrub list no patch below it, so check and apply would see different series" % d)
        elif os.path.lexists(d) and not os.path.isdir(d):
            F("%s is not a directory: the patches go in OUT/patches/*.patch" % d)
        else:
            F("%s cannot be read (%s): its patches cannot be listed" % (d, e.strerror or e))
        return []
    found = []
    try:
        try:
            names = os.listdir(fd)
        except OSError as e:
            F("%s cannot be read (%s): its patches cannot be listed" % (d, e.strerror or e))
            return []
        # by the bytes of the names, the order review apply takes them in (LC_ALL=C sort)
        for name in sorted(names, key=os.fsencode):
            if not name.endswith(".patch"):
                continue
            path = os.path.join(d, name)
            if name.startswith("."):
                F("%s: a hidden patch file (its name starts with a dot) in OUT/patches, which review apply would apply with the others: name each patch as git format-patch does, or remove it" % name)
                continue
            try:
                regular = stat.S_ISREG(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode)
            except OSError as e:
                F("%s cannot be read (%s)" % (path, e.strerror or e))
                continue
            if not regular:
                F("%s in OUT/patches is not a regular file (a link or a directory), which review apply passes over: check and apply would see different series" % name)
                continue
            found.append(path)
    finally:
        os.close(fd)
    return found

patches = patch_inventory(run)
# decided once, before any mail is read: neither a partial inventory nor a patch series can stand in for a review
run_class = class_of_run(run)
read_only = run_class == "read-only"
if patches and read_only:
    F("a read-only run returns a report and cannot include patches in OUT/patches")
if fails:
    print("\n".join(fails))
    sys.exit(1)
if not patches:
    # PREFIXreport.md when the task block gave an OUT_PREFIX (a team run: review--report.md)
    try:
        selected = reports.discover(run)
    except (OSError, ValueError) as e:
        F("cannot select one regular report: %s" % clean_text(e))
        print("\n".join(fails))
        sys.exit(1)
    # a report is no product of a write run: the member would choose which checks its run gets by adding a file
    if selected and run_class != "write":
        base, text = selected
        if text.strip() and re.search(r"(?mi)^#+\s*findings\b", text):
            last = [l.strip() for l in text.splitlines() if l.strip()][-1]
            rman = None
            try:
                rman = reports.document(os.path.join(run, base[:-len("report.md")] + "manifest.json"))
            except Exception as e:
                F("%s: %smanifest.json missing or unreadable (%s); a report-only run returns report.md and manifest.json" % (base, base[:-len("report.md")], e))
            if rman is not None:
                try:
                    reports.consistent(text, rman)
                except ValueError as e:
                    F("%s: %s" % (base, e))
            if not re.fullmatch(r"verdict: (accept|revise)", last):
                F("%s: the last line must be `verdict: accept` or `verdict: revise` (it is: %s)" % (base, last[:60]))
            if not re.search(r"(?mi)^#+\s*checked\b", text):
                W("%s: no `# Checked` section (what you ran with its exit status; what you only read)" % base)
            # only a failure counts: the lead's manifest of a report-only run (lib/local_run.py package) has an empty done.command
            dp = done_problem(rman, run)
            if dp and dp[0] == "FAIL":
                F(dp[1])
            for why in red_problems(rman):
                F(why)
            if rman is not None:
                check_scan(run, selected, rman)
            uncommitted(run, rman.get("status") if isinstance(rman, dict) else None)
            if fails:
                print("\n".join(fails + warns + notes)); print("%d fail, %d warn" % (len(fails), len(warns))); sys.exit(1)
            write_facts(text, last, rman)
            print("OK report-only run: %s holds a Findings section and ends with its verdict (%d chars)" % (base, len(text)))
            if warns or notes: print("\n".join(warns + notes))
            if last == "verdict: revise":
                if not lead_reads:
                    print("qargi: %s ends with `verdict: revise`: the reviewer asks for changes, so this is exit 1 (the lead reads such a verdict on purpose with --lead)" % base, file=sys.stderr)
                    sys.exit(1)
                print(last)
            sys.exit(0)
    try:
        m0 = reports.document(os.path.join(run, "manifest.json"))
    except Exception:
        m0 = None
    if read_only:
        F("report has no Findings section" if selected else "read-only run has no report")
    elif m0 is not None and m0.get("commits") == [] and (allow_empty or m0.get("status") == "BLOCKED"):
        check_scan(run, selected, m0)
        dp = done_problem(m0, run)
        if dp and dp[0] == "FAIL":
            F(dp[1])
        for why in proof_problems(m0, run) + red_problems(m0):
            F(why)
        for why in missing_scan_problems(m0):
            F(why)
        uncommitted(run, m0.get("status"))
        if fails:
            print("\n".join(fails + warns + notes)); print("%d fail, %d warn" % (len(fails), len(warns))); sys.exit(1)
        print("OK no commits (status %s)%s" % (m0.get("status"), ": " + m0["blocked_reason"] if m0.get("blocked_reason") else ""))
        if warns or notes: print("\n".join(warns + notes))
        sys.exit(0)
    elif selected and run_class == "write":
        F("%s: a report is no product of a write run. Return the patches in OUT/patches, or a manifest.json with commits [], which the lead checks with --allow-empty" % selected[0])
        uncommitted(run, m0.get("status") if m0 is not None else None)
        print("\n".join(fails + warns + notes))
        sys.exit(1)
    if fails:
        print("\n".join(fails))
    print("FAIL no patches found in %s, and no report.md (or PREFIXreport.md) with a Findings section" % run)
    # a read-only member runs this as its DONE before its final message exists, so its report may not be in OUT yet
    print("If you are a read-only member and your report is not stored yet, this is not a failed review, the check has no report to read yet.\n"
          "  If your file tool is refused for report.md, write the report text under another name in %s and run: qargi local report %s --from NAME\n"
          "  and run this check again. If every write is refused, put the whole report in your final message: the lead stores it with `qargi review save RUN`."
          % (run, os.path.dirname(os.path.abspath(run))))
    sys.exit(1)
try:
    man = reports.document(os.path.join(run, "manifest.json"))
except Exception as e:
    man = {}; F("manifest.json missing or unreadable (%s)" % e)

# the paths of a patch are read as git am and git apply -p1 read them (transfer encoding undone, C-style quotes undone), and git's own list must agree: a path git names
# that this reading lacks is a patch whose paths cannot be read. git runs outside any repository: in one, git apply drops the paths outside the current directory
_C_ESC = {ord("a"): 7, ord("b"): 8, ord("f"): 12, ord("n"): 10, ord("r"): 13, ord("t"): 9, ord("v"): 11, ord("\\"): 92, ord('"'): 34}
_EXT = (b"old mode ", b"new mode ", b"deleted file mode ", b"new file mode ", b"copy from ", b"copy to ", b"rename old ", b"rename new ", b"rename from ",
        b"rename to ", b"similarity index ", b"dissimilarity index ", b"index ", b"--- ", b"+++ ")

def c_unquote(b):
    """(name, rest), or None when the quoting is broken."""
    out, i = bytearray(), 1
    while i < len(b):
        c = b[i]
        if c == 34:
            return bytes(out), b[i + 1:]
        if c == 92:
            e = b[i + 1:i + 2]
            if e and e[0] in _C_ESC:
                out.append(_C_ESC[e[0]]); i += 2; continue
            o = b[i + 1:i + 4]
            if re.fullmatch(rb"[0-3][0-7][0-7]", o):
                out.append(int(o, 8)); i += 4; continue
            return None
        out.append(c); i += 1
    return None

def strip1(name):
    """As git apply -p1; None when it has no such component."""
    k = name.find(b"/")
    return name[k + 1:] or None if k > 0 else None

def header_names(rest):
    """[] when they cannot be told apart (two unquoted names with a space that differ): the extended header lines then name them."""
    if rest.startswith(b'"'):
        q = c_unquote(rest)
        if not q or not q[1].startswith(b" "):
            return []
        first, second = q[0], q[1][1:]
    else:
        k = rest.rfind(b' "')                             # git quotes a name that holds a double quote, so an unquoted first name holds no ` "`
        q = c_unquote(rest[k + 1:]) if k >= 0 else None
        if q and q[1] == b"":
            return [n for n in (strip1(rest[:k]), strip1(q[0])) if n]
        for k in [m.start() for m in re.finditer(rb" ", rest)]:   # both unquoted: the one split where the two names are the same
            if strip1(rest[:k]) and strip1(rest[:k]) == strip1(rest[k + 1:]):
                return [strip1(rest[:k])]
        return []
    if second.startswith(b'"'):
        q = c_unquote(second)
        if not q or q[1]:
            return []
        second = q[0]
    return [n for n in (strip1(first), strip1(second)) if n]

def line_name(v, prefixed):
    """Quoted, or unquoted up to a tab for ---/+++ (git ends the name there). None when it cannot be read."""
    if v.startswith(b'"'):
        q = c_unquote(v)
        if not q:
            return None
        name = q[0]
    else:
        name = v.split(b"\t", 1)[0] if prefixed else v
    return strip1(name) if prefixed else (name or None)

def git_dir():
    """Empty, removed at exit, with no repository above it."""
    global _GIT_DIR
    if not _GIT_DIR:
        import atexit, shutil, tempfile
        _GIT_DIR = tempfile.mkdtemp(prefix="review-check.")
        atexit.register(shutil.rmtree, _GIT_DIR, True)
    return _GIT_DIR

def git(args, stdin=None):
    """(process, None) or (None, why), with no GIT_* variable of the caller and no configuration of the system or the user."""
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=os.path.dirname(git_dir()), LC_ALL="C")
    try:
        with open(stdin, "rb") if stdin else open(os.devnull, "rb") as f:
            return subprocess.run(["git"] + args, cwd=git_dir(), env=env, stdin=f, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120), None
    except (OSError, subprocess.SubprocessError) as e:
        return None, "git %s: %s" % (args[0], e)

def git_error(r, what):
    return "%s: %s" % (what, " ".join(r.stderr.decode("utf-8", "replace").split())[:200] or "exit %d" % r.returncode)

def am_format(raw):
    """None for an mbox mail, else the format, told as builtin/am.c does. An StGit series lists other patch files, which this check would never see."""
    lines = [l[:-1] if l.endswith(b"\r") else l for l in raw.split(b"\n")]
    k = next((i for i, l in enumerate(lines) if l), None)
    if k is None:
        return "an empty file"
    first, nxt = lines[k], lines[k + 1:k + 3] + [b"", b""]
    if first.startswith((b"From ", b"From: ")):
        return None
    if first.startswith(b"# This series applies on GIT commit"):
        return "an StGit series file (a list of other patch files, which git am reads relative to its directory)"
    if first == b"# HG changeset patch":
        return "a Mercurial patch"
    if not nxt[0] and nxt[1].startswith((b"From:", b"Author:", b"Date:")):
        return "an StGit patch"
    return "a file whose first line that is not empty starts with neither `From ` nor `From: `"

def am_parts(path):
    """(files, None) or (None, why), split as review apply runs git am --keep-cr."""
    import tempfile
    d = tempfile.mkdtemp(dir=git_dir())
    r, why = git(["mailsplit", "-b", "--keep-cr", "-o" + d, "--", os.path.abspath(path)])
    if why or r.returncode:
        return None, why or git_error(r, "git mailsplit")
    parts = []
    for m in sorted(f for f in os.listdir(d) if f.isdigit()):
        r, why = git(["mailinfo", "-u", os.path.join(d, m + ".msg"), os.path.join(d, m + ".patch")], stdin=os.path.join(d, m))
        if why or r.returncode:
            return None, why or git_error(r, "git mailinfo of message %d" % int(m))
        parts.append(os.path.join(d, m + ".patch"))
    return parts, None

def git_names(path, empty_ok=False):
    """(paths, None) or (None, why); empty_ok: a patch in which git finds no diff names none."""
    r, why = git(["apply", "--numstat", "-z", "--whitespace=nowarn", os.path.abspath(path)])
    if why:
        return None, why
    if r.returncode:
        if empty_ok and b"No valid patches in input" in r.stderr:
            return set(), None
        return None, git_error(r, "git apply --numstat")
    names, toks = set(), r.stdout.split(b"\0")
    while toks:
        t = toks.pop(0)
        if not t:
            continue
        m = re.fullmatch(rb"(?s)(?:\d+|-)\t(?:\d+|-)\t(.*)", t)
        if not m:
            return None, "git apply --numstat printed a line it cannot be read from"
        if m.group(1):
            names.add(m.group(1))
        else:                                            # a rename or copy as two names
            names.update(toks[:2]); del toks[:2]
    return names, None
_GIT_DIR = None

def patch_paths(path, raw):
    """(names, paths, None) or (None, None, why): one name per diff, and every path it touches, both of a rename or copy."""
    lines, names, paths, i = raw.split(b"\n"), [], set(), 0
    while i < len(lines):
        if not lines[i].startswith(b"diff --git "):
            i += 1
            continue
        got = header_names(lines[i][len(b"diff --git "):])
        i += 1
        while i < len(lines) and lines[i].startswith(_EXT):
            h = lines[i]; i += 1
            if h.startswith((b"--- ", b"+++ ")):
                v = h[4:]
                if v == b"/dev/null" or v.startswith(b"/dev/null") and v[9:10].isspace():
                    continue
                n = line_name(v, True)
            elif h.startswith((b"rename ", b"copy ")):
                n = line_name(h.split(b" ", 2)[2], False)
            else:
                continue
            if n is None:
                return None, None, "line %r" % h.decode("utf-8", "replace")[:80]
            got.append(n)
        if not got:
            return None, None, "a diff names no path that can be read"
        names.append(got[-1]); paths.update(got)
    if not names and any(a.startswith(b"--- ") and b.startswith(b"+++ ") for a, b in zip(lines, lines[1:])):
        return None, None, "a diff that is not in git's format"
    if raw.strip():
        gn, why = git_names(path, empty_ok=not names)
        if why:
            return None, None, why
        if gn - paths:
            return None, None, "git reads %s, which the check does not" % ", ".join(sorted(shown(n.decode("utf-8", "surrogateescape")) for n in gn - paths)[:4])
    d = lambda b: b.decode("utf-8", "surrogateescape")
    return [d(n) for n in names], {d(n) for n in paths}, None

def shown(p):
    if not re.search(r'[\x00-\x1f\x7f"\\\udc80-\udcff]', p):
        return p
    esc = {7: "\\a", 8: "\\b", 9: "\\t", 10: "\\n", 11: "\\v", 12: "\\f", 13: "\\r", 34: '\\"', 92: "\\\\"}
    return '"' + "".join(esc.get(ord(c)) or ("\\%03o" % (ord(c) - 0xdc00) if 0xdc80 <= ord(c) <= 0xdcff else "\\%03o" % ord(c) if ord(c) < 32 or ord(c) == 127 else c)
                         for c in p) + '"'

info = []
for p in patches:
    raw = open(p, "rb").read()
    t = raw.decode("utf-8", "replace")
    unfolded = re.sub(r"\n[ \t]+", " ", t.split("\n\n", 1)[0])   # git folds long header lines
    subj = re.search(r"(?m)^Subject: (?:\[PATCH[^\]]*\] )?(.*)$", unfolded)
    date = re.search(r"(?m)^Date: (.*)$", t)
    head, _, rest = t.partition("\n---\n")
    body = head.split("\n\n", 1)[1].strip() if "\n\n" in head else ""
    files, paths = [], set()
    fmt = am_format(raw)
    if fmt:   # its paths are not read: git am would not read it as the mail am_parts splits
        F("%s: %s, not a mail in mbox format (git format-patch output): git am reads it in another way, and only that format is accepted" % (os.path.basename(p), fmt))
    parts, why = am_parts(p) if not fmt else ([], None)
    for part in parts or []:
        with open(part, "rb") as f:
            pf, pp, why = patch_paths(part, f.read())
        if why:
            break
        files += pf; paths |= pp
    if why:
        F("%s: the paths it touches cannot be read (%s): a patch whose paths cannot be read is never accepted" % (os.path.basename(p), why))
    climb = sorted(x for x in paths if ".." in x.split("/"))
    if climb:
        F("%s: %d path(s) with a .. component (%s): git am refuses such a path, and so does this check" % (os.path.basename(p), len(climb), ", ".join(map(shown, climb[:8]))))
    changed = len(re.findall(r"(?m)^[+-](?![+-]{2} )", t))
    areas = {f.split("/")[0] for f in files}
    ts = None
    if date:
        try: ts = parsedate_to_datetime(date.group(1)).timestamp()
        except Exception: pass
    info.append({"name": os.path.basename(p), "subject": subj.group(1).strip() if subj else "", "body": body,
                 "files": files, "paths": paths, "changed": changed, "areas": areas, "ts": ts})

n = len(info)
nums = [re.match(r"(\d{4})-", i["name"]) for i in info]
if not all(nums) or [int(m.group(1)) for m in nums] != list(range(1, n + 1)):
    F("patches are not numbered 0001..%04d in order (git format-patch output)" % n)
for i in info:
    if not i["subject"]: F("%s: no subject" % i["name"])
    if not i["body"]:
        F("%s: the commit message has no body; each commit must say what changed and why, so its context travels with it" % i["name"])

def task_scope(out):
    """The guard keeps a member from writing the task block."""
    try:
        text = open(os.path.join(os.path.dirname(os.path.abspath(out)), "task.md"), errors="replace").read()
    except OSError:
        return None
    m = re.search(r"(?m)^[ \t]*(?:[-*][ \t]+)?SCOPE:[ \t]*(.*)$", text)
    paths = [p for p in re.split(r"[,\s]+", m.group(1)) if p] if m else []
    return None if paths in ([], ["none"]) else paths

def widened():
    """QARGI_SCOPE_WIDENED, set by the lead's `review check` and `review apply` from the lead's registry, and always set, so that an inherited value never counts.
A member's check never reads it."""
    if os.environ.get("QARGI_MEMBER_RUN"):
        return []
    try:
        recs = json.loads(os.environ.get("QARGI_SCOPE_WIDENED") or "[]")
    except ValueError:
        return []
    if not isinstance(recs, list):
        return []
    return [r for r in recs if isinstance(r, dict) and isinstance(r.get("added"), list) and r["added"] and all(isinstance(p, str) and p for p in r["added"])]

def clean(t):
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(t))

# SCOPE is a hard limit: no patch may touch a path outside it
scope = task_scope(run)
given_scope = list(scope or [])   # the SCOPE of the task block alone, before any widening
if scope:
    for w in widened():
        scope = scope + [p for p in w["added"] if p not in scope]
        print("scope widened by %s at %s: added %s; why: %s" % (clean(w.get("by") or "?"), clean(w.get("at") or "?"), clean(", ".join(w["added"])), clean(w.get("why") or "?")))
scope = scope or [str(s) for s in (man.get("scope") if isinstance(man.get("scope"), list) else [])]

def guarded(paths):
    """(paths, None), or ([], why) when the protected locations cannot be told. Found anywhere in the path, as the guard finds them."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    try:
        import guard
        held = [tuple(c) for c in guard.resource_dirs()[0]]
    except Exception as e:
        return [], " ".join(str(e).split())[:200] or type(e).__name__
    def hit(p):
        comps = p.split("/")
        return any(tuple(comps[k:k + len(c)]) == c for c in held for k in range(len(comps) - len(c) + 1))
    return [p for p in paths if hit(p)], None

if scope:
    listed = man.get("touched_paths") if isinstance(man.get("touched_paths"), list) else []
    touched = {f for i in info for f in i["paths"]} | {str(t.get("path", "") if isinstance(t, dict) else t) for t in listed}
    outside = sorted(p for p in touched if p and not in_scope(p, scope))
    if outside:
        F("%d path(s) outside SCOPE (%s): %s; stop with BLOCKED naming the path, or list the change under noticed_not_acted_on" % (len(outside), ", ".join(scope), ", ".join(map(shown, outside[:8])) + (" ..." if len(outside) > 8 else "")))
    # a path that only a widened entry covers never lies in a location the guard protects: review widen looks at the entry, this at what the series adds below it
    via_widen = sorted(p for p in touched if p and given_scope and in_scope(p, scope) and not in_scope(p, given_scope))
    if via_widen:
        bad, why = guarded(via_widen)
        if why:
            F("%d path(s) inside SCOPE only through qargi review widen, and the locations the guard protects cannot be told (%s): %s" % (len(via_widen), why, ", ".join(map(shown, via_widen[:8]))))
        elif bad:
            F("%d path(s) inside SCOPE only through qargi review widen lie in a location the guard protects (installed skills or agent definitions): %s; a widened SCOPE never accepts them"
              % (len(bad), ", ".join(map(shown, bad[:8])) + (" ..." if len(bad) > 8 else "")))

dp = done_problem(man, run) if man else None
if dp:
    (F if dp[0] == "FAIL" else W)(dp[1])
for why in proof_problems(man, run) + red_problems(man) + (missing_scan_problems(man) if man else []) + rescan_problems(run, patches, man):
    F(why)
# review apply takes in only a series whose manifest says DONE: a BLOCKED run passes here as the record of a failed task
if man and man.get("status") != "DONE":
    st = man.get("status")
    shown = clean_text(st) if isinstance(st, str) and st.strip() else "(none)"
    (N if st == "BLOCKED" else W)("the manifest says status %s, not DONE: review check records the run, but review apply refuses to apply its %d patch(es) "
                                   "(only a series whose verified manifest says DONE is taken in)" % (shown, n))

if man:
    commits = man.get("commits", [])
    if len(commits) != n: F("manifest lists %d commit(s) but there are %d patch(es): one patch per commit" % (len(commits), n))
    subjects = {c.get("subject", "").strip() for c in commits}
    for i in info:
        if subjects and i["subject"] not in subjects: W("%s: its subject is not among the manifest's commits" % i["name"])
    adv = man.get("commit_advice")
    if not adv: W("manifest has no commit_advice")
    elif len(adv) != n: W("commit_advice has %d entries for %d patches" % (len(adv), n))
    groups = man.get("patch_groups")
    if not groups: W("manifest has no patch_groups (which commits belong to which change)")
    else:
        listed = [s for g in groups for s in g.get("commits", [])]
        if sorted(listed) != sorted(c.get("sha", "")[:7] for c in commits) and sorted(listed) != sorted(c.get("sha", "") for c in commits) \
           and sorted(listed) != sorted(c.get("subject", "") for c in commits):
            W("patch_groups do not cover every commit exactly once (list commits by sha or subject)")
        for g in groups:
            if not g.get("why"): W("patch group %r has no why" % g.get("name"))
if not os.path.exists(os.path.join(run, "series.md")) and not os.path.exists(os.path.join(run, "patches", "series.md")):
    W("no series.md (a short account of each patch in order)")

total = sum(i["changed"] for i in info) or 1
allareas = set().union(*[i["areas"] for i in info])
cohesion_review = "This advisory area-count warning requires substantive cohesion review. Source acceptance requires independent review of concrete changes and dependencies, including supporting tests, docs and changelog."
if n == 1 and len(allareas) >= 3:
    W("one patch touches %d areas (%s). %s" % (len(allareas), ", ".join(sorted(allareas)), cohesion_review))
if n > 1:
    big = max(info, key=lambda i: i["changed"])
    if big["changed"] / total > 0.7 and len(big["areas"]) >= 3:
        W("%s holds %d%% of the changed lines across %d areas. %s" % (big["name"], 100 * big["changed"] // total, len(big["areas"]), cohesion_review))
ts = [i["ts"] for i in info if i["ts"]]
if n >= 3 and len(ts) == n and max(ts) - min(ts) < 120:
    W("all %d commits are dated within %d seconds: they look made in one batch at the end, and the contract says to commit as you go; make sure each one really stands alone and its message records the reasoning at that step" % (n, int(max(ts) - min(ts))))

for i in info:
    print("%s  %s  (%d file(s), %d changed line(s))" % (i["name"], i["subject"][:70], len(i["files"]), i["changed"]))
out = fails + warns + notes
print("\n".join(out) if out else "series ok: %d change-specific patch(es), each with its own message" % n)
print("%d fail, %d warn" % (len(fails), len(warns)))
sys.exit(1 if fails else 0)

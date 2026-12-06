#!/usr/bin/env python3
"""qargi capability: the record of what a project's agents must be able to do, and the verbs that take a need to a pack that serves it.

  capability.py need [TEXT] [--project P] [--role R]... [--kind K] [--terms WORDS] [--source init|lead|noticed|owner] [--evidence TEXT]... [--from-noticed ID]
  capability.py list [--project P] [--json]
  capability.py show CAP [--project P] [--json]
  capability.py interpret CAP [--project P] [--terms WORDS] [--online] [--candidate ID_OR_URL_OR_DIR]...
  capability.py decide CAP --candidate ID --action link|install|import|author|package|agent-tool|decline --why TEXT [--project P]
  capability.py brief CAP --name NAME --kind skill|tool [--scripts] [--project P]
  capability.py close CAP [--project P]
  capability.py supersede CAP --by CAP2 --why TEXT [--project P]

The record is one event file for each project, STATE/capabilities/PROJECT.jsonl (mode 600, in a directory of mode 700): a need, an
interpretation, a decision and a closure are each one line, and the capability is what its lines fold into (kind qargi-capability). The file is
changed whole under an exclusive lock (the checked writer of lib/packs_render.py): the new file is written beside it, synced and renamed over
it, so a reader sees the file before or after a line, never a part of one. Under that lock the writer checks again that the transition still
applies to the state the file holds (a decision taken meanwhile by another call refuses this one, capability-state) and that the file stays
within the 8 MiB its readers read (an append past it is refused and changes nothing). Each decision and closure carries a transition id
(txn) that its audit line names: a call stopped between the two is finished by the next call of the same verb with the same decision, or
the next close, which writes the missing audit line once, under the same lock, instead of refusing capability-state. The records are
working records, not configuration: they are not exported. Free text (the need, a reason, evidence) is stored cleaned (whitespace folded, at most 300 characters, secret-looking strings
redacted) and printed with its control, escape and bidirectional characters written out.

States: open, then decided, then satisfied; declined from open (decide --action decline); superseded from open or decided (supersede --by
CAP2: another capability of the project, not superseded itself, takes its place). A decision is taken once, and a closed capability is history.
need records a capability (open); with --from-noticed NOTE the capability is made from a member's noticed note, which is evidence only: the
need is TEXT, the lead's words, given with it or by the same call again later (a note's text never becomes the need, and brief refuses a
capability whose need has no words of the lead). Its id comes from the note and the project, the capability event is appended first, the audit line second and the note is given the disposition followup last, and a call that
meets the capability already there completes whatever of those is missing and changes nothing else, so twice, or after a call that stopped half
way, ends with one capability and one resolved note. interpret lists the candidates and decides nothing, in this order: library (packs the
library holds), catalog (catalog/tools.json), registry (only with --online), external (a candidate the owner or the lead named) and author
(always, last). Each carries `eligible` for each runtime of the targets (evaluated for that runtime and surface alone), `have` for each role
and `risk`. The only words that leave the host are the typed terms of --terms: never the need, a project name, a role or a path. A candidate
given with --candidate is an ID of catalog/tools.json, of the library or of a source of catalog/sources.json (an online ID is answered from the
local cache, else research-online-needed, unless --online asks its source), an https URL or a local directory. When one online ID is named,
the newest stored research report of that entry is the capability's research ({report, candidate}; nothing more is fetched), which skill|tool
import|update and discover install with --capability CAP and no --research select; an interpretation that names none records none. decide changes only the record;
package and agent-tool are taken only for a catalog candidate of that kind. brief prints the task that has a member draft the pack and dispatches
nothing. close computes, for each target (a role on a runtime and surface), whether the pack is linked, eligible and delivered, and refuses with
capability-not-met when it is not linked and eligible on every target. The packs it looks at are the decided candidate's and those an import or
update with --capability CAP named, by its audit line or by the pack's record (field capability); delivery on the cloud surface is read from the
last apply record of the role's instance (STATE/packs/applied/PROJECT-ROLE.json, written by qargi packs apply).

Targets are derived, never typed: for each role of the capability, the runtime the project uses on each surface (models.provider) and the extra
local runtimes it enabled. need, interpret, decide, brief, close, supersede and any verb given --online are the lead's: in a member run they are refused
(member-lead-verb, exit 2) before anything is read, written or requested. list and show only read.

Code that runs main() in process may pass transport (the tests: a fake that logs every request); the command line takes none."""
import fcntl, hashlib, json, os, re, secrets, stat, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402
import noticed as N  # noqa: E402  the notes members left, and their dispositions
import packs_check as PC  # noqa: E402  the content hash and the record of a pack
import packs_compat as C  # noqa: E402  whether a runtime may use a pack
import packs_origin as PO  # noqa: E402  the member test, the form of an origin URL
import packs_render as PR  # noqa: E402  the checked writer (write_whole)
import procenv as PE  # noqa: E402  the audit line, the time stamp
import discover as D  # noqa: E402  the catalog, the library, the sources and the one online run
import provider  # noqa: E402  the runtimes a project uses
import refusal  # noqa: E402

PROJECT_RE = re.compile(r"[a-z][a-z0-9]{0,23}\Z")
CAP_RE = re.compile(r"cap-[0-9a-f]{8}\Z")
DIGEST_RE = re.compile(r"[0-9a-f]{64}\Z")         # the name of a research report
NOTE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
TERM_RE = re.compile(r"[A-Za-z0-9-]{1,40}\Z")
NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")      # the name of a pack to author: a skill name and a tool name both take it
NAME_MAX = 40
TERMS_MAX = 6
KINDS = ("skill", "mcp", "package", "agent-tool")
ACTIONS = ("link", "install", "import", "author", "package", "agent-tool", "decline")
SOURCES = ("init", "lead", "noticed", "owner")
STORED_SOURCE = {"init": "init", "lead": "lead", "noticed": "member", "owner": "owner"}   # the type of the folded record
CLASSES = ("library", "catalog", "registry", "external", "author")
SURFACES = ("local", "cloud")
WORK_ROLES = ("build", "write", "review", "test")
LEAD_VERBS = ("need", "interpret", "decide", "brief", "close", "supersede")
PER_CLASS = 8                    # the candidates one class lists
FILE_MAX = 8 * 1024 * 1024
HIDDEN = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")
STOP = frozenset("the and for with that this from into onto over when then than have has are was were not but all any can use used using each "
                 "make makes made check checks need needs against between about after before".split())

USAGE = {
    "need": "qargi capability need [TEXT] [--project P] [--role R]... [--kind K] [--terms WORDS] [--source S] [--evidence TEXT]... [--from-noticed ID] [--json]",
    "list": "qargi capability list [--project P] [--json]",
    "show": "qargi capability show CAP [--project P] [--json]",
    "interpret": "qargi capability interpret CAP [--project P] [--terms WORDS] [--online] [--candidate ID_OR_URL_OR_DIR]... [--json]",
    "decide": "qargi capability decide CAP --candidate ID --action ACTION --why TEXT [--project P] [--json]",
    "brief": "qargi capability brief CAP --name NAME --kind skill|tool [--scripts] [--project P] [--json]",
    "close": "qargi capability close CAP [--project P] [--json]",
    "supersede": "qargi capability supersede CAP --by CAP2 --why TEXT [--project P] [--json]",
}
# the options of each verb: the ones that take a value, the ones that may be repeated, the switches, and how many words stand beside them
SPEC = {
    "need": {"valued": ("--project", "--role", "--kind", "--terms", "--source", "--evidence", "--from-noticed"), "multi": ("--role", "--evidence"), "flags": ("--json",), "pos": (0, 1)},
    "list": {"valued": ("--project",), "multi": (), "flags": ("--json",), "pos": (0, 0)},
    "show": {"valued": ("--project",), "multi": (), "flags": ("--json",), "pos": (1, 1)},
    "interpret": {"valued": ("--project", "--terms", "--candidate"), "multi": ("--candidate",), "flags": ("--online", "--json"), "pos": (1, 1)},
    "decide": {"valued": ("--project", "--candidate", "--action", "--why"), "multi": (), "flags": ("--json",), "pos": (1, 1)},
    "brief": {"valued": ("--project", "--name", "--kind"), "multi": (), "flags": ("--scripts", "--json"), "pos": (1, 1)},
    "close": {"valued": ("--project",), "multi": (), "flags": ("--json",), "pos": (1, 1)},
    "supersede": {"valued": ("--project", "--by", "--why"), "multi": (), "flags": ("--json",), "pos": (1, 1)},
}


def _point(name):
    """A named point of a verb (need-appended, need-audited). Nothing happens here; the tests replace this function in their own process to stop
    the verb at that point."""


# ---- text ---------------------------------------------------------------------------------------------------------------------

def vis(text):
    """text with every control, escape, bidirectional and zero-width character written out (\\x1b, \\u202e), and no line break."""
    out = []
    for c in str(text):
        if c.isprintable() and not HIDDEN.match(c) and c != "\n":
            out.append(c)
        elif ord(c) < 0x100:
            out.append("\\x%02x" % ord(c))
        else:
            out.append("\\u%04x" % ord(c))
    return "".join(out)


def clean(text):
    """The text as it is stored: whitespace folded, secret-looking strings redacted, at most 300 characters (the cleaning of lib/noticed.py)."""
    return N.clean(text)


def now():
    return PE.now()


JSON_OUT = []                    # [True] for a call given --json (main): the text of the verb is not printed, its one document is (emit_doc)


def say(text=""):
    """A line of a verb's text on standard output; nothing under --json, where the verb prints one document instead."""
    if not JSON_OUT:
        print(text)


def emit_doc(doc):
    print(json.dumps(doc, indent=2))


def transition(verb, project, cid, changed, audit_completed=False, note=None, next_step=None, notes=()):
    """The document of a verb that records or decides (kind qargi-capability-transition): what the call did, and the capability as the record
    holds it after the call (kind qargi-capability)."""
    c = fold(project)[cid]
    return {"schema": 1, "kind": "qargi-capability-transition", "verb": verb, "project": project, "id": cid, "state": c["state"], "changed": changed,
            "audit_completed": audit_completed, "note": note, "next": next_step, "notes": list(notes), "capability": c}


def fail(msg, code=1):
    print("qargi: " + msg, file=sys.stderr)
    raise SystemExit(code)


def usage(verb, why=None):
    print("qargi: %s%s" % (why + "; usage: " if why else "usage: ", USAGE[verb]), file=sys.stderr)
    raise SystemExit(2)


def refuse(code, pairs, verb):
    """Print the refusal and leave with its exit status. A literal refusal.refuse("CODE", ...) for each code (the catalogue's lint reads them)."""
    v = "capability " + verb
    if code == "capability-unknown":
        rc = refusal.refuse("capability-unknown", pairs, verb=v)
    elif code == "capability-state":
        rc = refusal.refuse("capability-state", pairs, verb=v)
    elif code == "capability-action":
        rc = refusal.refuse("capability-action", pairs, verb=v)
    elif code == "capability-not-met":
        rc = refusal.refuse("capability-not-met", pairs, verb=v)
    elif code == "member-lead-verb":
        rc = refusal.refuse("member-lead-verb", pairs, verb=v)
    elif code == "import-url-form":
        rc = refusal.refuse("import-url-form", pairs, verb=v)
    else:
        rc = D.refuse(code, pairs)
    raise SystemExit(rc)


# ---- the record ---------------------------------------------------------------------------------------------------------------

def cap_dir():
    return os.path.join(P.state(), "capabilities")


def cap_path(project):
    if not PROJECT_RE.fullmatch(project or ""):
        fail("not a project name: %s" % vis(project), 2)
    return os.path.join(cap_dir(), project + ".jsonl")


def make_dir():
    d = cap_dir()
    if os.path.islink(d):
        fail("%s is a link; nothing was changed" % d)
    os.makedirs(os.path.dirname(d), exist_ok=True)
    try:
        os.mkdir(d, 0o700)
    except FileExistsError:
        pass
    try:
        if os.stat(d).st_mode & 0o077:
            os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def read_bytes(path):
    """The bytes of the record file at path (b"" when there is none), opened without following a link, a regular file of this user only."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return b""
    except OSError as e:
        fail("cannot read %s: %s; nothing was changed" % (path, e.strerror or e))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            fail("%s is not a regular file of this user; nothing was changed" % path)
        if st.st_size > FILE_MAX:
            fail("%s is larger than %d bytes; nothing was changed" % (path, FILE_MAX))
        chunks = []
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
    finally:
        os.close(fd)


def events_of(project, data=None):
    """The events of the project's record (or of its bytes, data), in file order. A line that is not a JSON object with an `ev` and an `id`
    is left out."""
    out = []
    for raw in (read_bytes(cap_path(project)) if data is None else data).split(b"\n"):
        try:
            e = json.loads(raw.decode("utf-8")) if raw.strip() else None
        except (ValueError, UnicodeDecodeError, RecursionError):
            continue
        if isinstance(e, dict) and isinstance(e.get("ev"), str) and isinstance(e.get("id"), str):
            out.append(e)
    return out


class locked:
    """The exclusive lock of the project's record (STATE/capabilities/.PROJECT.lock), held for the with block."""

    def __init__(self, project):
        self.project = project

    def __enter__(self):
        d = make_dir()
        self.fd = os.open(os.path.join(d, "." + self.project + ".lock"), os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX)
        except BaseException:
            os.close(self.fd)
            raise
        return self

    def __exit__(self, *exc):
        os.close(self.fd)
        return False


def append(project, new_events, check=None):
    """The events added to the record whole: under an exclusive lock, the file is read, the lines are added, and the file is written beside
    itself, synced and renamed over the old one. Mode 600. check, given the capabilities the file holds under the lock, refuses (it ends
    the verb) or returns False to add nothing; True when the events were added. A file that would pass FILE_MAX, the most its readers
    read, is refused and stays as it was."""
    with locked(project):
        return append_locked(project, new_events, check)


def append_locked(project, new_events, check=None):
    """append, for a caller that holds the record's lock (locked) already."""
    path = cap_path(project)
    old = read_bytes(path)
    if check is not None and check(fold(project, data=old)) is False:
        return False
    if old and not old.endswith(b"\n"):
        old += b"\n"                            # a line cut off by a crash ends here and is skipped by every reader
    data = old + b"".join((json.dumps(e, sort_keys=True) + "\n").encode("utf-8") for e in new_events)
    if len(data) > FILE_MAX:
        fail("the capability record %s would grow to %d bytes, past the %d bytes its readers read; nothing was changed"
             % (path, len(data), FILE_MAX))
    try:
        PR.write_whole(path, data, 0o600)
    except OSError as e:
        fail("cannot write %s: %s; nothing was changed" % (path, e.strerror or e))
    return True


def as_list(v):
    """The dicts and strings of the list v ([] for anything else): the record is read back as written, and one that was edited by hand reads as far as it can."""
    return [x for x in v if isinstance(x, (dict, str))] if isinstance(v, list) else []


def as_dict(v):
    return v if isinstance(v, dict) else {}


def research_of(v):
    """The research of an interpret event as the record keeps it, {report: 64 hex, candidate: ID}, or None for anything else."""
    if isinstance(v, dict) and isinstance(v.get("report"), str) and DIGEST_RE.fullmatch(v["report"]) and isinstance(v.get("candidate"), str) and v["candidate"]:
        return {"report": v["report"], "candidate": v["candidate"]}
    return None


def selected_research(cid, state_dir):
    """(found, research) for the capability cid in the records under state_dir/capabilities: found is False when no project's record holds
    it; research is the report its last interpretation recorded ({report, candidate}) or None. skill|tool import|update and discover install
    with --capability CAP and without --research take that report (the design's 2.4). A capability id is unique within its project; one that
    two projects hold selects nothing (found, None)."""
    d = os.path.join(state_dir, "capabilities")
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".jsonl") and PROJECT_RE.fullmatch(n[:-6]))
    except OSError:
        return False, None
    hits = []
    for n in names:
        c = fold(n[:-6], data=read_bytes(os.path.join(d, n))).get(cid)
        if c is not None:
            hits.append(c)
    if not hits:
        return False, None
    return True, (hits[0]["research"] if len(hits) == 1 else None)


def fold(project, data=None, txns=None):
    """{id: capability document} of the project's events (of its bytes, data, when given), in the order they were first recorded (kind
    qargi-capability, schema 1). txns, a dict, gets {id: {"need"|"decide"|"close"|"supersede": txn}}: the transition id of each need in words, decision,
    closure and supersession the fold took, and "need_pending": True for a need in words whose event marks its audit line pending (audit:
    pending) and that no need-audited event of the same transition has completed since."""
    caps = {}
    for e in events_of(project, data):
        cid, ev = e["id"], e["ev"]
        if ev == "need" and cid not in caps:
            if txns is not None and isinstance(e.get("txn"), str):
                txns.setdefault(cid, {})["need"] = e["txn"]      # a need in words (not from a note) carries one
                txns[cid]["need_pending"] = e.get("audit") == "pending"
            caps[cid] = {"schema": 1, "kind": "qargi-capability", "id": cid, "project": project, "state": "open", "need": str(e.get("need") or ""),
                         "terms": as_list(e.get("terms")), "roles": as_list(e.get("roles")), "kind_wanted": e.get("kind_wanted"),
                         "targets": as_list(e.get("targets")), "source": as_dict(e.get("source")), "evidence": as_list(e.get("evidence")),
                         "candidates": [], "research": None, "decision": None, "closure": [], "superseded": None}
        elif cid in caps:
            c = caps[cid]
            if ev == "need-audited":
                if txns is not None and txns.get(cid, {}).get("need") == e.get("txn"):
                    txns[cid]["need_pending"] = False           # the audit line of that need is written
            elif ev == "need-text" and not c["need"] and c["state"] in ("open", "decided"):
                c["need"] = str(e.get("need") or "")       # the lead's words for a need made from a note without them
            elif ev == "interpret" and c["state"] == "open":
                c["candidates"] = as_list(e.get("candidates"))
                if isinstance(e.get("terms"), list):
                    c["terms"] = e["terms"]
                c["research"] = research_of(e.get("research"))     # each interpretation says which report, if any, goes with it
            elif ev == "decide" and c["state"] == "open" and e.get("state") in ("decided", "declined"):
                c["decision"], c["state"] = as_dict(e.get("decision")), e["state"]
                if txns is not None:
                    txns.setdefault(cid, {})["decide"] = e.get("txn") if isinstance(e.get("txn"), str) else None
            elif ev == "close" and c["state"] == "decided":
                c["closure"], c["state"] = as_list(e.get("closure")), "satisfied"
                if txns is not None:
                    txns.setdefault(cid, {})["close"] = e.get("txn") if isinstance(e.get("txn"), str) else None
            elif ev == "supersede" and c["state"] in ("open", "decided") and isinstance(e.get("by"), str) and CAP_RE.fullmatch(e["by"]) and e["by"] != cid:
                c["state"], c["superseded"] = "superseded", {"by": e["by"], "why": str(e.get("why") or ""), "at": str(e.get("at") or "")}
                if txns is not None:
                    txns.setdefault(cid, {})["supersede"] = e.get("txn") if isinstance(e.get("txn"), str) else None
    return caps


def audit_has(verb, cap):
    """True when the audit log holds a line of verb whose detail starts with the capability id."""
    mark = ('"verb": "%s"' % verb).encode()
    try:
        with open(os.path.join(P.state(), "audit.log"), "rb") as f:
            for line in f:
                if mark in line:
                    try:
                        if json.loads(line.decode("utf-8")).get("detail", "").split(" ", 1)[0] == cap:
                            return True
                    except (ValueError, UnicodeDecodeError, AttributeError):
                        continue
    except OSError:
        pass
    return False


TXN_RE = re.compile(r"[0-9a-f]{16}\Z")


def new_txn():
    return secrets.token_hex(8)


def audit_has_txn(verb, txn):
    """True when the audit log holds a line of verb whose detail ends with the transition id (`... txn ID`)."""
    mark = ('"verb": "%s"' % verb).encode()
    try:
        with open(os.path.join(P.state(), "audit.log"), "rb") as f:
            for line in f:
                if mark in line and txn.encode() in line:
                    try:
                        if json.loads(line.decode("utf-8")).get("detail", "").split()[-2:] == ["txn", txn]:
                            return True
                    except (ValueError, UnicodeDecodeError, AttributeError):
                        continue
    except OSError:
        pass
    return False


def finish_audit(project, cid, ev, detail):
    """Under the record's lock: when the capability's need in words, decision or closure (ev) is recorded and its audit line is not (a call stopped between
    the two), write that line, detail then its transition id, once; True when it did."""
    with locked(project):
        txns = {}
        fold(project, txns=txns)
        t = txns.get(cid, {}).get(ev)
        if not isinstance(t, str) or not TXN_RE.fullmatch(t) or audit_has_txn("capability-" + ev, t):
            return False
        PE.audit("capability-" + ev, "%s txn %s" % (detail, t))
        return True


def state_is(cid, allowed, verb, project):
    """A check for append: the capability is still in one of the states allowed, under the lock (else capability-state); a capability the record no
    longer holds (the file was replaced meanwhile) is capability-unknown, which names the project, not a state the catalogue does not have."""
    def check(caps):
        if cid not in caps:
            refuse("capability-unknown", [("verb", "capability " + verb), ("cap", cid), ("project", project)], verb)
        st = caps[cid]["state"]
        if st not in allowed:
            refuse("capability-state", [("verb", "capability " + verb), ("cap", cid), ("state", st)], verb)
        return True
    return check


# ---- the project --------------------------------------------------------------------------------------------------------------

def project_of(opts, verb):
    """(project, its stored answers): --project, else the one the checkout or QARGI_PROJECT names; a project that is not stored is an error."""
    project = opts.get("--project") or D.infer_project()
    if not project:
        fail("which project? Give --project NAME, run this inside its repository, or set QARGI_PROJECT", 2)
    if not PROJECT_RE.fullmatch(project):
        fail("not a project name: %s" % vis(project), 2)
    answers = D.project_answers(project)
    if not answers or not isinstance(answers, dict):
        fail("no stored answers for project '%s' (qargi project list)" % vis(project), 2)
    return project, answers


def work_roles(answers):
    return [r for r in (answers.get("roles") or {}) if r in WORK_ROLES] if isinstance(answers.get("roles"), dict) else []


def targets_of(answers, project, roles):
    """[{role, runtime, surface}]: for each role, the runtime the project uses on each surface it names one for, and the extra local runtimes it
    enabled."""
    runtimes = []
    for surface in SURFACES:
        try:
            rt = provider.resolve_project(answers, surface, project)[0]
        except provider.ProviderError:
            continue                            # no runtime named for that surface
        runtimes.append((rt, surface))
        if surface == "local":
            extra = ((answers.get("models") or {}).get("extra_runtimes") or {}).get("local") if isinstance(answers.get("models"), dict) else None
            for x in (extra if isinstance(extra, list) else []):
                if isinstance(x, str) and provider.NAME_RE.match(x) and (x, "local") not in runtimes:
                    runtimes.append((x, "local"))
    return [{"role": r, "runtime": rt, "surface": s} for r in roles for rt, s in runtimes]


def links_reaching(project, role):
    """The packs ("skill:NAME", "tool:NAME") a role gets: the links of a scope that reaches it, less what the role disabled."""
    try:
        with open(os.path.join(D.CONF, "packs", "links.json"), "rb") as f:
            links = json.loads(f.read().decode("utf-8")).get("links") or []
    except (OSError, ValueError, AttributeError, RecursionError):
        return set()
    answers = D.project_answers(project)
    off = ((answers.get("roles") or {}).get(role) or {}).get("packs_off") if isinstance(answers.get("roles"), dict) else None
    off = set(x for x in (off if isinstance(off, list) else []) if isinstance(x, str))
    got = set()
    for lk in links:
        if not isinstance(lk, dict) or not isinstance(lk.get("pack"), str):
            continue
        s = lk.get("scope")
        if s == "user" or (s == "user-role" and lk.get("role") == role) or (s == "project" and lk.get("project") == project) \
                or (s == "project-role" and lk.get("project") == project and lk.get("role") == role):
            got.add(lk["pack"])
    return got - off


# ---- candidates ---------------------------------------------------------------------------------------------------------------

def need_words(need):
    """The words of the need, lower case, that a library or catalog entry is matched against here (never sent anywhere)."""
    words = []
    for w in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", (need or "").lower()):
        if len(w) >= 4 and w not in STOP and w not in words:
            words.append(w)
    return words


def pack_of(e):
    """{kind: skill|tool, name} of the pack the entry installs as, None for an entry that is no pack."""
    if e["kind"] == "skill":
        return {"kind": "skill", "name": (e.get("install") or {}).get("name") or e["name"]}
    if e["kind"] == "mcp":
        return {"kind": "tool", "name": (e.get("install") or {}).get("name") or e["name"]}
    return None


def library_declared(pack):
    """The compatible_providers of a library pack's record (None: it declares none, or none that reads)."""
    p = PC.item_path(os.path.join(D.CONF, "packs"), pack["kind"], pack["name"])
    if not os.path.exists(p):
        return None
    try:
        v = json.loads(PC.compat_of(p) or "null")
    except (ValueError, RecursionError):
        return None
    return v if isinstance(v, list) else None


def eligible_map(e, cls, answers, project, targets):
    """{runtime: bool} for the runtimes of the targets: whether the candidate's providers include the runtime on the surface (each surface
    evaluated alone, a runtime on two surfaces needs both). An entry that declares none yet (a catalog entry, a registry entry, an external
    or authored pack takes its declaration at import) counts as eligible; a library pack that declares none does not."""
    pack = pack_of(e) if cls == "library" else None
    declared = library_declared(pack) if pack else e.get("compatible_providers")
    out = {}
    for t in targets:
        if cls == "library":
            ok = declared is not None
        else:
            ok = True
        if ok and declared is not None:
            try:
                ok = C.evaluate(declared, answers, project, [t["surface"]], runtime=t["runtime"])[0]
            except (ValueError, provider.ProviderError):
                ok = False
        out[t["runtime"]] = out.get(t["runtime"], True) and ok
    return out


def have_map(e, project, answers, roles):
    """{role: bool}: whether the role has the entry now (a link that reaches it, the packages in its apt list, the tool on its members' lines)."""
    out = {}
    for r in roles:
        if e["kind"] in ("skill", "mcp"):
            pack = pack_of(e)
            out[r] = "%s:%s" % (pack["kind"], pack["name"]) in links_reaching(project, r)
        else:
            out[r] = bool(D.already_has(e, project, r))
    return out


def candidate_of(e, cls, project, answers, targets, roles):
    c = {"id": e["id"], "class": cls, "kind": e["kind"], "name": e["name"], "risk": e.get("risk", "low"), "eligible": eligible_map(e, cls, answers, project, targets),
         "have": have_map(e, project, answers, roles), "pack": pack_of(e)}
    inst = e.get("install") or {}
    if e["kind"] == "package":
        c["packages"] = [p for p in inst.get("packages", []) if isinstance(p, str)]
    if e["kind"] == "agent-tool" and isinstance(inst.get("tool"), str):
        c["tool"] = inst["tool"]
    return c


def external_candidate(ref, project, targets, roles, kind):
    """The candidate of an https URL or a local directory the owner or lead named (nothing is read or fetched here: the import reviews it)."""
    local = os.path.isdir(ref)
    if not local:
        try:
            PO.check_url(ref, "capability interpret")
        except PO.Refused as e:
            refuse(e.code, e.pairs, "interpret")
        value = ref
    else:
        value = os.path.realpath(ref)
    return {"id": "external:" + hashlib.sha256(value.encode("utf-8", "surrogateescape")).hexdigest()[:8], "class": "external", "kind": kind,
            "name": None, "ref": value, "risk": "medium", "eligible": {t["runtime"]: True for t in targets}, "have": {r: False for r in roles}, "pack": None}


def author_candidate(targets, roles, kind):
    return {"id": "author:new", "class": "author", "kind": kind, "name": None, "risk": "medium", "eligible": {t["runtime"]: True for t in targets},
            "have": {r: False for r in roles}, "pack": None}


def registry_entries(terms, transport, budget=None):
    """(entries, notes) of an online search of the registries and skills indexes of catalog/sources.json for the terms: the only text sent.
    budget is the interpretation's (shared with its candidate lookups)."""
    srcs, sterms = D.load_sources()
    plan, skipped = D.search_plan(srcs, terms)
    notes = ["not sent: %s (a term is lower-case letters, digits and hyphens; at most %d are sent)" % (", ".join(skipped), D.SEARCH_TERMS_MAX)] if skipped else []
    sent = [v["term"] for _, v in plan if v]
    o = D.Online("capability interpret", "capability interpret terms=%s" % (",".join(dict.fromkeys(sent)) or "none"), srcs, sterms, transport, budget)
    out, failed = {}, []
    try:
        for sid, values in plan:
            status, result, rec = o.page(sid, "search", **values)
            if status != "ok":
                failed.append((sid, status))
                continue
            for ent in result.get("entries", []):
                t = D.typed_entry(ent)
                if t is None:
                    continue
                if not values and terms and not any(w.lower() in t["name"].lower() for w in terms):
                    continue                   # a listing holds every entry: keep the ones a term names
                e = D.entry_of(sid, srcs[sid], t, rec.get("fetched"), values.get("term"))
                out.setdefault(e["id"], e)
    finally:
        o.end()
    for sid, status in dict.fromkeys(failed):
        notes.append({"refused": "the source %s was refused by a rule of the network boundary (%s)" % (sid, (o.run.refusal or ("?",))[0]),
                      "not-reached": "the budget of this search ended before the source %s" % sid}.get(status, "the source %s could not be reached" % sid))
    return list(out.values()), notes


def class_of(e):
    return "library" if e.get("source") == "library" else "catalog" if e.get("source") == "catalog" else "registry"


def tokens(text):
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def scored(pool, words):
    """The entries of the pool that a word names, best first: a word counts for each of the id and name, the tags and the summary it is a whole
    word of (a word with hyphens: every part of it is); then by id."""
    rows = []
    for e in pool:
        name, tags, summary = tokens(e["id"] + " " + e["name"]), tokens(" ".join(e.get("tags") or [])), tokens(e.get("summary"))
        n = 0
        for w in words:
            parts = tokens(w)
            if parts:
                n += 3 * (parts <= name) + 2 * (parts <= tags) + (parts <= summary)
        if n:
            rows.append((n, e))
    rows.sort(key=lambda r: (-r[0], r[1]["id"]))
    return [e for _, e in rows]


# ---- reading a capability -----------------------------------------------------------------------------------------------------

def find(project, cap, verb):
    """The folded capability of the project, or the refusal capability-unknown."""
    if not CAP_RE.fullmatch(cap or ""):
        given = cap if isinstance(cap, str) and 0 < len(cap) <= 80 and cap.isprintable() else "not-an-id"
        refuse("capability-unknown", [("verb", "capability " + verb), ("cap", given), ("project", project)], verb)
    c = fold(project).get(cap)
    if c is None:
        refuse("capability-unknown", [("verb", "capability " + verb), ("cap", cap), ("project", project)], verb)
    return c


def need_state(c, verb, allowed=("open",)):
    if c["state"] not in allowed:
        refuse("capability-state", [("verb", "capability " + verb), ("cap", c["id"]), ("state", c["state"])], verb)


def show_text(c):
    out = ["capability %s   project %s   state %s" % (c["id"], c["project"], c["state"]),
           "  need: %s" % (vis(c["need"]) if c["need"] else "none in the lead's words yet (the note is evidence)"),
           "  roles: %s   kind: %s   terms: %s" % (", ".join(c["roles"]) or "none", c["kind_wanted"] or "any", ", ".join(vis(t) for t in c["terms"]) or "none"),
           "  source: %s%s at %s" % (vis(c["source"].get("type", "?")), " (note %s)" % vis(c["source"]["ref"]) if c["source"].get("ref") else "", vis(c["source"].get("at", "?")))]
    for ev in c["evidence"]:
        out.append("  evidence: %s %s" % (vis(ev.get("type", "?")), vis(ev.get("ref"))))
    out.append("  targets: %s" % ("; ".join("%s on %s (%s)" % (t["role"], t["runtime"], t["surface"]) for t in c["targets"]) or "none"))
    out.append("  candidates:" if c["candidates"] else "  candidates: none yet (qargi capability interpret %s)" % c["id"])
    out += [candidate_line(d) for d in c["candidates"]]
    if c["decision"]:
        d = c["decision"]
        out.append("  decision: %s%s  why: %s  at %s" % (d.get("action", "?"), " " + vis(d["candidate"]) if d.get("candidate") else "", vis(d.get("why", "")), vis(d.get("at", ""))))
    for r in c["closure"]:
        out.append("  closure: %s" % closure_line(r))
    if c.get("superseded"):
        x = c["superseded"]
        out.append("  superseded by %s  why: %s  at %s" % (vis(x.get("by", "?")), vis(x.get("why", "")), vis(x.get("at", ""))))
    return "\n".join(out)


def candidate_line(d):
    el = ", ".join("%s=%s" % (k, "yes" if v else "no") for k, v in d.get("eligible", {}).items())
    have = ", ".join("%s=%s" % (k, "yes" if v else "no") for k, v in d.get("have", {}).items())
    return "    %-9s %s  risk %s  eligible: %s  have: %s%s" % (d["class"], vis(d["id"]), d.get("risk", "?"), el or "-", have or "-",
                                                             "  (%s)" % vis(d["ref"]) if d.get("ref") else "")


def closure_line(r):
    return "%s on %s (%s): linked %s, eligible %s, delivered %s" % (r["role"], r["runtime"], r.get("surface", "?"), "yes" if r["linked"] else "no",
                                                                "n/a" if r["eligible"] is None else "yes" if r["eligible"] else "no", r["delivered"])


def emit(c, as_json):
    print(json.dumps(c, indent=2) if as_json else show_text(c))


# ---- the verbs ----------------------------------------------------------------------------------------------------------------

def parse_terms(text):
    terms = []
    for w in re.split(r"[\s,]+", text or ""):
        if not w:
            continue
        if not TERM_RE.fullmatch(w):
            fail("--terms takes words of letters, digits and hyphens (at most 40 characters each); %s is not one" % vis(w), 2)
        if w not in terms:
            terms.append(w)
    if len(terms) > TERMS_MAX:
        fail("--terms takes at most %d words" % TERMS_MAX, 2)
    return terms


def new_id(project, taken):
    while True:
        cid = "cap-" + secrets.token_hex(4)
        if cid not in taken:
            return cid


def need_targets(answers, project, roles):
    targets = targets_of(answers, project, roles)
    if not targets:
        fail("project %s names no runtime on any surface, so a capability has nowhere to be met (qargi project set %s models.provider NAME)" % (project, project))
    return targets


def need_in_words(project, answers, text, roles, kind, terms, source, evidence):
    """(capability id, recovered) of a need in words. It carries a transition id, as a decision and a closure do, and its event marks its audit
    line pending (audit: pending) until a need-audited event of that transition says the line is written. All of it is one section under the
    record's lock: the event, the audit line and the mark, so an overlapping call waits and never writes the line twice. A call is the retry of
    one that stopped in that section when an open capability's need is still pending and every field of the request is the same: the words,
    the roles, the kind, the terms, the source and the evidence; its audit line is then written (unless the current log holds it already) and
    marked, and that capability is the answer (recovered). A need whose line is marked written is never a retry: the same request again is a
    new need, also after the audit log was rotated."""
    src_type = STORED_SOURCE[source]
    with locked(project):
        txns = {}
        caps = fold(project, data=read_bytes(cap_path(project)), txns=txns)
        for c0 in caps.values():
            t = txns.get(c0["id"], {})
            t0 = t.get("need")
            if (c0["state"] == "open" and t.get("need_pending") is True and isinstance(t0, str) and TXN_RE.fullmatch(t0) and c0["need"] == text
                    and c0["roles"] == roles and c0["kind_wanted"] == kind and c0["terms"] == terms and c0["source"].get("type") == src_type
                    and c0["source"].get("ref") is None and c0["evidence"] == evidence):
                _point("need-recovering")
                if not audit_has_txn("capability-need", t0):
                    PE.audit("capability-need", "%s project=%s roles=%s source=%s txn %s" % (c0["id"], project, ",".join(c0["roles"]), src_type, t0))
                append_locked(project, [{"ev": "need-audited", "id": c0["id"], "txn": t0, "at": now()}])
                return c0["id"], True
        targets = need_targets(answers, project, roles)
        cid, txn = new_id(project, caps), new_txn()
        append_locked(project, [{"ev": "need", "id": cid, "at": now(), "need": text, "terms": terms, "roles": roles, "kind_wanted": kind,
                                 "targets": targets, "source": {"type": src_type, "ref": None, "at": now()}, "evidence": evidence,
                                 "txn": txn, "audit": "pending"}])
        _point("need-appended")
        PE.audit("capability-need", "%s project=%s roles=%s source=%s txn %s" % (cid, project, ",".join(roles), src_type, txn))
        append_locked(project, [{"ev": "need-audited", "id": cid, "txn": txn, "at": now()}])
        return cid, False


def cmd_need(pos, opts, multi):
    project, answers = project_of(opts, "need")
    note_id = opts.get("--from-noticed")
    source = opts.get("--source") or ("noticed" if note_id else "owner")
    if source not in SOURCES:
        fail("--source is one of: %s" % ", ".join(SOURCES), 2)
    if (source == "noticed") != bool(note_id):
        fail("--source noticed and --from-noticed ID go together", 2)
    kind = opts.get("--kind")
    if kind is not None and kind not in KINDS:
        fail("--kind is one of: %s" % ", ".join(KINDS), 2)
    terms = parse_terms(opts.get("--terms"))
    roles = []
    for r in multi.get("--role", []):
        roles += [x for x in r.split(",") if x]
    have = work_roles(answers)
    roles = list(dict.fromkeys(roles)) or have
    bad = [r for r in roles if r not in have]
    if bad:
        fail("%s is not a role of project %s (roles: %s)" % (vis(bad[0]), project, ", ".join(have) or "none"), 2)
    if not roles:
        fail("project %s has no role to state a need for (qargi project show %s)" % (project, project), 2)
    note = None
    if note_id:
        if not NOTE_RE.fullmatch(note_id):
            fail("not a note id: %s (qargi noticed list --all)" % vis(note_id), 2)
        note = N.fold(N.read_events()).get(note_id)
        if note is None:
            fail("no note %s (qargi noticed list --all)" % vis(note_id))
    text = clean(pos[0]) if pos else ""          # the lead's words only: a member's note is evidence, never the need
    if not text and not note:
        usage("need", "a need is given in words (TEXT), or by --from-noticed ID")
    caps = fold(project)
    stated = [{"type": "lead" if source == "lead" else "owner", "ref": clean(t)} for t in multi.get("--evidence", []) if clean(t)]
    made = False
    if note:
        cid = "cap-" + hashlib.sha256(("noticed\0%s\0%s" % (project, note_id)).encode()).hexdigest()[:8]
        if cid not in caps and note["disposition"] != "open":
            fail("note %s was given the disposition %s; only an open note becomes a capability" % (vis(note_id), note["disposition"]))
        if cid not in caps:
            targets = need_targets(answers, project, roles)
            ev = {"ev": "need", "id": cid, "at": now(), "need": text, "terms": terms, "roles": roles, "kind_wanted": kind, "targets": targets,
                  "source": {"type": STORED_SOURCE[source], "ref": note_id, "at": now()}, "evidence": [{"type": "noticed", "ref": note_id}] + stated}
            made = append(project, [ev], check=lambda caps: cid not in caps)
        _point("need-appended")
        c = fold(project)[cid]
        if made or not audit_has("capability-need", cid):
            PE.audit("capability-need", "%s project=%s roles=%s source=%s" % (cid, project, ",".join(c["roles"]), c["source"].get("type")))
    else:
        cid, recovered = need_in_words(project, answers, text, roles, kind, terms, source, stated)
        if recovered:
            say("capability %s: open, recorded already; the audit line a stopped call left out is written now" % cid)
            if JSON_OUT:
                emit_doc(transition("need", project, cid, False, audit_completed=True))
            return 0
        made = True
    _point("need-audited")
    resolved = False
    if note and N.fold(N.read_events()).get(note_id, {}).get("disposition") == "open":
        N.append({"kind": "noticed_disposition", "id": note_id, "ts": N.now(), "disposition": "followup", "why": None})
        resolved = True
    worded = False
    if note and text and not made and not c["need"]:
        # the lead's words for a capability made from the note without them: recorded once, while it is open or decided
        worded = append(project, [{"ev": "need-text", "id": cid, "at": now(), "need": text}],
                        check=lambda caps: cid in caps and not caps[cid]["need"] and caps[cid]["state"] in ("open", "decided"))
        if worded:
            PE.audit("capability-need", "%s project=%s need=lead" % (cid, project))
    c = fold(project)[cid]
    if made or resolved:
        say("capability %s recorded for project %s: %s%s" % (cid, project, c["state"], "; note %s resolved (followup)" % note_id if note and resolved else ""))
    if worded:
        say("capability %s: the need in the lead's words is recorded" % cid)
    if not (made or resolved or worded):
        say("capability %s is recorded already (%s); nothing was changed" % (cid, c["state"]))
    hint = None
    if note and not c["need"]:
        hint = ("the need has no words of the lead yet: note %s is evidence only, and a brief needs them: qargi capability need \"TEXT\" --from-noticed %s "
                "--project %s" % (note_id, note_id, project))
        say(hint)
    step = "qargi capability interpret %s --project %s" % (cid, project) if made or resolved or worded else None
    if step:
        say("next: " + step)
    if JSON_OUT:
        disp = N.fold(N.read_events()).get(note_id, {}).get("disposition") if note else None
        emit_doc(transition("need", project, cid, bool(made or worded), note={"id": note_id, "disposition": disp, "resolved": resolved} if note else None,
                            next_step=step, notes=[hint] if hint else []))
    return 0


def cmd_list(pos, opts, multi):
    project, _ = project_of(opts, "list")
    caps = list(fold(project).values())
    if "--json" in opts:
        rows = [{"id": c["id"], "state": c["state"], "need": c["need"], "kind_wanted": c["kind_wanted"], "action": (c["decision"] or {}).get("action")} for c in caps]
        print(json.dumps({"schema": 1, "kind": "qargi-capability-list", "project": project, "capabilities": rows}, indent=2))
        return 0
    for c in caps:
        print("%s  %-10s %-10s %s" % (c["id"], c["state"], (c["decision"] or {}).get("action") or "-", vis(c["need"])[:100]))
    if not caps:
        print("no capabilities for project %s" % project)
    return 0


def cmd_show(pos, opts, multi):
    project, _ = project_of(opts, "show")
    emit(find(project, pos[0], "show"), "--json" in opts)
    return 0


def interpreted_research(named_online):
    """(research, note) of an interpretation: the newest stored research report (qargi discover research ID --online) of the one online
    candidate named with --candidate, as {report, candidate}; None with a note when there is no such report, or more than one online
    candidate is named (which one the report is for is then not said). Nothing is fetched: reports are read from STATE/research."""
    if not named_online:
        return None, None
    if len(named_online) > 1:
        return None, "no research report goes with the capability: name one online candidate with --candidate to have its report recorded"
    e = named_online[0]
    try:
        doc = D.R.latest_report(e["source"], e["name"])
    except (OSError, D.RF.StateError) as x:
        fail("cannot read the research reports: %s; nothing was changed" % vis(x))
    if not doc:
        return None, ("there is no stored research report of %s: qargi discover research %s --online makes one; interpret again with "
                      "--candidate %s to record it" % (vis(e["id"]), vis(e["id"]), vis(e["id"])))
    return {"report": doc["digest"], "candidate": e["id"]}, None


def cmd_interpret(pos, opts, multi, transport=None):
    project, answers = project_of(opts, "interpret")
    c = find(project, pos[0], "interpret")
    need_state(c, "interpret")
    online = "--online" in opts
    terms = parse_terms(opts["--terms"]) if "--terms" in opts else c["terms"]
    targets, roles = c["targets"], c["roles"]
    named = multi.get("--candidate", [])
    budget = D.RF.Budget() if online else None      # one operation: every candidate lookup and the terms search share its requests, bytes and seconds
    notes, pools = [], {k: [] for k in CLASSES}
    external, named_online = [], []
    for ref in named:        # a directory (a path that starts with / ./ ../ or ~), an https URL, or an ID of the catalog, the library or a source
        if ref.startswith(("/", "./", "../", "~")):
            if not os.path.isdir(os.path.expanduser(ref)):
                fail("%s is not a directory" % vis(ref), 2)
            external.append(os.path.expanduser(ref))
        elif re.match(r"https?://", ref):
            external.append(ref)
        else:
            e = D.find_entry(ref, "capability interpret", online, False, transport, budget)
            if e is None:
                fail("no entry '%s' (a candidate is an ID that qargi discover search shows, an https URL or a directory)" % vis(ref), 2)
            pools[class_of(e)].append(e)
            if e.get("online"):
                named_online.append(e)
    words = terms or need_words(c["need"])      # the terms the owner typed, else the words of the need (matched here only)
    base = [e for e in D.load_catalog() + D.library_entries() if not c["kind_wanted"] or e["kind"] == c["kind_wanted"]]
    for e in scored(base, words):
        pools[class_of(e)].append(e)
    if online:
        if terms:
            found, notes = registry_entries(terms, transport, budget)
            pools["registry"] += [e for e in found if not c["kind_wanted"] or e["kind"] == c["kind_wanted"]]
        else:
            notes.append("the registries were not asked: give --terms WORDS (the words sent are the terms, never the need)")
    cands, seen = [], set()
    for cls in CLASSES:
        if cls == "external":
            for ref in external:
                d = external_candidate(ref, project, targets, roles, c["kind_wanted"])
                if d["id"] not in seen:
                    seen.add(d["id"])
                    cands.append(d)
        elif cls == "author":
            cands.append(author_candidate(targets, roles, c["kind_wanted"]))
        else:
            for e in pools[cls][:PER_CLASS]:
                if e["id"] not in seen:
                    seen.add(e["id"])
                    cands.append(candidate_of(e, cls, project, answers, targets, roles))
    research, rnote = interpreted_research(named_online)
    if rnote:
        notes.append(rnote)
    ev = {"ev": "interpret", "id": c["id"], "at": now(), "candidates": cands, "research": research}
    if "--terms" in opts:
        ev["terms"] = terms
    append(project, [ev], check=state_is(c["id"], ("open",), "interpret", project))
    say("capability %s: %d candidate(s), in the order library, catalog, registry, external, author" % (c["id"], len(cands)))
    if c["kind_wanted"]:
        say("  (only %s entries of the library, the catalog and the registries)" % c["kind_wanted"])
    for d in cands:
        say(candidate_line(d))
    if research:
        say("research: report %s of %s goes with the capability: an import, update or discover install with --capability %s and no --research takes it"
            % (research["report"], vis(research["candidate"]), c["id"]))
    for n in notes:
        print("note: " + n, file=sys.stderr)
    step = "qargi capability decide %s --candidate ID --action ACTION --why \"...\" --project %s" % (c["id"], project)
    say("next: " + step)
    if JSON_OUT:
        emit_doc(transition("interpret", project, c["id"], True, next_step=step, notes=notes))
    return 0


def action_ok(action, d):
    """True when the action applies to the candidate: link to a library pack, install to a catalog or registry pack (a skill or an MCP
    server), import to a registry or external one, author to the author candidate, package and agent-tool to a catalog entry of that kind."""
    cls, kind = d["class"], d.get("kind")
    return {"link": cls == "library", "install": cls in ("catalog", "registry") and kind in ("skill", "mcp"),
            "import": cls in ("registry", "external"), "author": cls == "author",
            "package": cls == "catalog" and kind == "package", "agent-tool": cls == "catalog" and kind == "agent-tool"}.get(action, False)


def install_needs_online(d):
    """True when the install of candidate d is refused without --online (research-online-needed): a registry or skills index entry (its page is
    read, and a skill's import fetches its source), or a catalog skill whose source is a repository URL (the import fetches it)."""
    if d["class"] == "registry":
        return True
    entry = next((e for e in D.load_catalog() if e["id"] == d["id"]), None) if d["class"] == "catalog" else None
    return bool(entry) and D.remote_source(entry)


def cmd_decide(pos, opts, multi):
    project, _ = project_of(opts, "decide")
    c = find(project, pos[0], "decide")
    action = opts.get("--action")
    if action not in ACTIONS:
        usage("decide", "--action is one of: %s" % ", ".join(ACTIONS))
    why = clean(opts.get("--why", ""))
    if not why:
        usage("decide", "--why gives the reason in words")
    ident = opts.get("--candidate")
    d = c["decision"] or {}
    if (c["state"] in ("decided", "declined") and (action == "decline") != bool(ident) and (d.get("action"), d.get("candidate")) == (action, ident or None)
            and finish_audit(project, c["id"], "decide", "%s project=%s action=%s candidate=%s" % (c["id"], project, action, ident or "none"))):
        # the same decision, recorded by a call that stopped before its audit line: that line is written now, once
        say("capability %s: %s (%s%s) was recorded already; the audit line a stopped call left out is written now"
            % (c["id"], c["state"], action, " " + ident if ident else ""))
        if JSON_OUT:
            emit_doc(transition("decide", project, c["id"], False, audit_completed=True))
        return 0
    need_state(c, "decide")
    chosen = None
    if action == "decline":
        if ident:
            usage("decide", "--action decline takes no --candidate")
    else:
        if not ident:
            usage("decide", "--action %s needs --candidate ID" % action)
        chosen = next((d for d in c["candidates"] if d["id"] == ident), None)
        if chosen is None:
            fail("capability %s has no candidate %s (qargi capability show %s; interpret lists them)" % (c["id"], vis(ident), c["id"]), 2)
        if not action_ok(action, chosen):
            refuse("capability-action", [("verb", "capability decide"), ("cap", c["id"]), ("action", action), ("candidate_class", chosen["class"])], "decide")
    state = "declined" if action == "decline" else "decided"
    _point("decide-checked")
    t = new_txn()
    append(project, [{"ev": "decide", "id": c["id"], "at": now(), "state": state, "txn": t,
                      "decision": {"candidate": ident if chosen else None, "action": action, "why": why, "at": now()}}],
           check=state_is(c["id"], ("open",), "decide", project))
    _point("decide-appended")
    PE.audit("capability-decide", "%s project=%s action=%s candidate=%s txn %s" % (c["id"], project, action, ident or "none", t))
    say("capability %s: %s (%s%s); nothing was installed, linked or imported" % (c["id"], state, action, " " + ident if ident else ""))
    step = {"link": "qargi skill|tool link NAME --scope S --project %s --role R, then qargi capability close %s" % (project, c["id"]),
            "install": "qargi discover install %s --capability %s%s, then qargi capability close %s" % (
                ident, c["id"], " --online" if action == "install" and install_needs_online(chosen) else "", c["id"]),
            "import": "qargi skill|tool import SOURCE --compatible LIST --capability %s, link it, then qargi capability close %s" % (c["id"], c["id"]),
            "author": "qargi capability brief %s --name NAME --kind skill|tool" % c["id"],
            "package": "qargi discover install %s --project %s --role R, then qargi capability close %s" % (ident, project, c["id"]),
            "agent-tool": "qargi discover install %s --project %s --role R, then qargi capability close %s" % (ident, project, c["id"]),
            "decline": None}[action]
    say("next: %s" % (step or "nothing: the need is closed"))
    if JSON_OUT:
        emit_doc(transition("decide", project, c["id"], True, next_step=step))
    return 0


def cmd_brief(pos, opts, multi):
    project, answers = project_of(opts, "brief")
    c = find(project, pos[0], "brief")
    name, kind = opts.get("--name"), opts.get("--kind")
    if kind not in ("skill", "tool"):
        usage("brief", "--kind is skill or tool")
    if not name or len(name) > NAME_MAX or not NAME_RE.fullmatch(name):
        usage("brief", "--name is lower-case letters and digits in words joined by single hyphens, at most %d characters" % NAME_MAX)
    need_state(c, "brief", ("decided",))
    d = c["decision"]
    if d.get("action") != "author":
        chosen = next((x for x in c["candidates"] if isinstance(x, dict) and x.get("id") == d.get("candidate")), {})
        refuse("capability-action", [("verb", "capability brief"), ("cap", c["id"]), ("action", d.get("action", "decline")), ("candidate_class", chosen.get("class", "author"))], "brief")
    if "--scripts" in opts and kind != "skill":
        usage("brief", "--scripts goes with --kind skill (a tool pack is one JSON file)")
    if not c["need"]:
        note = c["source"].get("ref") or "NOTE"
        fail("capability %s has no need in the lead's words: note %s is evidence only, and the brief gives the member the lead's words. Write "
             "them with: qargi capability need \"TEXT\" --from-noticed %s --project %s; nothing was printed" % (c["id"], vis(note), vis(note), project), 2)
    role = "build" if "--scripts" in opts else "write"
    if kind == "skill":
        scope, done = ".qargi-drafts/skills/%s/**" % name, "qargi skill lint .qargi-drafts/skills/%s --name %s" % (name, name)
        what = "a skill named %s: .qargi-drafts/skills/%s/SKILL.md (front matter with name and description, then the body) and its companions" % (name, name)
    else:
        scope = ".qargi-drafts/tools/%s.tool.json,.qargi-drafts/tools/%s.tools-list.json" % (name, name)
        done = "qargi tool lint .qargi-drafts/tools/%s.tool.json --draft" % name
        what = ("a tool pack named %s: .qargi-drafts/tools/%s.tool.json (name, url, tools with every policy always_ask, no vault_ids, no write_ok) and "
                ".qargi-drafts/tools/%s.tools-list.json (the server's own tool listing)" % (name, name, name))
    task = ["Draft %s." % what, "The need, in the words of the lead: %s" % vis(c["need"]),
            "Write only under .qargi-drafts/. Do not import, link, seal or install anything: the lead takes the draft in from your returned patches."]
    scopes = scope.split(",")
    # every input `qargi local prepare` requires for a task block: the repository, the base, the scratch directory, the slug and, with the task file, its done check
    dispatch = ("qargi local prepare --repo REPO --base BASE --scratch SCRATCH --role %s --slug draft-%s --task-file TASKFILE --done '%s' %s"
                % (role, name, done, " ".join("--scope " + x for x in scopes)))
    agent = "qargi agent for %s --project %s" % (role, project)
    take_in = "qargi %s import --from-run RUN --path .qargi-drafts/%s --compatible LIST --capability %s" % (
        kind, ("skills/" + name) if kind == "skill" else "tools/%s.tool.json" % name, c["id"])
    if JSON_OUT:
        emit_doc({"schema": 1, "kind": "qargi-capability-brief", "project": project, "id": c["id"], "role": role, "pack_kind": kind, "name": name,
                  "need": c["need"], "task": task, "done": done, "scope": scopes, "dispatch": dispatch, "agent": agent, "take_in": take_in})
        return 0
    print("brief for capability %s (project %s): the task of a member that drafts the pack; nothing is dispatched" % (c["id"], project))
    print("ROLE: %s" % role)
    print("TASK:")
    for line in task:
        print("  " + line)
    print("DONE: %s" % done)
    print("SCOPE: %s" % scope)
    print("dispatch: " + dispatch)
    print("  (REPO the project's repository, BASE its code branch, SCRATCH a directory for the run, TASKFILE the file that holds the TASK above)")
    print("choose the member and model with: " + agent)
    print("take the draft in: " + take_in)
    return 0


# ---- closure ------------------------------------------------------------------------------------------------------------------

def audit_packs(cap):
    """[{kind, name}] of the packs an import or update recorded with --capability CAP: the audit line of the library's transaction holds the
    capability id in a field of its own (capability) and the pack's name in another (pack), matched exactly; the free text of its detail,
    which holds a source path, is never searched."""
    out = []
    try:
        with open(os.path.join(P.state(), "audit.log"), "rb") as f:
            for line in f:
                if cap.encode() not in line:
                    continue
                try:
                    j = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError, RecursionError):
                    continue
                m = re.fullmatch(r"(skill|tool)-(?:import|update)", j.get("verb", "")) if isinstance(j, dict) and isinstance(j.get("verb"), str) else None
                if m and j.get("capability") == cap and isinstance(j.get("pack"), str) and NAME_RE.fullmatch(j["pack"]):
                    p = {"kind": m.group(1), "name": j["pack"]}
                    if p not in out:
                        out.append(p)
    except OSError:
        pass
    return out


RECORD_MAX = 1 << 20                 # a pack record is read up to this size


def record_packs(cap):
    """[{kind, name}] of the packs of the library whose record carries the capability id in its field capability (the ids an import or update
    with --capability recorded, lib/packs_txn.py capabilities_with): the link outlives the audit line that also names it. A record is read
    without following a link, a regular file of this user up to RECORD_MAX; one that does not read is passed over."""
    out = []
    base = os.path.join(D.CONF, "packs")
    for kind, sub in (("skill", "skills"), ("tool", "tools")):
        try:
            names = sorted(os.listdir(os.path.join(base, sub)))
        except OSError:
            continue
        for n in names:
            name = n if kind == "skill" else n[:-len(".pack.json")] if n.endswith(".pack.json") else None
            if not name or not NAME_RE.fullmatch(name):
                continue
            rec = os.path.join(base, sub, n, ".pack.json") if kind == "skill" else os.path.join(base, sub, n)
            try:
                fd = os.open(rec, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            except OSError:
                continue
            try:
                st = os.fstat(fd)
                data = os.read(fd, RECORD_MAX + 1) if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() else b""
            except OSError:
                data = b""
            finally:
                os.close(fd)
            try:
                doc = json.loads(data.decode("utf-8")) if 0 < len(data) <= RECORD_MAX else None
            except (ValueError, UnicodeDecodeError, RecursionError):
                doc = None
            caps = doc.get("capability") if isinstance(doc, dict) else None
            if isinstance(caps, list) and cap in caps:
                out.append({"kind": kind, "name": name})
    return out


def packs_of(c):
    """The packs a closure looks at: the one of the decided candidate, those an import or update with --capability CAP recorded in the audit
    log, and those whose record carries CAP (record_packs)."""
    d = c["decision"] or {}
    chosen = next((x for x in c["candidates"] if x["id"] == d.get("candidate")), None) or {}
    out = [chosen["pack"]] if isinstance(chosen.get("pack"), dict) else []
    for p in audit_packs(c["id"]) + record_packs(c["id"]):
        if p not in out:
            out.append(p)
    return out


def delivery(project, role, runtime, surface, pack, approved):
    """yes, no or unknown: whether a record of what the role gets on the runtime names the pack at the approved hash. The records: on the local
    surface the render manifest of the runtime for the project, and for a skill the newest member-skill snapshot of a run prepared for the role on
    the runtime (lib/member_skills.py snapshot_approval); on the cloud surface the last apply record of the role's cloud instance
    (apply_delivery). yes when one names it at that hash; else no when one names another hash or leaves the pack out; no record at all is
    unknown."""
    if surface == "cloud":
        return apply_delivery(project, role, pack, approved)
    if surface != "local" or not re.fullmatch(r"[a-z][a-z0-9-]*", runtime):
        return "unknown"
    seen = [render_delivery(project, role, runtime, pack, approved)]
    if pack["kind"] == "skill":
        import member_skills as MS
        got = MS.snapshot_approval(project, role, runtime, pack["name"])
        seen.append("unknown" if got is None else "yes" if approved and got == approved else "no")
    return "yes" if "yes" in seen else "no" if "no" in seen else "unknown"


def registered_target(inst):
    """(deployment id, agent id, pinned version) of the cloud instance registered now under the name inst (the registry of instances,
    CONF/instances.json), or None when there is none there, it is not a cloud instance, or one of the three is missing."""
    reg = D.jload(os.path.join(D.CONF, "instances.json"), {})
    e = reg.get(inst) if isinstance(reg, dict) else None
    if not isinstance(e, dict) or e.get("location") != "cloud" or not isinstance(e.get("agent"), dict):
        return None
    dep, agent, version = e.get("deployment_id"), e["agent"].get("id"), e["agent"].get("version_pinned")
    if not (isinstance(dep, str) and dep and isinstance(agent, str) and agent) or version is None or isinstance(version, bool):
        return None
    return dep, agent, version


def apply_delivery(project, role, pack, approved):
    """yes, no or unknown by the last apply record of the cloud instance PROJECT-ROLE (STATE/packs/applied/PROJECT-ROLE.json, which qargi packs
    apply INSTANCE writes once the agent took the packs: the project, the role, the deployment, the agent and the version the deployment was
    read back to pin, and each pack with the approved hash it was rendered from): the pack at the approved hash is yes; another hash, or the
    pack not named, is no. The record speaks for the instance registered NOW under that name only (registered_target): another deployment,
    agent or version there (an instance removed and registered again, an apply that did not finish) is unknown, as are no record and one of
    another project or role."""
    inst = "%s-%s" % (project, role)
    if not re.fullmatch(r"[a-z][a-z0-9]*-[a-z][a-z0-9-]*", inst):
        return "unknown"
    try:
        m = json.loads(read_bytes(os.path.join(P.state(), "packs", "applied", inst + ".json")).decode("utf-8") or "null")
    except (ValueError, UnicodeDecodeError, RecursionError):
        return "unknown"
    if not isinstance(m, dict) or m.get("project") != project or m.get("role") != role or not isinstance(m.get("packs"), list):
        return "unknown"
    target = registered_target(inst)
    if target is None or isinstance(m.get("version"), bool) or (m.get("deployment"), m.get("agent"), m.get("version")) != target:
        return "unknown"
    for p in m["packs"]:
        if isinstance(p, dict) and p.get("kind") == pack["kind"] and p.get("name") == pack["name"]:
            return "yes" if approved and p.get("sha256") == approved else "no"
    return "no"


def render_delivery(project, role, runtime, pack, approved):
    """yes, no or unknown by the render manifest of the runtime for the project: the pack at the approved hash for the role; another hash, or
    the pack not named for the role, is no; no manifest is unknown."""
    path = os.path.join(P.state(), "render", project, runtime, "MANIFEST.json")
    try:
        m = json.loads(read_bytes(path).decode("utf-8") or "null")
    except (ValueError, UnicodeDecodeError, RecursionError):
        return "unknown"
    if not isinstance(m, dict) or not isinstance(m.get("packs"), list):
        return "unknown"
    for p in m["packs"]:
        if isinstance(p, dict) and p.get("kind") == pack["kind"] and p.get("name") == pack["name"]:
            return "yes" if approved and p.get("sha256") == approved and role in (p.get("roles") or []) else "no"
    return "no"


def pack_state(pack):
    """(exists, approved hash or "", declared providers or None) of the library pack."""
    p = PC.item_path(os.path.join(D.CONF, "packs"), pack["kind"], pack["name"])
    if not os.path.exists(p):
        return False, "", None
    want = PC.approved_of(p)
    matching = bool(want) and PC.content_hash(p) == want
    declared = None
    try:
        v = json.loads(PC.compat_of(p) or "null")
        declared = v if isinstance(v, list) else None
    except (ValueError, RecursionError):
        pass
    return True, want if matching else "", declared


def closure_of(c, project, answers):
    d = c["decision"] or {}
    chosen = next((x for x in c["candidates"] if x["id"] == d.get("candidate")), None) or {}
    action, rows = d.get("action"), []
    packs = [] if action in ("package", "agent-tool") else packs_of(c)
    states = {"%s:%s" % (p["kind"], p["name"]): pack_state(p) for p in packs}
    for t in c["targets"]:
        role, rt, surface = t["role"], t["runtime"], t["surface"]
        if action == "package":
            have = set(((answers.get("roles") or {}).get(role) or {}).get("apt") or [])
            linked = bool(chosen.get("packages")) and all(x in have for x in chosen["packages"])
            eligible, delivered = None, "unknown"
        elif action == "agent-tool":
            linked = bool(chosen.get("tool")) and bool(D.already_has({"kind": "agent-tool", "install": {"tool": chosen["tool"]}, "name": chosen["tool"]}, project, role))
            eligible, delivered = None, "yes" if linked else "no"
        else:
            reach = links_reaching(project, role)
            linked = bool(packs) and all("%s:%s" % (p["kind"], p["name"]) in reach for p in packs)
            eligible = bool(packs)
            deliv = []
            for p in packs:
                exists, approved, declared = states["%s:%s" % (p["kind"], p["name"])]
                ok = exists and bool(approved)
                if ok and declared is not None:
                    try:
                        ok = C.evaluate(declared, answers, project, [surface], runtime=rt)[0]
                    except (ValueError, provider.ProviderError):
                        ok = False
                elif ok:
                    ok = False                      # a pack that declares no providers is not usable anywhere
                eligible = eligible and ok
                deliv.append(delivery(project, role, rt, surface, p, approved))
            delivered = "unknown" if not deliv or "unknown" in deliv else "no" if "no" in deliv else "yes"
        rows.append({"role": role, "runtime": rt, "surface": surface, "linked": linked, "eligible": eligible, "delivered": delivered})
    return rows


def cmd_close(pos, opts, multi):
    project, answers = project_of(opts, "close")
    c = find(project, pos[0], "close")
    if c["state"] == "satisfied" and finish_audit(project, c["id"], "close", "%s project=%s targets=%d" % (c["id"], project, len(c["closure"]))):
        # the closure recorded by a call that stopped before its audit line: that line is written now, once
        say("capability %s: satisfied already; the audit line a stopped call left out is written now" % c["id"])
        if JSON_OUT:
            emit_doc(transition("close", project, c["id"], False, audit_completed=True))
        return 0
    need_state(c, "close", ("decided",))
    rows = closure_of(c, project, answers)
    say("capability %s: closure" % c["id"])
    for r in rows:
        say("  " + closure_line(r))
    for r in rows:
        for fact in ("linked", "eligible"):
            if r[fact] is False:
                refuse("capability-not-met", [("verb", "capability close"), ("cap", c["id"]), ("role", r["role"]), ("runtime", r["runtime"]), ("fact", fact)], "close")
    t = new_txn()
    append(project, [{"ev": "close", "id": c["id"], "at": now(), "txn": t, "closure": rows}], check=state_is(c["id"], ("decided",), "close", project))
    _point("close-appended")
    PE.audit("capability-close", "%s project=%s targets=%d txn %s" % (c["id"], project, len(rows), t))
    say("capability %s: satisfied (delivery is reported, it does not gate)" % c["id"])
    if JSON_OUT:
        emit_doc(transition("close", project, c["id"], True))
    return 0


# ---- supersession -------------------------------------------------------------------------------------------------------------

def cmd_supersede(pos, opts, multi):
    """The capability is superseded by another of the project, which takes its place: from open or decided, once; the other must be there and
    not superseded itself (so no chain of supersessions comes back to where it started). Changes only the record and writes the audit line
    capability-supersede with the transition id; a call stopped between the two is finished by the same call again."""
    project, _ = project_of(opts, "supersede")
    c = find(project, pos[0], "supersede")
    by = opts.get("--by")
    if not by:
        usage("supersede", "--by names the capability that takes its place")
    why = clean(opts.get("--why", ""))
    if not why:
        usage("supersede", "--why gives the reason in words")
    if by == c["id"]:
        usage("supersede", "a capability is not superseded by itself")
    other = find(project, by, "supersede")
    x = c.get("superseded") or {}
    if (c["state"] == "superseded" and x.get("by") == by
            and finish_audit(project, c["id"], "supersede", "%s project=%s by=%s" % (c["id"], project, by))):
        # the same supersession, recorded by a call that stopped before its audit line: that line is written now, once
        say("capability %s: superseded by %s was recorded already; the audit line a stopped call left out is written now" % (c["id"], by))
        if JSON_OUT:
            emit_doc(transition("supersede", project, c["id"], False, audit_completed=True))
        return 0
    need_state(c, "supersede", ("open", "decided"))
    if other["state"] == "superseded":
        refuse("capability-state", [("verb", "capability supersede"), ("cap", by), ("state", "superseded")], "supersede")

    def check(caps):
        state_is(c["id"], ("open", "decided"), "supersede", project)(caps)
        if by not in caps:
            refuse("capability-unknown", [("verb", "capability supersede"), ("cap", by), ("project", project)], "supersede")
        if caps[by]["state"] == "superseded":
            refuse("capability-state", [("verb", "capability supersede"), ("cap", by), ("state", "superseded")], "supersede")
        return True
    _point("supersede-checked")
    t = new_txn()
    append(project, [{"ev": "supersede", "id": c["id"], "at": now(), "state": "superseded", "txn": t, "by": by, "why": why}], check=check)
    _point("supersede-appended")
    PE.audit("capability-supersede", "%s project=%s by=%s txn %s" % (c["id"], project, by, t))
    step = "qargi capability show %s --project %s" % (by, project)
    say("capability %s: superseded by %s; nothing was installed, linked or removed" % (c["id"], by))
    say("next: " + step)
    if JSON_OUT:
        emit_doc(transition("supersede", project, c["id"], True, next_step=step))
    return 0


# ---- the command line ---------------------------------------------------------------------------------------------------------

def parse(verb, args):
    """(positional words, {option: value}, {option: [values]}) of the arguments of a verb; a usage error (exit 2) for what it does not take."""
    spec = SPEC[verb]
    pos, opts, multi, i = [], {}, {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("--") and "=" in a:
            a, val = a.split("=", 1)
            args = args[:i] + [a, val] + args[i + 1:]
        if a in spec["flags"]:
            opts[a] = True
            i += 1
        elif a in spec["valued"]:
            if i + 1 >= len(args):
                usage(verb, "%s needs a value" % a)
            if a in spec["multi"]:
                multi.setdefault(a, []).append(args[i + 1])
            elif a in opts:
                usage(verb, "%s is given twice" % a)
            opts[a] = args[i + 1]
            i += 2
        elif a.startswith("-") and a != "-":
            usage(verb, "unknown option %s (qargi help capability %s)" % (vis(a), verb))
        else:
            pos.append(a)
            i += 1
    lo, hi = spec["pos"]
    if not lo <= len(pos) <= hi:
        usage(verb)
    return pos, opts, multi


def main(argv, transport=None):
    """The command line. transport is for code that runs it in process (the tests); the command line takes none."""
    if not argv or argv[0] not in SPEC:
        print("usage: capability.py need|list|show|interpret|decide|brief|close|supersede ... (qargi help capability)", file=sys.stderr)
        return 2
    verb, rest = argv[0], argv[1:]
    if verb in LEAD_VERBS or any(a == "--online" or a.startswith("--online=") for a in rest):
        try:
            PO.require_lead()                  # a member's run: refused before anything is read, written or requested
        except PO.Refused as e:
            return refusal.refuse("member-lead-verb", e.pairs, verb="capability " + verb)
    pos, opts, multi = parse(verb, rest)
    JSON_OUT[:] = [True] if "--json" in opts and verb not in ("list", "show") else []
    try:
        if verb == "interpret":
            return cmd_interpret(pos, opts, multi, transport)
        return {"need": cmd_need, "list": cmd_list, "show": cmd_show, "decide": cmd_decide, "brief": cmd_brief, "close": cmd_close,
                "supersede": cmd_supersede}[verb](pos, opts, multi)
    except D.RF.StateError as e:
        print("qargi: capability %s: %s; nothing was read, written or removed through it" % (verb, e), file=sys.stderr)
        return 1
    except PO.Refused as e:                    # a rule the grant or the fetcher refused before a page
        return D.refuse(e.code, e.pairs)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

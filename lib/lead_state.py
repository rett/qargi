#!/usr/bin/env python3
"""The lead's state as a bundle that a new seat imports: qargi lead state export|import and qargi lead migrate-check.

  lead_state.py export --state S --conf C --project P --repo R --out DIR [--json]
  lead_state.py import --state S --conf C DIR [--repo R] [--json]
  lead_state.py migrate-check --state S --conf C --project P [--json]

export writes the bundle qargi.lead-state/1 into DIR, which must be new or empty and lie outside every repository and the qargi
directories (the rule of marshal handoff --write). It is read only otherwise and may be repeated: it changes no record, ref, state
file or audit line. The bundle:

  manifest.json         the document of the kind qargi-lead-state (lib/kinds/qargi-lead-state.json), written last: the project and
                        its root commit, the source instance id and lead id, the tool version, one entry per file {path, sha256,
                        bytes, class, root, rel}, the refs of repo.bundle, the digest and length of the audit log, what is never
                        copied and what was left out, and `steps`, the steps of an import in order (none done in an export)
  handoff.json/.md      the note of marshal handoff, its paths stated against the roots, the host and the user taken out
  config/               the project's answers (their paths stated against the roots) and the pack and provider libraries
  records/              the marshal's local records, signers and accepted marks, the cut, intent and receipt records of the
                        releases, the history of the whole-suite runs and the ledger of qargi gate: facts, copied byte for byte
  memory/               the directory memory tiers of the answers that lie below QARGI_HOME/memory
  repo.bundle           a git bundle of every local branch (and pending release ref) that the remote-tracking refs do not hold

Every path in the bundle is relative to one of three named roots, QARGI_HOME, REPO and WORK: a file's `rel` is below the root it
names (`config/` and `state/` below QARGI_HOME resolve through QARGI_CONF and QARGI_STATE as every verb resolves them), and the
answers say ${REPO}, ${WORK} and ${QARGI_HOME} where they named those places. An answer that names an absolute path outside the
three roots is refused (lead-state-unportable). Never copied (table (iii) of the delegation design; lead-seat R101): the instance
id, the keys and tokens of state/credentials/ and config/credentials/, plans and tokens, grants and their ledger, the audit log (its
digest and length only), the handoff stamp, the env state and the runs.

import verifies, before it writes anything, the manifest against its kind, the project's root commit in the repository it imports
into, every file of the bundle (listed, a regular file, never a link, its length and sha256) and every target (inside the place its
class allows, no link on the way). Then it runs the steps in order and records each completed step in its own record,
$STATE/lead-state/import-<digest>.json (the manifest with the steps marked), so an interrupted import continues where it stopped
and never redoes a step. A file is written only where none is, an identical one is left, and a different one is refused naming
its path (lead-state-conflict); an append-only log that the bundle's extends is extended. repo.bundle is verified (git bundle
verify), its heads compared with the manifest and fetched by exact refs into a namespace of its own with hooks off, no checkout,
no filter, no submodule and only the file transport; then each ref is created, or moved forward when no work tree has it checked
out. Nothing of the bundle is executed, and no configuration, attribute, hook or alternate is taken from it. It ends with the
report of what the new session believes and the check of qargi-session.

migrate-check exits 1 while something would be lost by a move (an open or unverified run, a merge in conflict, a whole-suite run in
progress, a release prepared, signed or past an attempted push), 0 otherwise.

Exit status: 0 done, 1 refused or failed (a refusal prints the contract line of lib/refusals.json), 2 usage, 70 a defect.
Run through lib/lead.sh; python3 -I, standard library only."""
import argparse, fcntl, hashlib, importlib.util, json, os, re, socket, stat, subprocess, sys, time, pwd

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import paths as PA  # noqa: E402
import jsonkind as J  # noqa: E402
import refusal  # noqa: E402

KIND = "qargi-lead-state"
SCHEMA = 1
FORMAT = "qargi.lead-state/1"
ROOTS = ("QARGI_HOME", "REPO", "WORK")
# The steps of an import, in order, with the rule each applies to what is already there. A file entry's class is the step that writes it.
STEPS = (("repo", "fast-forward"), ("answers", "create"), ("library", "create"), ("marshal", "create"), ("records", "create"),
         ("release", "create"), ("checks", "extend"), ("memory", "create"), ("handoff", "report"))
STEP_NAMES = tuple(s for s, _ in STEPS)
RULE = dict(STEPS)
PROJECT_RE = re.compile(r"^[a-z][a-z0-9]{0,23}$")
ID_RE = re.compile(r"^[A-Za-z0-9._@:+-]{1,128}$")
FILE_MAX = 64 * 1024 * 1024          # a file larger than this is left out (and refused on import)
MANIFEST_MAX = 16 * 1024 * 1024
ENTRIES_MAX = 50000
SKIP_SUFFIX = (".lock", ".tmp", ".run")      # lock files, temporary files and the run lock of an intent record are no state
NEVER = (
    ("the instance id (state/marshal/instance.json)", "bound to the machine and the user, so a copy reads moved; the new seat makes its own"),
    ("keys and tokens (config/credentials/, state/credentials/)", "a managed lead holds no push key and no hosting token (lead-seat R101): the new seat makes new keys, its signers line is an owner act and a grant is issued again"),
    ("plans and tokens (state/plans/)", "a plan token never carries over"),
    ("grants and their use ledger (state/grants/)", "bound to the instance and the key; the ledger stays for the owner's review"),
    ("the audit log (state/audit.log)", "it stays with the instance; the manifest holds its sha256 and length"),
    ("the handoff stamp and the env state (state/handoff/, state/env/)", "regenerated by the new seat; the conversation does not transfer"),
    ("the runs (their directories and the registry state/local-runs.jsonl)", "finished or verified before the move (qargi lead migrate-check)"),
)
GIT_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never", "-c", "protocol.file.allow=always",
            "-c", "submodule.recurse=false", "-c", "fetch.recurseSubmodules=false", "-c", "transfer.fsckObjects=true",
            "-c", "gc.auto=0", "-c", "maintenance.auto=false", '--no-replace-objects']
GIT_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
            "GIT_COMMON_DIR", "GIT_REPLACE_REF_BASE", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_EXTERNAL_DIFF", "GIT_SSH", "GIT_SSH_COMMAND")


class Fail(Exception):
    """A plain failure: one sentence, exit 1."""


class Refused(Exception):
    """A refusal of the catalogue, already printed: its exit status."""
    def __init__(self, rc):
        super().__init__(rc)
        self.rc = rc


class Defect(Exception):
    """qargi is wrong: exit 70."""


# ---- small helpers ---------------------------------------------------------------------------------------------------

def clean(s):
    return re.sub(r"[\x00-\x1f\x7f]", "", s) if isinstance(s, str) else ""


def iso(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def tool_version():
    try:
        with open(os.path.join(os.path.dirname(HERE), "VERSION")) as f:
            v = f.read().strip()
        return v if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", v) else "0.0.0"
    except OSError:
        return "0.0.0"


def below(path, top):
    return bool(top) and (path == top or path.startswith(top.rstrip("/") + "/"))


def git_env():
    env = {k: v for k, v in os.environ.items() if k not in GIT_DROP}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1")
    return env


def git(repo, *args, check=False, binary=False):
    """git -C repo with hooks off and the safe settings -> stdout (text, stripped of nothing) or None when it failed (check: raise Fail)."""
    try:
        r = subprocess.run(["git"] + GIT_SAFE + ["-C", repo] + list(args), capture_output=True, stdin=subprocess.DEVNULL, env=git_env(), timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        if check:
            raise Fail("git %s failed: %s" % (args[0], e))
        return None
    if r.returncode != 0:
        if check:
            raise Fail("git %s failed: %s" % (args[0], clean(r.stderr.decode(errors="replace").strip().splitlines()[-1] if r.stderr.strip() else "exit %d" % r.returncode)))
        return None
    return r.stdout if binary else r.stdout.decode(errors="replace")


def refuse(code, pairs, verb, project=None):
    """Print the refusal CODE (lib/refusals.json) and raise Refused with its exit status. A literal refusal.refuse("CODE", ...) for each code (the catalogue's lint reads them)."""
    kw = {"verb": verb, "project": project}
    if code == "lead-state-member-run":
        raise Refused(refusal.refuse("lead-state-member-run", pairs, **kw))
    elif code == "lead-state-out-invalid":
        raise Refused(refusal.refuse("lead-state-out-invalid", pairs, **kw))
    elif code == "lead-state-unportable":
        raise Refused(refusal.refuse("lead-state-unportable", pairs, **kw))
    elif code == "lead-state-manifest-invalid":
        raise Refused(refusal.refuse("lead-state-manifest-invalid", pairs, **kw))
    elif code == "lead-state-project-mismatch":
        raise Refused(refusal.refuse("lead-state-project-mismatch", pairs, **kw))
    elif code == "lead-state-digest-mismatch":
        raise Refused(refusal.refuse("lead-state-digest-mismatch", pairs, **kw))
    elif code == "lead-state-entry-refused":
        raise Refused(refusal.refuse("lead-state-entry-refused", pairs, **kw))
    elif code == "lead-state-conflict":
        raise Refused(refusal.refuse("lead-state-conflict", pairs, **kw))
    elif code == "lead-state-bundle-invalid":
        raise Refused(refusal.refuse("lead-state-bundle-invalid", pairs, **kw))
    raise Defect("the refusal code %s is not one of this verb" % code)


def answers_of(conf, project):
    p = os.path.join(conf, "projects", project + ".json")
    try:
        with open(p) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def repo_of(answers):
    r = (answers.get("repo") or {}).get("path") if isinstance(answers.get("repo"), dict) else ""
    return os.path.abspath(os.path.expanduser(r)) if isinstance(r, str) and r else ""


def toplevel(path):
    out = git(path, "rev-parse", '--show-toplevel')
    return out.strip() if out and out.strip() else ""


def common_dir(path):
    out = git(path, "rev-parse", '--path-format=absolute', '--git-common-dir')
    return os.path.realpath(out.strip()) if out and out.strip() else ""


def work_of(repo):
    """The top of the work tree the call runs in when it belongs to the repository, else the repository."""
    try:
        top = toplevel(os.getcwd())
    except OSError:
        top = ""
    if top and repo and common_dir(top) and common_dir(top) == common_dir(repo):
        return top
    return repo


def in_member_run(*where):
    spec = importlib.util.spec_from_file_location("marshal_refs", os.path.join(HERE, "marshal_refs.py"))
    R = sys.modules.get("marshal_refs")
    if R is None:
        R = importlib.util.module_from_spec(spec)
        sys.modules["marshal_refs"] = R
        spec.loader.exec_module(R)
    return any(R.in_member_run(w) for w in (None, os.environ.get("PWD") or None) + tuple(w for w in where if w))


def root_commit(repo, answers):
    """The root commit of the project: the first, in sort order, of the parentless commits of its first long-lived branch, else of HEAD."""
    ll = (answers.get("repo") or {}).get("long_lived") if isinstance(answers.get("repo"), dict) else None
    tips = ["refs/heads/" + ll[0]] if isinstance(ll, list) and ll and isinstance(ll[0], str) else []
    for tip in tips + ["HEAD"]:
        out = git(repo, "rev-list", '--max-parents=0', tip)
        roots = sorted(out.split()) if out else []
        if roots:
            return roots[0]
    return None


def kind_findings(text):
    try:
        return J.validate(J.registry_path(KIND), text)
    except J.RegistryError as e:
        raise Defect("the kind %s cannot be checked: %s" % (KIND, e))


def doc_text(doc):
    return json.dumps(doc, indent=1, sort_keys=False, ensure_ascii=False) + "\n"


def checked(doc):
    text = doc_text(doc)
    found = kind_findings(text)
    if found:
        raise Defect("the document of %s breaks its registry file at %s %s: %s" % (KIND, found[0][0], found[0][1], found[0].message))
    return text


# ---- the roots and the portable form of a path -----------------------------------------------------------------------

class Roots:
    """QARGI_HOME (with the configuration and state directories, which QARGI_CONF and QARGI_STATE may move), REPO and WORK of this side."""
    def __init__(self, conf, state, repo, work):
        self.home = os.path.abspath(PA.root())
        self.conf, self.state = os.path.abspath(conf), os.path.abspath(state)
        self.repo, self.work = (os.path.abspath(repo) if repo else ""), (os.path.abspath(work) if work else "")

    def tokens(self):
        """[(a path of this machine, the placeholder that stands for it)], the longest path first; each path also in its real form."""
        pairs = [(self.conf, "${QARGI_HOME}/config"), (self.state, "${QARGI_HOME}/state"), (self.home, "${QARGI_HOME}")]
        if self.repo:
            pairs.append((self.repo, "${REPO}"))
        if self.work and self.work != self.repo:
            pairs.append((self.work, "${WORK}"))
        out = []
        for p, tok in pairs:
            for v in {p, os.path.realpath(p)}:
                if v and v != "/":
                    out.append((v.rstrip("/"), tok))
        return sorted(set(out), key=lambda x: -len(x[0]))

    def target(self, root, rel):
        """The absolute place of an entry on this side."""
        if root == "QARGI_HOME":
            if rel == "config" or rel.startswith("config/"):
                return os.path.join(self.conf, rel[len("config/"):]) if rel != "config" else self.conf
            if rel == "state" or rel.startswith("state/"):
                return os.path.join(self.state, rel[len("state/"):]) if rel != "state" else self.state
            return os.path.join(self.home, rel)
        if root == "REPO":
            return os.path.join(self.repo, rel) if rel else self.repo
        if root == "WORK":
            return os.path.join(self.work, rel) if rel else self.work
        raise Defect("unknown root %r" % root)

    def base_of(self, root, rel):
        """The directory below which the target of an entry must stay."""
        if root == "QARGI_HOME":
            if rel.startswith("config/"):
                return self.conf
            if rel.startswith("state/"):
                return self.state
            return self.home
        return self.repo if root == "REPO" else self.work


def boundary(p):
    return re.escape(p) + r"(?![A-Za-z0-9._~+-])"


def portable_text(s, tokens):
    for p, tok in tokens:
        s = re.sub(boundary(p), lambda _m, t=tok: t, s)
    return s


ABS_TOKEN = re.compile(r"(?:^|(?<=[\s='\"(,;]))/(?!/)[^\s'\"`),;]*")


def absolute_left(s):
    """The absolute paths left in s once the roots are placeholders."""
    return [m.group(0) for m in ABS_TOKEN.finditer(s) if len(m.group(0)) > 1]


def portable_json(obj, tokens, where, found):
    """obj with every root path of every string replaced by its placeholder; an absolute path that is left goes to found as (key path, path)."""
    if isinstance(obj, dict):
        return {k: portable_json(v, tokens, "%s.%s" % (where, k) if where else k, found) for k, v in obj.items()}
    if isinstance(obj, list):
        return [portable_json(v, tokens, "%s[%d]" % (where, i), found) for i, v in enumerate(obj)]
    if isinstance(obj, str):
        s = portable_text(obj, tokens)
        for p in absolute_left(s):
            found.append((where or "(top)", p))
        return s
    return obj


def expand_json(obj, roots):
    """The placeholders of an imported answer replaced by this side's roots."""
    if isinstance(obj, dict):
        return {k: expand_json(v, roots) for k, v in obj.items()}
    if isinstance(obj, list):
        return [expand_json(v, roots) for v in obj]
    if isinstance(obj, str) and "${" in obj:
        s = obj.replace("${QARGI_HOME}/config", roots.conf).replace("${QARGI_HOME}/state", roots.state).replace("${QARGI_HOME}", roots.home)
        return s.replace("${REPO}", roots.repo or "${REPO}").replace("${WORK}", roots.work or roots.repo or "${WORK}")
    return obj


def json_bytes(obj):
    return (json.dumps(obj, indent=2, ensure_ascii=False) + "\n").encode()


# ---- the entries: what goes into a bundle, where it comes from and where it goes ---------------------------------------

def bundle_path(cls, root, rel):
    """The path of an entry in the bundle, which follows from its class and target: config/... and memory/... as rel, records/... for rel state/..."""
    if cls == "repo":
        return "repo.bundle"
    if root != "QARGI_HOME":
        raise Defect("a file entry of class %s is below QARGI_HOME" % cls)
    if rel.startswith("state/"):
        return "records/" + rel[len("state/"):]
    return rel


def allowed(cls, root, rel, project):
    """True when the class may write rel below root: the closed list of places an import writes, so a bundle cannot name another."""
    if cls == "repo":
        return root == "REPO" and rel == ""
    if root != "QARGI_HOME" or not safe_rel(rel):
        return False
    P = re.escape(project)
    rules = {
        "answers": [r"config/projects/%s\.json" % P],
        "library": [r"config/packs/.+"],
        "marshal": [r"state/marshal/%s\.(signers|enabled)" % P, r"state/features/\.accepted-r2-%s\.json" % P],
        "records": [r"state/features/%s-[^/]+\.json" % P],
        "release": [r"state/release/%s-[^/]+" % P, r"state/finish-intent/%s-[^/]+\.json" % P],
        "checks": [r"state/history/%s\.jsonl" % P, r"state/check-records/check-record-1/.+"],
        "memory": [r"memory/.+"],
    }.get(cls, [])
    if not any(re.fullmatch(r, rel) for r in rules):
        return False
    parts = rel.split("/")
    if parts[0] in ("config", "state") and "credentials" in parts[1:2]:
        return False
    return not any(p.endswith(SKIP_SUFFIX) for p in parts[-1:])


def safe_rel(rel):
    """A relative path of plain components: no leading slash, no empty, `.` or `..` component, no control character, no backslash."""
    return (isinstance(rel, str) and 0 < len(rel) <= 4096 and not rel.startswith("/") and "\\" not in rel
            and not re.search(r"[\x00-\x1f\x7f]", rel) and all(p not in ("", ".", "..") for p in rel.split("/")))


class Export:
    def __init__(self, a):
        self.a = a
        self.verb = "lead state export"
        self.answers = answers_of(a.conf, a.project)
        if self.answers is None:
            raise Fail("no stored answers for %s: run /qargi-project first" % a.project)
        self.repo = a.repo or repo_of(self.answers)
        if not self.repo or not toplevel(self.repo):
            raise Fail("the repository of %s (%s) is not a git work tree on this host: nothing to export" % (a.project, self.repo or "no repo.path"))
        self.roots = Roots(a.conf, a.state, self.repo, work_of(self.repo))
        self.tokens = self.roots.tokens()
        self.entries = []        # [(cls, root, rel, bytes)]
        self.left = []           # [{what, why}]
        self.refs = []

    # -- collecting
    def left_out(self, what, why):
        self.left.append({"what": clean(what)[:300], "why": why})

    def read_file(self, path, shown):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError as e:
            if os.path.islink(path):
                self.left_out(shown, "a symbolic link: never copied")
            else:
                self.left_out(shown, "cannot be read (%s)" % (e.strerror or e))
            return None
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode):
                self.left_out(shown, "not a regular file")
                return None
            if st.st_size > FILE_MAX:
                self.left_out(shown, "larger than %d bytes" % FILE_MAX)
                return None
            return f.read(FILE_MAX + 1)

    def add(self, cls, rel, src, data=None):
        if not allowed(cls, "QARGI_HOME", rel, self.a.project):
            return
        if data is None:
            data = self.read_file(src, rel)
            if data is None:
                return
        self.entries.append((cls, "QARGI_HOME", rel, data))

    def add_tree(self, cls, top, rel_top, skip=None):
        """Every regular file below top (rel_top/...); a link (file or directory) and a special file are left out and named."""
        if os.path.islink(top):
            self.left_out(rel_top, "a symbolic link: never copied")
            return
        if not os.path.isdir(top):
            return
        for d, dirs, files in os.walk(top, followlinks=False):
            for n in sorted(dirs):
                if os.path.islink(os.path.join(d, n)):
                    self.left_out(os.path.join(rel_top, os.path.relpath(os.path.join(d, n), top)), "a symbolic link: never copied")
            dirs[:] = sorted(n for n in dirs if not os.path.islink(os.path.join(d, n)))
            for n in sorted(files):
                if n.endswith(SKIP_SUFFIX) or (skip and skip(n)):
                    continue
                p = os.path.join(d, n)
                self.add(cls, os.path.join(rel_top, os.path.relpath(p, top)), p)
                if len(self.entries) > ENTRIES_MAX:
                    raise Fail("more than %d files to export: the bundle is not made" % ENTRIES_MAX)

    def portable(self, cls, rel, src, verb_label):
        """A JSON file of configuration (the answers, the marshal switch) in its portable form; an absolute path outside the roots is refused."""
        data = self.read_file(src, rel)
        if data is None:
            return
        try:
            obj = json.loads(data)
        except ValueError:
            self.left_out(rel, "not JSON")
            return
        found = []
        obj = portable_json(obj, self.tokens, "", found)
        if found:
            key, path = found[0]
            refuse("lead-state-unportable", [("verb", self.verb), ("answer", clean(key)[:200] or "(top)"), ("path", clean(path)[:200])], self.verb, self.a.project)
        self.add(cls, rel, src, json_bytes(obj))

    def collect(self):
        P, conf, state = self.a.project, self.roots.conf, self.roots.state
        self.portable("answers", "config/projects/%s.json" % P, os.path.join(conf, "projects", P + ".json"), "answers")
        self.add_tree("library", os.path.join(conf, "packs"), "config/packs")
        signers = os.path.join(state, "marshal", P + ".signers")
        if os.path.lexists(signers):
            self.add("marshal", "state/marshal/%s.signers" % P, signers)
        switch = os.path.join(state, "marshal", P + ".enabled")
        if os.path.lexists(switch):
            self.portable("marshal", "state/marshal/%s.enabled" % P, switch, "switch")
        marks = os.path.join(state, "features", ".accepted-r2-%s.json" % P)
        if os.path.lexists(marks):
            self.add("marshal", "state/features/.accepted-r2-%s.json" % P, marks)
        feats = os.path.join(state, "features")
        for n in sorted(os.listdir(feats)) if os.path.isdir(feats) else []:
            if n.startswith(P + "-") and n.endswith(".json"):
                self.add("records", "state/features/" + n, os.path.join(feats, n))
        for sub in ("release", "finish-intent"):
            d = os.path.join(state, sub)
            for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
                if n.startswith(P + "-") and not n.endswith(SKIP_SUFFIX) and not n.startswith("."):
                    self.add("release", "state/%s/%s" % (sub, n), os.path.join(d, n))
        hist = os.path.join(state, "history", P + ".jsonl")
        if os.path.lexists(hist):
            self.add("checks", "state/history/%s.jsonl" % P, hist)
        ledger = os.environ.get("GATE_LEDGER")
        if ledger and os.path.abspath(ledger) != os.path.join(state, "check-records"):
            self.left_out("the ledger of qargi gate named by GATE_LEDGER", "outside the state directory: copy it with the ledger's own means")
        else:
            self.add_tree("checks", os.path.join(state, "check-records", "check-record-1"), "state/check-records/check-record-1")
        self.memory()
        self.audit = None
        audit = os.path.join(state, "audit.log")
        try:
            with open(audit, "rb") as f:
                b = f.read()
            self.audit = {"sha256": sha256_bytes(b), "bytes": len(b)}
        except OSError:
            pass

    def memory(self):
        """The directory tiers of the answers (project, shared, system) that lie below QARGI_HOME/memory, and the backlog file there."""
        import tiers
        base = os.path.join(self.roots.home, "memory")
        try:
            rows = tiers.resolve(self.answers, self.a.project)
        except Exception:                      # noqa: BLE001  (an answer the tiers module refuses is said, not fatal)
            rows = []
            self.left_out("the memory tiers", "the answers memory.tiers cannot be read")
        for t in rows:
            if t.get("kind") != "dir" or t.get("tier") == "repo":
                continue
            loc = t.get("location")
            if not isinstance(loc, str) or not loc:
                continue
            loc = os.path.abspath(os.path.expanduser(loc))
            if not below(loc, base):
                self.left_out("the %s memory tier" % t.get("tier"), "outside QARGI_HOME/memory: copy it with the store's own means")
                continue
            self.add_tree("memory", loc, os.path.relpath(loc, self.roots.home))
        bl = (self.answers.get("backlog") or {}).get("file") if isinstance(self.answers.get("backlog"), dict) else None
        if isinstance(bl, str) and bl:
            p = os.path.abspath(os.path.expanduser(bl))
            if below(p, base):
                self.add("memory", os.path.relpath(p, self.roots.home), p)
            elif not below(p, self.roots.repo):
                self.left_out("the backlog file", "outside QARGI_HOME/memory and the repository: copy it by hand")

    def repo_refs(self):
        """[(ref, sha)] of the local branches and pending release refs that no remote-tracking ref holds by the same name at the same commit."""
        out = git(self.repo, "for-each-ref", '--format=%(refname) %(objectname)', "refs/heads/", "refs/qargi/pending/", "refs/remotes/") or ""
        remote = {}
        mine = []
        for ln in out.splitlines():
            parts = ln.split()
            if len(parts) != 2:
                continue
            ref, sha = parts
            if ref.startswith("refs/remotes/"):
                rest = ref.split("/", 3)
                if len(rest) == 4:
                    remote.setdefault(rest[3], set()).add(sha)
            else:
                mine.append((ref, sha))
        return [(ref, sha) for ref, sha in mine
                if not (ref.startswith("refs/heads/") and sha in remote.get(ref[len("refs/heads/"):], set()))]

    # -- the handoff note
    def handoff(self):
        """(json bytes, text bytes) of the note of marshal handoff, its paths stated against the roots and the host and user taken out."""
        spec = importlib.util.spec_from_file_location("marshal_handoff", os.path.join(HERE, "marshal_handoff.py"))
        MH = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(MH)
        M = MH.ms()
        ns = argparse.Namespace(state=self.a.state, conf=self.a.conf, project=self.a.project, repo=self.repo, ttl=15, as_id=None, write=None, json=True)
        try:
            F = MH.collect(ns, None)
        except Exception as e:                 # noqa: BLE001  (a note that cannot be made stops the export: the bundle needs it)
            raise Fail("the handoff note cannot be made: %s" % clean(str(e))[:300])
        host, user = clean(MH.os_host()), clean(MH.os_user())
        where = F.get("where") or {}
        where["host"], where["user"] = "(not in the bundle)", "(not in the bundle)"
        F = scrub(F, self.tokens, [w for w in (host, socket.gethostname()) if len(w) >= 2], [user] if len(user) >= 2 else [])
        return MH.json_text(M, F).encode(), MH.render_text(F).encode()

    # -- the bundle
    def out_refusal(self, out):
        """Why DIR may not take the bundle (an enum word), or None."""
        if in_member_run(os.path.dirname(os.path.abspath(out)) or ".", self.repo):
            refuse("lead-state-member-run", [("verb", self.verb)], self.verb, self.a.project)
        real = os.path.realpath(out)
        if os.path.islink(out):
            return "link"
        if os.path.exists(out):
            if not os.path.isdir(out):
                return "not-a-directory"
            if os.listdir(out):
                return "not-empty"
        parent = os.path.dirname(real)
        if not os.path.isdir(parent):
            return "no-parent"
        if not os.access(parent, os.W_OK | os.X_OK) or (os.path.isdir(out) and not os.access(out, os.W_OK | os.X_OK)):
            return "not-writable"
        for d in (self.roots.conf, self.roots.state, self.roots.home):
            if below(real, os.path.realpath(d)):
                return "inside-qargi"
        here = real if os.path.isdir(real) else parent
        inside = git(here, "rev-parse", '--is-inside-work-tree')
        gitdir = git(here, "rev-parse", '--is-inside-git-dir')
        if (inside and inside.strip() == "true") or (gitdir and gitdir.strip() == "true"):
            return "inside-repository"
        return None

    def run(self):
        out = self.a.out
        why = self.out_refusal(out)
        if why:
            refuse("lead-state-out-invalid", [("verb", self.verb), ("path", clean(out)[:200]), ("why", why)], self.verb, self.a.project)
        root = root_commit(self.repo, self.answers)
        if not root:
            raise Fail("the repository of %s has no commit: nothing to export" % self.a.project)
        self.collect()
        hj, hm = self.handoff()
        made_dir = not os.path.exists(out)
        written = []
        try:
            if made_dir:
                os.mkdir(out, 0o700)
            files = []
            for cls, rtn, rel, data in sorted(self.entries, key=lambda e: bundle_path(e[0], e[1], e[2])):
                path = bundle_path(cls, rtn, rel)
                write_new(out, path, data, written)
                files.append({"path": path, "sha256": sha256_bytes(data), "bytes": len(data), "class": cls, "root": rtn, "rel": rel})
            for name, data in (("handoff.json", hj), ("handoff.md", hm)):
                write_new(out, name, data, written)
                files.append({"path": name, "sha256": sha256_bytes(data), "bytes": len(data), "class": "handoff", "root": None, "rel": None})
            refs = self.repo_refs()
            bundled = set()
            if refs:
                bpath = os.path.join(out, "repo.bundle")
                written.append(bpath)
                r = subprocess.run(["git"] + GIT_SAFE + ["-C", self.repo, "bundle", "create", bpath] + [r for r, _ in refs] + ['--not', '--remotes'],
                                   capture_output=True, stdin=subprocess.DEVNULL, env=git_env(), timeout=3600)
                if r.returncode == 0 and os.path.isfile(bpath):
                    os.chmod(bpath, 0o600)
                    heads = git(self.repo, "bundle", "list-heads", bpath, check=True)
                    bundled = {ln.split()[1] for ln in heads.splitlines() if len(ln.split()) == 2}
                    with open(bpath, "rb") as f:
                        data = f.read()
                    files.append({"path": "repo.bundle", "sha256": sha256_bytes(data), "bytes": len(data), "class": "repo", "root": "REPO", "rel": ""})
                elif b"empty bundle" in r.stderr:
                    written.remove(bpath)          # every commit is one the remote holds: no bundle, the refs are made from those commits
                else:
                    raise Fail("git bundle create failed: %s" % clean(r.stderr.decode(errors="replace").strip()[-300:]))
            files.sort(key=lambda f: f["path"])
            counts = {n: 0 for n in STEP_NAMES}
            for f in files:
                counts[f["class"]] += 1
            doc = {"schema": SCHEMA, "kind": KIND, "format": FORMAT, "project": self.a.project, "root_commit": root,
                   "source": source_of(self.a.state), "tool_version": tool_version(), "created": iso(), "roots": list(ROOTS),
                   "files": files, "refs": [{"ref": r, "sha": s, "bundled": r in bundled} for r, s in refs],
                   "audit": self.audit, "not_copied": [{"what": w, "why": y} for w, y in NEVER], "left_out": self.left,
                   "steps": [{"name": n, "rule": RULE[n], "files": counts[n] if n != "repo" else len(refs), "done": False, "at": None} for n in STEP_NAMES]}
            text = checked(doc)
            leak = machine_strings([text.encode(), hj, hm] + [d for c, _, rel, d in self.entries if c == "answers" or rel.endswith(".enabled")],
                                   self.roots, self.tokens)
            if leak:
                raise Defect("the bundle would hold a path of this machine (%s): nothing is written" % leak)
            write_new(out, "manifest.json", text.encode(), written)
        except BaseException:
            for p in reversed(written):
                try:
                    os.unlink(p)
                except OSError:
                    pass
            prune(out, made_dir)
            raise
        return doc


def write_new(top, rel, data, written):
    """Write rel below top as a new file of mode 600 (directories 700); never over a file, never through a link."""
    path = os.path.join(top, rel)
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    written.append(path)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def prune(top, remove_top):
    """Remove the empty directories an export made below top (and top itself when the export made it)."""
    if not os.path.isdir(top) or os.path.islink(top):
        return
    for d, dirs, files in os.walk(top, topdown=False):
        if d != top:
            try:
                os.rmdir(d)
            except OSError:
                pass
    if remove_top:
        try:
            os.rmdir(top)
        except OSError:
            pass


ID_KEYS = ("id", "instance", "generated_by", "by", "lead")     # identities a lead chose: their form is fixed (lead ids, instance ids), so a host or user name is not replaced there


def scrub(v, tokens, hosts, users, key=None):
    """The note with its paths stated against the roots, every other absolute path replaced, and the host and user names taken out."""
    if isinstance(v, dict):
        return {k: scrub(x, tokens, hosts, users, k) for k, x in v.items()}
    if isinstance(v, list):
        return [scrub(x, tokens, hosts, users, key) for x in v]
    if isinstance(v, str) and key in ID_KEYS:
        return v
    if isinstance(v, str):
        s = portable_text(v, tokens)
        s = ABS_TOKEN.sub(lambda m: m.group(0) if len(m.group(0)) <= 1 else "(a path outside the roots)", s)
        for h in hosts:
            s = re.sub(r"(?<![A-Za-z0-9_.-])%s(?![A-Za-z0-9_-])" % re.escape(h), "(host)", s)
        for u in users:
            s = re.sub(r"(?<![A-Za-z0-9_.-])%s(?![A-Za-z0-9_-])" % re.escape(u), "(user)", s)
        return s
    return v


def machine_strings(blobs, roots, tokens):
    """A path of this machine (a root, the home directory, the tool) found in one of the bundle's own texts, or None."""
    looks = {p for p, _ in tokens} | {os.path.expanduser("~"), os.path.dirname(HERE)}
    for b in blobs:
        t = b.decode(errors="replace")
        for p in sorted(looks, key=len, reverse=True):
            if p and p != "/" and re.search(boundary(p), t):
                return p
    return None


def source_of(state):
    """{instance, lead}: the instance id of this state (never made here) and the lead id (QARGI_LEAD, else the instance)."""
    spec = importlib.util.spec_from_file_location("instance_id", os.path.join(HERE, "instance_id.py"))
    I = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(I)
    try:
        r = I.read(state)
        inst = r.id if r.state == "ok" else None
    except Exception:                          # noqa: BLE001  (a malformed or moved instance is no source instance)
        inst = None
    lead = os.environ.get("QARGI_LEAD") or inst
    return {"instance": inst if inst and ID_RE.match(inst) else None, "lead": lead if lead and ID_RE.match(lead) else None}


# ---- import ----------------------------------------------------------------------------------------------------------

class Import:
    def __init__(self, a):
        self.a = a
        self.verb = "lead state import"
        self.dir = os.path.abspath(a.dir)

    def bad_manifest(self, why):
        refuse("lead-state-manifest-invalid", [("verb", self.verb), ("why", why)], self.verb)

    def entry_refused(self, path, why):
        refuse("lead-state-entry-refused", [("verb", self.verb), ("path", clean(path)[:200] or "?"), ("why", why)], self.verb, self.project)

    def read_manifest(self):
        if os.path.islink(self.dir) or not os.path.isdir(self.dir):
            self.bad_manifest("no-bundle")
        mpath = os.path.join(self.dir, "manifest.json")
        try:
            fd = os.open(mpath, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            self.bad_manifest("unreadable")
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                self.bad_manifest("unreadable")
            raw = f.read(MANIFEST_MAX + 1)
        if len(raw) > MANIFEST_MAX:
            self.bad_manifest("too-large")
        try:
            text = raw.decode("utf-8")
        except UnicodeError:
            self.bad_manifest("not-json")
        if kind_findings(text):
            self.bad_manifest("kind")
        self.raw, self.doc = raw, json.loads(text)
        self.digest = sha256_bytes(raw)
        d = self.doc
        self.project = d["project"]
        if [s["name"] for s in d["steps"]] != list(STEP_NAMES) or any(s["rule"] != RULE[s["name"]] for s in d["steps"]):
            self.bad_manifest("steps")
        if any(s["done"] or s["at"] is not None for s in d["steps"]):
            self.bad_manifest("steps")
        seen = set()
        for f in d["files"]:
            p = f["path"]
            if p in seen:
                self.bad_manifest("duplicate")
            seen.add(p)
            if not safe_rel(p) or p == "manifest.json":
                self.entry_refused(p, "path")
            if f["class"] == "handoff":
                if p not in ("handoff.json", "handoff.md") or f["root"] is not None or f["rel"] is not None:
                    self.entry_refused(p, "outside-class")
                continue
            if f["root"] is None or f["rel"] is None or not allowed(f["class"], f["root"], f["rel"], self.project) \
                    or bundle_path(f["class"], f["root"], f["rel"]) != p:
                self.entry_refused(p, "outside-class")
        counts = {n: 0 for n in STEP_NAMES}
        for f in d["files"]:
            counts[f["class"]] += 1
        for s in d["steps"]:
            want = len(d["refs"]) if s["name"] == "repo" else counts[s["name"]]
            if s["files"] != want:
                self.bad_manifest("steps")
        if any(r["bundled"] for r in d["refs"]) != (counts["repo"] == 1):
            self.bad_manifest("refs")
        names = [r["ref"] for r in d["refs"]]
        if len(set(names)) != len(names):
            self.bad_manifest("refs")
        for r in d["refs"]:
            if not (r["ref"].startswith("refs/heads/") or r["ref"].startswith("refs/qargi/pending/")) \
                    or subprocess.run(["git", "check-ref-format", r["ref"]], capture_output=True, env=git_env()).returncode != 0:
                self.entry_refused(r["ref"], "ref")

    def verify_files(self):
        """Every file of the directory is listed, a regular file and no link, with the length and the sha256 the manifest says."""
        listed = {f["path"]: f for f in self.doc["files"]}
        for d, dirs, files in os.walk(self.dir, followlinks=False):
            for n in dirs + files:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, self.dir)
                st = os.lstat(p)
                if stat.S_ISLNK(st.st_mode):
                    self.entry_refused(rel, "link")
                if stat.S_ISDIR(st.st_mode):
                    continue
                if not stat.S_ISREG(st.st_mode):
                    self.entry_refused(rel, "not-a-file")
                if rel != "manifest.json" and rel not in listed:
                    self.entry_refused(rel, "unlisted")
        for f in self.doc["files"]:
            self.content(f)

    def content(self, f):
        """The bytes of a listed file, checked against its length and sha256 (read without following a link)."""
        p = os.path.join(self.dir, f["path"])
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            refuse("lead-state-digest-mismatch", [("verb", self.verb), ("path", clean(f["path"])[:200])], self.verb, self.project)
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                self.entry_refused(f["path"], "not-a-file")
            data = fh.read(FILE_MAX + 1)
        if len(data) != f["bytes"] or sha256_bytes(data) != f["sha256"]:
            refuse("lead-state-digest-mismatch", [("verb", self.verb), ("path", clean(f["path"])[:200])], self.verb, self.project)
        return data

    def resolve_repo(self):
        repo = self.a.repo
        if not repo:
            ans = answers_of(self.a.conf, self.project)
            repo = repo_of(ans) if ans else ""
        if not repo:
            try:
                repo = toplevel(os.getcwd())
            except OSError:
                repo = ""
        repo = os.path.abspath(repo) if repo else ""
        if not repo or not toplevel(repo):
            refuse("lead-state-project-mismatch", [("verb", self.verb), ("why", "no-repository")], self.verb, self.project)
        root = self.doc["root_commit"]
        kind = git(repo, "cat-file", "-t", root)
        parents = git(repo, "rev-list", '--parents', "-n", "1", root)
        if not kind or kind.strip() != "commit" or not parents or len(parents.split()) != 1:
            refuse("lead-state-project-mismatch", [("verb", self.verb), ("why", "root-commit")], self.verb, self.project)
        self.repo = toplevel(repo)
        self.roots = Roots(self.a.conf, self.a.state, self.repo, work_of(self.repo))

    # -- targets and what is there
    def target(self, f):
        """The absolute target of a file entry, checked: below its base, no link on the way."""
        base = self.roots.base_of(f["root"], f["rel"])
        t = self.roots.target(f["root"], f["rel"])
        if not below(os.path.normpath(t), os.path.normpath(base)):
            self.entry_refused(f["path"], "outside-class")
        p = os.path.normpath(t)
        while below(p, base) and p != base:
            if os.path.islink(p):
                self.entry_refused(f["path"], "link")
            if os.path.lexists(p) and p != os.path.normpath(t) and not os.path.isdir(p):
                self.entry_refused(f["path"], "not-a-file")
            p = os.path.dirname(p)
        if os.path.lexists(t) and not stat.S_ISREG(os.lstat(t).st_mode):
            self.entry_refused(f["path"], "not-a-file")
        return t

    def wanted(self, f, data):
        """The bytes an entry writes: an answer or a marshal switch with the placeholders replaced by this side's roots, every other file as it is."""
        if f["class"] == "answers" or (f["class"] == "marshal" and f["rel"].endswith(".enabled")):
            try:
                return json_bytes(expand_json(json.loads(data), self.roots))
            except ValueError:
                self.entry_refused(f["path"], "not-json")
        return data

    def plan_file(self, f, data):
        """'write', 'same', 'extend', or a refusal (lead-state-conflict) naming the target."""
        t = self.target(f)
        want = self.wanted(f, data)
        if not os.path.lexists(t):
            return t, want, "write"
        with open(t, "rb") as fh:
            have = fh.read()
        if have == want:
            return t, want, "same"
        if f["class"] in ("answers",) or (f["class"] == "marshal" and f["rel"].endswith(".enabled")):
            try:
                if json.loads(have) == json.loads(want):
                    return t, want, "same"
            except ValueError:
                pass
        if RULE[f["class"]] == "extend" and f["rel"].endswith(".jsonl") and want.startswith(have):
            return t, want, "extend"
        refuse("lead-state-conflict", [("verb", self.verb), ("path", clean(t)[:200])], self.verb, self.project)

    def plan_refs(self):
        """[(ref, sha, old or None, action)] with action create, same or forward; a ref that moved elsewhere, or is checked out, is refused."""
        out = []
        checked_out = set()
        wl = git(self.repo, "worktree", "list", '--porcelain') or ""
        for ln in wl.splitlines():
            if ln.startswith("branch "):
                checked_out.add(ln[len("branch "):].strip())
        for r in self.doc["refs"]:
            ref, sha = r["ref"], r["sha"]
            if not r["bundled"] and not self.has_commit(sha):
                refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "commit-absent")], self.verb, self.project)
            have = git(self.repo, "rev-parse", "-q", '--verify', ref + "^{commit}")
            have = have.strip() if have else None
            if have is None:
                if git(self.repo, "rev-parse", "-q", '--verify', ref) is not None:
                    refuse("lead-state-conflict", [("verb", self.verb), ("path", ref)], self.verb, self.project)
                out.append((ref, sha, None, "create"))
            elif have == sha:
                out.append((ref, sha, have, "same"))
            elif ref not in checked_out and self.has_commit(sha) and git(self.repo, "merge-base", '--is-ancestor', have, sha) is not None:
                out.append((ref, sha, have, "forward"))
            elif ref not in checked_out and not self.has_commit(sha):
                out.append((ref, sha, have, "forward?"))      # decided once the bundle is fetched
            else:
                refuse("lead-state-conflict", [("verb", self.verb), ("path", ref)], self.verb, self.project)
        return out

    def has_commit(self, sha):
        t = git(self.repo, "cat-file", "-t", sha)
        return bool(t) and t.strip() == "commit"

    # -- the record of the import
    def record_path(self):
        return os.path.join(self.roots.state, "lead-state", "import-%s.json" % self.digest[:16])

    def load_record(self):
        p = self.record_path()
        if not os.path.lexists(p):
            rec = json.loads(self.raw)
            rec["import"] = {"bundle": self.digest, "started": iso(), "finished": None}
            return rec, False
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as f:
                text = f.read(MANIFEST_MAX + 1).decode("utf-8")
            if kind_findings(text):
                raise ValueError
            rec = json.loads(text)
            if not isinstance(rec.get("import"), dict) or rec["import"].get("bundle") != self.digest:
                raise ValueError
        except (OSError, ValueError, UnicodeError):
            raise Fail("the record of this import, %s, cannot be read or is not the record of this bundle: nothing was changed; the owner removes it before the import is run again" % p)
        return rec, True

    def save(self, rec):
        p = self.record_path()
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        tmp = "%s.%d.tmp" % (p, os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(checked(rec))
        os.replace(tmp, p)

    # -- the steps
    def step_files(self, name, say):
        n = {"write": 0, "same": 0, "extend": 0}
        for f in self.doc["files"]:
            if f["class"] != name:
                continue
            data = self.content(f)
            t, want, act = self.plan_file(f, data)
            n[act] += 1
            if act == "same":
                continue
            os.makedirs(os.path.dirname(t), mode=0o700, exist_ok=True)
            tmp = "%s.qargi-import.%d" % (t, os.getpid())
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(want)
                if act == "write":
                    os.link(tmp, t)              # never over a file that appeared meanwhile
                    os.unlink(tmp)
                else:
                    os.replace(tmp, t)
            except FileExistsError:
                os.unlink(tmp)
                refuse("lead-state-conflict", [("verb", self.verb), ("path", clean(t)[:200])], self.verb, self.project)
            except BaseException:
                if os.path.lexists(tmp):
                    os.unlink(tmp)
                raise
        say("step %s: %d written, %d extended, %d already there" % (name, n["write"], n["extend"], n["same"]))

    def verify_bundle(self):
        """The path of repo.bundle once git verified it against the repository and its heads are exactly the bundled refs of the manifest."""
        bundled = {r["ref"]: r["sha"] for r in self.doc["refs"] if r["bundled"]}
        f = next(x for x in self.doc["files"] if x["class"] == "repo")
        self.content(f)
        bpath = os.path.join(self.dir, f["path"])
        if git(self.repo, "bundle", "verify", '--quiet', bpath) is None:
            refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "verify")], self.verb, self.project)
        got = {}
        for ln in (git(self.repo, "bundle", "list-heads", bpath) or "").splitlines():
            parts = ln.split()
            if len(parts) == 2:
                got[parts[1]] = parts[0]
        if got != bundled:
            refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "heads")], self.verb, self.project)
        return bpath

    def step_repo(self, say):
        refs = self.doc["refs"]
        if not refs:
            say("step repo: no ref to import")
            return
        bundled = [r for r in refs if r["bundled"]]
        if bundled:
            bpath = self.verify_bundle()
            ns = "refs/qargi-import/%s/" % self.digest[:16]
            specs = ["%s:%s%s" % (r["ref"], ns, r["ref"][len("refs/"):]) for r in bundled]
            try:
                r = subprocess.run(["git"] + GIT_SAFE + ["-C", self.repo, "fetch", '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules',
                                                         '--quiet', bpath] + specs,
                                   capture_output=True, stdin=subprocess.DEVNULL, env=git_env(), timeout=3600)
                if r.returncode != 0:
                    refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "fetch")], self.verb, self.project)
                for b in bundled:
                    have = git(self.repo, "rev-parse", "-q", '--verify', ns + b["ref"][len("refs/"):])
                    if not have or have.strip() != b["sha"]:
                        refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "heads")], self.verb, self.project)
            finally:
                for b in bundled:
                    git(self.repo, "update-ref", "-d", ns + b["ref"][len("refs/"):])
        n = {"create": 0, "same": 0, "forward": 0}
        for ref, sha, old, act in self.plan_refs():
            if not self.has_commit(sha):
                refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "commit-absent")], self.verb, self.project)
            if act == "forward?":
                if git(self.repo, "merge-base", '--is-ancestor', old, sha) is None:
                    refuse("lead-state-conflict", [("verb", self.verb), ("path", ref)], self.verb, self.project)
                act = "forward"
            n[act] += 1
            if act == "same":
                continue
            if git(self.repo, "update-ref", "-m", "qargi lead state import", ref, sha, old or "") is None:
                refuse("lead-state-conflict", [("verb", self.verb), ("path", ref)], self.verb, self.project)
        say("step repo: %d refs created, %d moved forward, %d already there" % (n["create"], n["forward"], n["same"]))

    def believes(self):
        """What the new session believes after the import: facts of this side, for the check of qargi-session."""
        head = git(self.repo, "rev-parse", "HEAD")
        branch = git(self.repo, "symbolic-ref", "-q", '--short', "HEAD")
        feats = sorted((git(self.repo, "for-each-ref", '--format=%(refname:short)', "refs/heads/feature/") or "").split())
        return {"head": head.strip() if head else None, "branch": branch.strip() if branch else None, "features": feats}

    def report(self, rec, say):
        b = self.believes()
        src = self.doc["source"]
        say("")
        say("What this session now believes (check it before you act, as qargi-session says):")
        say("  project %s, root commit %s; the repository's HEAD: %s at %s" % (self.project, self.doc["root_commit"][:12], b["branch"] or "detached", (b["head"] or "none")[:12]))
        say("  feature branches: %s" % (" ".join(b["features"]) or "none"))
        say("  exported by lead %s of instance %s with qargi %s at %s" % (src["lead"] or "unknown", src["instance"] or "unknown", self.doc["tool_version"], self.doc["created"]))
        say("  never carried over: the instance id, keys and tokens, plans, grants, the audit log, the handoff stamp and env state; no approval transfers")
        say("next: read %s; report what you believe (host, repository, branch and HEAD, the feature tips, who leads, the skills you see) and have it checked against the note before you act;"
            % os.path.join(self.dir, "handoff.md"))
        say("      who leads after a move is the owner's takeover (qargi marshal takeover, a plan token and the owner's words); run qargi marshal status --all")

    def run(self):
        if in_member_run(self.dir):
            refuse("lead-state-member-run", [("verb", self.verb)], self.verb)
        self.read_manifest()
        self.verify_files()
        self.resolve_repo()
        os.makedirs(os.path.join(self.roots.state, "lead-state"), mode=0o700, exist_ok=True)
        lock = os.open(os.path.join(self.roots.state, "lead-state", ".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Fail("another import is running (the lock %s is held): nothing was changed" % os.path.join(self.roots.state, "lead-state", ".lock"))
            rec, resumed = self.load_record()
            done = {s["name"]: s for s in rec["steps"]}
            # repo.bundle is verified, and every conflict found, before the first write of this run
            if not done["repo"]["done"]:
                if any(r["bundled"] for r in self.doc["refs"]):
                    self.verify_bundle()
                self.plan_refs()
            for f in self.doc["files"]:
                if f["class"] not in ("repo", "handoff") and not done[f["class"]]["done"]:
                    self.plan_file(f, self.content(f))
            say = (lambda s: print(s, file=sys.stderr)) if self.a.json else print     # with --json standard output is the record alone
            if not resumed:
                self.save(rec)
            else:
                say("resuming the import of %s (started %s)" % (self.project, rec["import"]["started"]))
            all_earlier = all(s["done"] for s in rec["steps"])
            for name in STEP_NAMES:
                st = done[name]
                if st["done"]:
                    say("step %s: done earlier (%s)" % (name, st["at"]))
                    continue
                if name == "repo":
                    self.step_repo(say)
                elif name == "handoff":
                    self.report(rec, say)
                else:
                    self.step_files(name, say)
                st["done"], st["at"] = True, iso()
                if name == "handoff":
                    rec["import"]["finished"] = st["at"]
                self.save(rec)
            if all_earlier:
                self.report(rec, say)          # a completed import changes nothing: it says again what the session believes
            if self.a.json:
                sys.stdout.write(checked(rec))
            return 0
        finally:
            os.close(lock)


# ---- migrate-check ---------------------------------------------------------------------------------------------------

def lead_usage():
    spec = importlib.util.spec_from_file_location("lead_usage", os.path.join(HERE, "lead_usage.py"))
    L = sys.modules.get("lead_usage")
    if L is None:
        L = importlib.util.module_from_spec(spec)
        sys.modules["lead_usage"] = L
        spec.loader.exec_module(L)
    return L


HELD = ("prepared", "signed", "push-attempted")


def migrate_check(a):
    """{project, ok, lost: [{kind, what, next}]}: what a move of the lead would lose now."""
    L = lead_usage()
    answers = answers_of(a.conf, a.project) or {}
    repo = repo_of(answers)
    url = (answers.get("repo") or {}).get("url") if isinstance(answers.get("repo"), dict) else ""
    lost = []
    for run in L.open_runs(a.state, repo, url):
        d, slug, role, base, what = run
        lost.append({"kind": "run", "what": "a local run is %s: %s (%s %s on %s)" % (what, clean(d), clean(role), clean(slug), clean(base)), "next": L.closing(run)})
    for n in L.conflicts(a.state, a.project):
        lost.append({"kind": "merge", "what": "a merge is in conflict (%s under the conflicts directory)" % clean(n),
                     "next": "resolve it and run the same command with --resolved, or abandon it"})
    for what, pid in L.busy(a.state, a.project):
        lost.append({"kind": "suite", "what": "the whole suite is running (%s, pid %d)" % (clean(what), pid), "next": "wait for it to end"})
    d = os.path.join(a.state, "finish-intent")
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        m = re.fullmatch(r"%s-(release|hotfix)-(.+)\.json" % re.escape(a.project), n)
        if not m:
            continue
        try:
            with open(os.path.join(d, n)) as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and rec.get("schema") == 2 and rec.get("state") in HELD:
            lost.append({"kind": "release", "what": "the %s %s is %s" % (m.group(1), clean(m.group(2)), rec["state"]),
                         "next": "finish it first: qargi release finish %s%s" % (clean(m.group(2)), " --hotfix" if m.group(1) == "hotfix" else "")})
    return {"project": a.project, "ok": not lost, "lost": lost}


# ---- the command line ------------------------------------------------------------------------------------------------

def main(argv):
    # flags are single-quoted: tests/test_help.py treats a double-quoted option string as a user-facing option that commands.py must describe;
    # --state, --conf and --repo of export are passed by lib/lead.sh
    p = argparse.ArgumentParser(prog="lead_state.py", allow_abbrev=False)
    p.add_argument("verb", choices=("export", "import", "migrate-check"))
    p.add_argument("dir", nargs="?")
    p.add_argument('--state', required=True)
    p.add_argument('--conf', required=True)
    p.add_argument('--project', default="")
    p.add_argument('--repo', default="")
    p.add_argument('--out', default="")
    p.add_argument('--json', action="store_true")
    try:
        a = p.parse_args(argv)
    except SystemExit:
        return 2
    try:
        if a.verb == "import":
            if not a.dir:
                print("qargi: usage: qargi lead state import DIR [--repo DIR] [--json]", file=sys.stderr)
                return 2
            return Import(a).run()
        if not a.project or not PROJECT_RE.match(a.project):
            print("qargi: which project? Give --project NAME or run this inside its repository", file=sys.stderr)
            return 2
        if answers_of(a.conf, a.project) is None:
            print("qargi: no stored answers for project %s" % clean(a.project), file=sys.stderr)
            return 2
        if a.verb == "migrate-check":
            r = migrate_check(a)
            if a.json:
                print(json.dumps(r, indent=1))
            elif r["ok"]:
                print("nothing would be lost: the lead's state of %s can move (qargi lead state export --out DIR)" % a.project)
            else:
                print("a move of the lead of %s would lose:" % a.project)
                for x in r["lost"]:
                    print("  - %s; next: %s" % (x["what"], x["next"]))
            return 0 if r["ok"] else 1
        if not a.out:
            print("qargi: usage: qargi lead state export --out DIR [--project P] [--json]", file=sys.stderr)
            return 2
        doc = Export(a).run()
        if a.json:
            sys.stdout.write(checked(doc))
        else:
            print("wrote the lead state of %s to %s: %d files, %d refs (%d in repo.bundle); read handoff.md there"
                  % (a.project, a.out, len(doc["files"]), len(doc["refs"]), sum(1 for r in doc["refs"] if r["bundled"])))
        r = migrate_check(a)
        if not r["ok"]:
            print("qargi: note: a move now would lose %d thing(s) (qargi lead migrate-check lists them)" % len(r["lost"]), file=sys.stderr)
        return 0
    except Refused as e:
        return e.rc
    except Fail as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 1
    except Defect as e:
        print("qargi: defect: %s" % e, file=sys.stderr)
        return 70
    except refusal.Defect as e:
        print("qargi: defect: %s" % e, file=sys.stderr)
        return 70
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

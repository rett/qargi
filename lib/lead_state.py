#!/usr/bin/env python3
"""The lead's state as a bundle that a new seat imports: qargi lead state export|import and qargi lead move-check.

  lead_state.py export --state S --conf C --project P --repo R --out DIR [--json]
  lead_state.py import --state S --conf C DIR [--repo R] [--plan TOKEN --approved WORDS] [--json]
  lead_state.py move-check --state S --conf C --project P [--json]

export writes the bundle qargi.lead-state/1 into DIR, which must be new or empty and lie outside every repository and the qargi
directories (the rule of marshal handoff --write). It is read only otherwise and may be repeated: it changes no record, ref, state
file or audit line. The bundle:

  manifest.json         the document of the kind qargi-lead-state (lib/kinds/qargi-lead-state.json), written last: the project and
                        its root commit, the source instance id and lead id, the tool version, one entry per file {path, sha256,
                        bytes, class, root, rel[, mode]}, the refs of repo.bundle, the remote its prerequisites were checked against,
                        the answers that hold a placeholder, the digest and length of the audit log, what is never copied and what
                        was left out, and `steps`, the steps of an import in order (none done in an export)
  handoff.json/.md      the note of marshal handoff, its paths stated against the roots, the host and the user taken out
  config/               the project's answers (path answers stated against the roots; the seat marker, the push grant, a secret-named
                        key and a URL's user information taken out) and the pack and provider libraries (no transaction file, no medium
                        or generator)
  records/              the marshal's local records, signers, switch and accepted marks, the cut, intent and receipt records of the
                        releases, the history of the whole-suite runs and the ledger of qargi gate (no lock, append.lock, dot file or log no record names): facts,
                        copied byte for byte
  memory/               the directory memory tiers of the answers that lie below QARGI_HOME/memory (no dot file), and the backlog file there
  repo.bundle           a git bundle of every local branch (and pending release ref) that the project's remote does not hold, its
                        prerequisites the tips the remote has now (git ls-remote)

Every path in the bundle is relative to one of three named roots, QARGI_HOME, REPO and WORK. A path answer (repo.path, the tier paths,
backlog.file and backlog.archive) that an import would refuse (path_answer_ok, the one rule of both sides: a `..` component, an absolute
repo tier path, an absolute path outside QARGI_HOME/memory and the repository) is refused (lead-state-unportable), and so is any other
answer that still names a path of this machine (the home directory, the tool); a command answer that names another absolute path
(/usr/bin/tool, /dev/shm) is copied as it is. The secret scan (lib/secret_scan.py, an empty allowlist) runs over the files of the bundle
before repo.bundle and the manifest are written: a finding, or a scan that did not run, refuses the export (lead-state-secret). It reads
the release records with the plan token of each known field masked (scan_view: the cut's token, start_token and own_plan, an intent's
ctx.prep_token, by exact field), and writes their own bytes once the scan has passed. Never
copied (table (iii) of the delegation design; lead-seat R101): the instance id, the keys and tokens of state/credentials/ and
config/credentials/, plans and tokens, grants and their ledger, the audit log (its digest and length only), the handoff stamp, the env
state and the runs.

import verifies, before it writes anything, the manifest against its kind, the project's root commit in the repository it imports
into, every file of the bundle (listed, a regular file, never a link, its length and sha256, repo.bundle hashed as a stream) and every
target (inside the place its class allows, no link on the way). It is a planned verb (the rules of qargi import, lib/transfer.py): run
without --plan it prints the plan, every item that bears authority among it (the links, the approvals and seals withheld, the signer
lines, the switch, the held answers, the answers dropped by the rule export applies (untransferable), each answer the guard keeps from a member (lib/guard.py
member_kept_answer) and each path answer it adds or changes with its value, every other answer it adds by name), and a plan token, and changes nothing; with --plan TOKEN --approved WORDS it takes its locks (the
import lock and the lock of the project's answers of lib/answers_lock.py, the pack library's lock when the library is written, its own
lock), plans again, applies exactly that plan and writes the audit line lead-state-import with the bundle's digest. Approvals, seals and
acceptances are withheld unless this seat holds the same already (withhold_approvals, withhold_acceptances, unseal_provider); a path answer is
taken only relative, or absolute below QARGI_HOME/memory or the repository, never with `..` (path_answer_ok); the gated
and owner answers, the push answers (branches.push_features, push_develop and develop_deploys; lead.push never travels), push_request, the attribution rule when it is on here and the seat marker keep this seat's value (gate_answers, _held_exact) and the project id is checked (check_ids); the
signers, the switch and the accepted marks of the marshal are written only where this seat holds the same file; the cut, intent and
receipt records of the releases are archived as facts below $STATE/lead-state/imported/, where no release verb reads them. On a seat
in use the answers are merged (this seat's value wins, the bundle adds what is missing), the links are merged, and a file of another
class that differs is kept and named in the record. A note of a memory tier goes only into a tier this seat's stored answers place (memory_tops: the
project tier alone on a fresh seat), never where the bundle's answers point one; any other is left out (named in the plan and the record). The marshal's
local records are checked by the store's rules (plan_record; one naming this seat's lead comes in without its lead and lease), the ledger
taken whole or not at all, when this seat holds none and every record verifies against CHECK_RECORD_TRUST or the trust set of a base commit
this repository held before the fetch (plan_ledger) and the history's lines against the kind qargi-history-entry (plan_history):
what fails is left out and named. A file the bundle would add to a pack this seat holds approved or sealed (a skill or a provider pack's
directory, a tool's file: sealed_pack) is left out and named too, never written into what was approved. The steps run in order and each completed step is recorded in
$STATE/lead-state/import-<digest>.json, so an interrupted import, planned and approved again, continues where it stopped and never
redoes a step. An approved run first removes what a killed import left: the temporary files next to the files of the plan
(NAME.qargi-import.PID, clean_leftovers) and the refs of its fetch namespace. repo.bundle is verified (git bundle verify), its heads compared with the manifest and fetched by exact refs into a
namespace of its own (cleaned at the start and the end) with hooks off, no checkout, no filter, no submodule and only the file
transport; then each ref is created, or moved forward when no work tree has it checked out, and never to a commit unrelated to the
remote-tracking branch of the same name. Nothing of the bundle is executed, and no configuration, attribute, hook or alternate is taken
from it. It ends with the report of what the new session believes and the check of qargi-session.

move-check exits 1 while something would be lost by a move (an open or unverified run, a merge in conflict, a whole-suite run in
progress, a release prepared, signed or past an attempted push, a cut approved and not done, a work tree with uncommitted changes, a stash,
a tag or another ref the remote does not hold, a stale remote-tracking ref, a remote that cannot be asked, a memory tier, backlog or
gate ledger outside what a bundle carries), 0 otherwise; it lists what a bundle leaves out in either case (a log of the gate's ledger that
no record names included).

Exit status: 0 done, 1 refused or failed (a refusal prints the contract line of lib/refusals.json), 2 usage, 70 a defect.
Run through lib/lead.sh; python3 -I, standard library only."""
import argparse, contextlib, fcntl, hashlib, importlib.util, io, json, os, re, shlex, shutil, socket, stat, subprocess, sys, time, unicodedata

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import paths as PA  # noqa: E402
import jsonkind as J  # noqa: E402
import refusal  # noqa: E402

KIND = "qargi-lead-state"
SCHEMA = 1
FORMAT = "qargi.lead-state/1"
VERB_IMPORT = "lead state import"
ROOTS = ("QARGI_HOME", "REPO", "WORK")
# The steps of an import, in order, with the rule each applies to what is already there. A file entry's class is the step that writes it.
STEPS = (("repo", "fast-forward"), ("answers", "merge"), ("library", "merge"), ("marshal", "withhold"), ("records", "create"),
         ("release", "archive"), ("checks", "extend"), ("memory", "create"), ("handoff", "report"))
STEP_NAMES = tuple(s for s, _ in STEPS)
RULE = dict(STEPS)
PROJECT_RE = re.compile(r"^[a-z][a-z0-9]{0,23}$")
ID_RE = re.compile(r"^[A-Za-z0-9._@:+-]{1,128}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
FILE_MAX = 64 * 1024 * 1024          # a file larger than this is left out (and refused on import); repo.bundle has no such limit
MANIFEST_MAX = 16 * 1024 * 1024
ENTRIES_MAX = 50000
CHUNK = 1 << 20
SKIP_SUFFIX = (".lock", ".tmp", ".run")      # lock files, temporary files and the run lock of an intent record are no state
NEVER = (
    ("the instance id (state/marshal/instance.json)", "bound to the machine and the user, so a copy reads moved; the new seat makes its own"),
    ("keys and tokens (config/credentials/, state/credentials/)", "a managed lead holds no push key and no hosting token (lead-seat R101): the new seat makes new keys, its signers line is an owner act and a grant is issued again"),
    ("plans and tokens (state/plans/)", "a plan token never carries over"),
    ("grants and their use ledger (state/grants/)", "bound to the instance and the key; the ledger stays for the owner's review"),
    ("the audit log (state/audit.log)", "it stays with the instance; the manifest holds its sha256 and length"),
    ("the handoff stamp and the env state (state/handoff/, state/env/)", "regenerated by the new seat; the conversation does not transfer"),
    ("the runs (their directories and the registry state/local-runs.jsonl)", "finished or verified before the move (qargi lead move-check)"),
)
# What a bundle does not carry although it is the seat's state, named under left_out when it exists (rel below QARGI_STATE or QARGI_CONF)
NOT_CARRIED = (
    ("state", "marshal/{P}.remote", "the stamp of this machine's last fetch of the marshal's refs: the new seat fetches again (qargi marshal enable empties its cache)"),
    ("state", "ref-journal.jsonl", "the ref journal of this repository's rewrites (qargi ref): it names commits of this clone; the new seat journals its own"),
    ("state", "suite-queue", "the queue of whole-suite runs of this machine"),
    ("state", "suite-remote", "the whole-suite runs this machine made for other hosts and their signed results (qargi suite serve): each host has taken what it asked for"),
    ("state", "push-requests", "the push requests sent from this machine and their answers (qargi push-request): settle them before the move; to send one again, copy its files by hand"),
    ("state", "rules-delivered", "when a session here was last given the owner's rules (qargi prefs show)"),
    ("state", "capabilities", "the capability needs and decisions of this machine (qargi capability): move them by hand when they still matter"),
    ("state", "research", "the research records and their cache (qargi discover research)"),
    ("state", "task-checks", "the task checks run on this machine and their logs (docs/flow/task-check.md): the new seat runs the check of an open task branch again"),
    ("state", "run-owners", "which agent of a session here worked in which run"),
    ("state", "scrub_ok", "the scrub marks of runs taken in on this machine"),
    ("state", "runs", "the saved copies of runs (finished or verified before the move)"),
    ("state", "providers", "the verification records of the provider packs (verified.json): bound to the sealed hash of this machine; qargi provider check records them again"),
    ("state", "verify-env.json", "the approved declaration of verify.environment: the owner approves it again on the new seat"),
    ("state", "approved", "the approved copy of runs.owned_refs: set the answer again on the new seat (qargi project set)"),
    ("state", "definitions", "the cloud definitions read on this machine"),
    ("state", "sign-requests", "the open requests for the owner's signature made on the signing machine (qargi release sign-tag --request, release sign "
     "--request): the signature is taken in on this seat (--signature FILE), or the request is made again on the new seat"),
    ("config", "preferences", "the owner's lasting rules: qargi export and import carry them, but for what asks less, which the owner stores at a terminal (qargi prefs)"),
    ("config", "roles", "the role definitions of this machine: the new seat's install provides them"),
    ("config", "methodologies", "the methodologies of this machine: the new seat's install provides them"),
    ("config", "profiles", "the profiles of this machine (qargi export carries them)"),
    ("config", "secret-scan", "the secret-scan allowlists: project data the owner keeps; copy them by hand"),
    ("config", "check-record", "the check-record trust set and profiles of qargi gate: the owner sets them up again"),
    ("config", "instances.json", "the instance registry of this machine (qargi export carries it)"),
    ("config", "agents.json", "the agents of this machine"),
)
GIT_SAFE = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never", "-c", "protocol.file.allow=always",
            "-c", "submodule.recurse=false", "-c", "fetch.recurseSubmodules=false", "-c", "transfer.fsckObjects=true",
            "-c", "gc.auto=0", "-c", "maintenance.auto=false", '--no-replace-objects']
GIT_ASK = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", '--no-replace-objects']     # git ls-remote: the remote's own transport
GIT_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
            "GIT_COMMON_DIR", "GIT_REPLACE_REF_BASE", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_EXTERNAL_DIFF", "GIT_SSH", "GIT_SSH_COMMAND")
IMPORT_NS = "refs/qargi-import/"
LEFTOVER = re.compile(r"(.+)\.qargi-import\.[0-9]+")              # the temporary file of write_item a killed import left: NAME.qargi-import.PID
RECORD_TMP = re.compile(r"import-[0-9a-f]{16}\.json\.[0-9]+\.tmp")  # the temporary file of a record of an import (save)
# the answers that name a place: only these are held to the three roots (an absolute command line elsewhere is the project's own)
PATH_KEYS = (("repo", "path"), ("memory", "tiers", "project", "path"), ("memory", "tiers", "shared", "path"), ("memory", "tiers", "system", "path"),
             ("backlog", "file"), ("backlog", "archive"))
REPO_TIER = ("memory", "tiers", "repo", "path")      # a path inside the repository, relative (lib/tiers.py problems)
PLACEHOLDER_RE = re.compile(r"\$\{(QARGI_HOME|REPO|WORK)\}")
USERINFO_RE = re.compile(r"^([a-z][a-z0-9+.-]*://)[^/@\s]+@", re.I)
SECRET_KEY = re.compile(r"token|secret|password|authorization|credential", re.I)      # the rule of lib/transfer.py scrub
# git ls-remote of the project's remote: a bound on the question
ASK_TIMEOUT = 60
LEDGER_TOP = "state/check-records/check-record-2/"     # the gate's ledger below QARGI_STATE: it comes in whole or not at all (plan_ledger)
OLD_LEDGER_TOP = "state/check-records/check-record-1/"  # its records of version 1: a name there refuses a key, so they go with every copy (plan_old_ledger)
LEDGER_LOCKS = ("lock", "append.lock")                  # the locks of a key directory and of the ledger: no state of it
OLD_NAME_RE = re.compile(r"[0-9]{4}\.(?:log|(?:pending|pass|fail|aborted)\.json(?:\.sig)?)")
LOG_RE = re.compile(r"[0-9]{4}\.log")                  # the log of a run of the gate, beside its records: NNNN.log
LEDGER_HELP = "run qargi lead move-check before the move, and move the ledger with its own means (docs/flow/gate.md, The ledger and The signing key and the trust set)"


class Fail(Exception):
    """A plain failure: one sentence, exit 1."""


class LedgerStop(Fail):
    """A record of the gate that an export would leave behind: what, and the way on."""
    def __init__(self, what, next_):
        super().__init__("%s. The bundle is not made. %s" % (what, next_))
        self.what, self.next = what, next_


class Refused(Exception):
    """A refusal of the catalogue, already printed: its exit status."""
    def __init__(self, rc):
        super().__init__(rc)
        self.rc = rc


class Defect(Exception):
    """qargi is wrong: exit 70."""


# ---- small helpers ---------------------------------------------------------------------------------------------------

# what a line of the plan, the report or a refusal never shows from a bundle: the control characters (C0 with newline, carriage return and tab, DEL,
# C1), the format characters (Unicode Cf: the bidi controls, zero-width characters, the tag characters), the line and paragraph separators and lone
# surrogates. A bundle's text could otherwise start a forged line of the plan or reorder what the owner reads.
UNSAFE_CATEGORIES = ("Cc", "Cf", "Zl", "Zp", "Cs")


def unsafe_char(ch):
    return unicodedata.category(ch) in UNSAFE_CATEGORIES


def clean(s):
    """s without the characters a line never shows (UNSAFE_CATEGORIES); "" for a value that is no string."""
    return "".join(ch for ch in s if not unsafe_char(ch)) if isinstance(s, str) else ""


def iso(t=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if t is None else t))


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_fd(fd):
    """(sha256, length) of what the open file holds, read as a stream: a file of any length is hashed without being held in memory."""
    h, n = hashlib.sha256(), 0
    while True:
        b = os.read(fd, CHUNK)
        if not b:
            return h.hexdigest(), n
        h.update(b)
        n += len(b)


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


def ls_remote(repo, remote):
    """{ref: sha} the remote advertises now (git ls-remote, the remote's own transport, no prompt, bounded), or None when it cannot be asked."""
    if not remote or remote.startswith("-"):
        return None
    try:
        r = subprocess.run(["git"] + GIT_ASK + ["-C", repo, "ls-remote", remote], capture_output=True, stdin=subprocess.DEVNULL, env=git_env(), timeout=ASK_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    out = {}
    for ln in r.stdout.decode(errors="replace").splitlines():
        parts = ln.split("\t")
        if len(parts) == 2 and SHA_RE.match(parts[0]) and not parts[1].endswith("^{}"):
            out[parts[1]] = parts[0]
    return out


def norm_url(u):
    u = USERINFO_RE.sub(r"\1", (u or "").strip()).rstrip("/")
    return u[:-4] if u.endswith(".git") else u


def project_remote(repo, url):
    """The remote of the project in repo: the one whose URL is the answer repo.url (user information and .git aside), else origin, else the only one."""
    names = (git(repo, "remote") or "").split()
    want = norm_url(url) if isinstance(url, str) else ""
    if want:
        for n in names:
            u = git(repo, "config", '--get', "remote.%s.url" % n)
            if u and norm_url(u.strip()) == want:
                return n
    if "origin" in names:
        return "origin"
    return names[0] if len(names) == 1 else None


def present_commits(repo, shas):
    """The ones of shas that name a commit (or a tag of one) this repository holds, sorted: one git cat-file --batch-check for all of them."""
    shas = sorted(s for s in shas if SHA_RE.match(s))
    if not shas:
        return []
    try:
        r = subprocess.run(["git"] + GIT_SAFE + ["-C", repo, "cat-file", '--batch-check=%(objecttype)'], input=("".join(s + "^{commit}\n" for s in shas)).encode(),
                           capture_output=True, env=git_env(), timeout=600)
    except (OSError, subprocess.SubprocessError):
        return []
    if r.returncode != 0:
        return []
    kinds = r.stdout.decode(errors="replace").splitlines()
    return [s for s, k in zip(shas, kinds) if k.strip() == "commit"] if len(kinds) == len(shas) else []


def is_ancestor(repo, a, b):
    return git(repo, "merge-base", '--is-ancestor', a, b) is not None


def bundle_prerequisites(path):
    """The prerequisite commits a git bundle names in its header (the lines that start with -), sorted."""
    out = set()
    with open(path, "rb") as f:
        first = f.readline()
        if not first.startswith(b"# v") or b"git bundle" not in first:
            return []
        for _ in range(1000000):
            ln = f.readline()
            if not ln or ln in (b"\n", b"\r\n"):
                break
            if ln.startswith(b"-"):
                sha = ln[1:].split()[0].decode("ascii", "replace") if ln[1:].split() else ""
                if SHA_RE.match(sha):
                    out.add(sha)
    return sorted(out)


def refuse(code, pairs, verb, project=None):
    """Print the refusal CODE (lib/refusals.json) and raise Refused with its exit status. A literal refusal.refuse("CODE", ...) for each code (the catalogue's lint reads them)."""
    kw = {"verb": verb, "project": project}
    if code == "lead-state-member-run":
        raise Refused(refusal.refuse("lead-state-member-run", pairs, **kw))
    elif code == "finish-request-waits":
        raise Refused(refusal.refuse("finish-request-waits", pairs, **kw))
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
    elif code == "lead-state-secret":
        raise Refused(refusal.refuse("lead-state-secret", pairs, **kw))
    elif code == "lead-state-library-refused":
        raise Refused(refusal.refuse("lead-state-library-refused", pairs, **kw))
    elif code == "plan-missing":
        raise Refused(refusal.refuse("plan-missing", pairs, **kw))
    elif code == "plan-stale":
        raise Refused(refusal.refuse("plan-stale", pairs, **kw))
    elif code == "project-id-change":
        raise Refused(refusal.refuse("project-id-change", pairs, **kw))
    elif code == "project-id-taken":
        raise Refused(refusal.refuse("project-id-taken", pairs, **kw))
    raise Defect("the refusal code %s is not one of this verb" % code)


@contextlib.contextmanager
def transfer_stop(why, verb, project):
    """A stop of lib/transfer.py inside the body (its die: a message on standard error, then SystemExit) as the refusal lead-state-library-refused
    with WHY, so an import never ends with another exit or no code: the message is printed first, each line clean of control characters (it can
    name a pack of the bundle). Whatever ends the body (a stop, another exception, a normal end), what it wrote is printed, in a finally."""
    buf = io.StringIO()
    stopped = False
    try:
        with contextlib.redirect_stderr(buf):
            yield
    except SystemExit:
        stopped = True
    finally:
        for ln in buf.getvalue().splitlines():
            print(clean_line(ln), file=sys.stderr)
    if stopped:
        refuse("lead-state-library-refused", [("verb", verb), ("why", why)], verb, project)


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


def url_of(answers):
    r = answers.get("repo") if isinstance(answers, dict) else None
    u = r.get("url") if isinstance(r, dict) else None
    return u if isinstance(u, str) else ""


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


def load_lib(name):
    m = sys.modules.get(name)
    if m is None:
        spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
        m = importlib.util.module_from_spec(spec)
        sys.modules[name] = m
        spec.loader.exec_module(m)
    return m


def in_member_run(*where):
    R = load_lib("marshal_refs")
    return any(R.in_member_run(w) for w in (None, os.environ.get("PWD") or None) + tuple(w for w in where if w))


def transfer(conf, state):
    """lib/transfer.py, the rules of qargi import, reading this seat's configuration and state."""
    T = load_lib("transfer")
    T.CONF, T.STATE = os.path.abspath(conf), os.path.abspath(state)
    return T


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


# ---- JSON pointers (RFC 6901) into an answers file -------------------------------------------------------------------

def ptr_part(k):
    return str(k).replace("~", "~0").replace("/", "~1")


def ptr_parts(ptr):
    return [p.replace("~1", "/").replace("~0", "~") for p in ptr.split("/")[1:]]


def ptr_walk(doc, ptr):
    """(the container, the key) of the value the pointer names, or (None, None)."""
    node, parts = doc, ptr_parts(ptr)
    if not parts:
        return None, None
    for p in parts[:-1]:
        if isinstance(node, dict) and p in node:
            node = node[p]
        elif isinstance(node, list) and p.isdigit() and int(p) < len(node):
            node = node[int(p)]
        else:
            return None, None
    last = parts[-1]
    if isinstance(node, dict) and last in node:
        return node, last
    if isinstance(node, list) and last.isdigit() and int(last) < len(node):
        return node, int(last)
    return None, None


def strings(obj, ptr=""):
    """[(pointer, string)] of every string of obj, in document order."""
    if isinstance(obj, dict):
        return [x for k, v in obj.items() for x in strings(v, ptr + "/" + ptr_part(k))]
    if isinstance(obj, list):
        return [x for i, v in enumerate(obj) for x in strings(v, ptr + "/" + str(i))]
    return [(ptr, obj)] if isinstance(obj, str) else []


def path_key(ptr):
    return tuple(ptr_parts(ptr)) in PATH_KEYS


def get_in(doc, names):
    node = doc
    for n in names:
        if not isinstance(node, dict) or n not in node:
            return None
        node = node[n]
    return node


def merge_keep(mine, theirs, ptr, added):
    """mine with what theirs adds: a key mine lacks is taken from theirs (named in added as a pointer), an object both hold is merged the same way,
    and every other value of mine stays as it is (this seat's answer wins)."""
    out = dict(mine)
    for k, v in theirs.items():
        p = ptr + "/" + ptr_part(k)
        if k not in mine:
            out[k] = v
            added.append(p)
        elif isinstance(mine[k], dict) and isinstance(v, dict):
            out[k] = merge_keep(mine[k], v, p, added)
    return out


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

    def expand(self, s):
        """A string of an answer with the placeholders replaced by this side's roots."""
        s = s.replace("${QARGI_HOME}/config", self.conf).replace("${QARGI_HOME}/state", self.state).replace("${QARGI_HOME}", self.home)
        return s.replace("${REPO}", self.repo or "${REPO}").replace("${WORK}", self.work or self.repo or "${WORK}")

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


def pack_rule(rel):
    """True when rel below config/packs/ is a published file of a pack: not the library's transaction, not a medium or a generator (lib/transfer.py)."""
    T = load_lib("transfer")
    sub = rel[len("config/packs/"):]
    return bool(sub) and not T.pack_internal(sub) and not T.pack_seed_only(sub)


def allowed(cls, root, rel, project):
    """True when the class may write rel below root: the closed list of places an import writes, so a bundle cannot name another."""
    if cls == "repo":
        return root == "REPO" and rel == ""
    if root != "QARGI_HOME" or not safe_rel(rel):
        return False
    # Project names cannot contain a hyphen, so the first hyphen ends the project name in a record.
    P = re.escape(project)
    rules = {
        "answers": [r"config/projects/%s\.json" % P],
        "library": [r"config/packs/.+"],
        "marshal": [r"state/marshal/%s\.(signers|enabled)" % P, r"state/features/\.accepted-r2-%s\.json" % P],
        "records": [r"state/features/%s-[^/]+\.json" % P],
        "release": [r"state/release/%s-[^/]+" % P, r"state/finish-intent/%s-[^/]+\.json" % P],
        "checks": [r"state/history/%s\.jsonl" % P, r"state/check-records/check-record-[12]/.+"],
        "memory": [r"memory/[^.][^/]*(/[^./][^/]*)*"],
    }.get(cls, [])
    if not any(re.fullmatch(r, rel) for r in rules):
        return False
    if cls == "library" and not pack_rule(rel):
        return False
    parts = rel.split("/")
    if parts[0] in ("config", "state") and "credentials" in parts[1:2]:
        return False
    return not any(p.endswith(SKIP_SUFFIX) for p in parts[-1:])


def safe_rel(rel):
    """A relative path of plain components: no leading slash, no empty, `.` or `..` component, no control character, no backslash."""
    return (isinstance(rel, str) and 0 < len(rel) <= 4096 and not rel.startswith("/") and "\\" not in rel
            and not re.search(r"[\x00-\x1f\x7f]", rel) and all(p not in ("", ".", "..") for p in rel.split("/")))


def not_carried(conf, state, project):
    """[(what, why)] of the seat's state a bundle does not carry, for what exists here."""
    out = []
    for top, rel, why in NOT_CARRIED:
        rel = rel.replace("{P}", project)
        p = os.path.join(conf if top == "config" else state, rel)
        if os.path.lexists(p):
            out.append(("%s/%s" % (top, rel), why))
    return out


def record_names_log(path, CR):
    """False only when the record at path is readable and has no log field; one that cannot be read counts as naming a log, so an unreadable file never
    makes a log look stray."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return True
            data = f.read(CR.MAX_RECORD + 1)
        return CR.read_record(data).obj["log"] is not None
    except (OSError, ValueError):
        return True


def ledger_strays(state):
    """[(what, why)] of the logs of the gate's ledger below the state directory that no record names, as a bundle names them (state/check-records/
    check-record-2/TREE/BASE/DIGEST/ENV/NNNN.log): the log of the run that pending record NNNN started is named by the log field of record NNNN+1,
    so a log of a run that never got one (still running, or killed) or whose record has no log (an aborted or interrupted run) is no part of the
    ledger. An export leaves such a log out and an import refuses a bundle that carries one, since a ledger that verifies holds none."""
    CR = load_lib("check_record")
    top = os.path.join(state, LEDGER_TOP[len("state/"):].rstrip("/"))
    out = []
    if os.path.islink(top) or not os.path.isdir(top):
        return out
    for d, dirs, names in os.walk(top, followlinks=False):
        rel = os.path.relpath(d, top)
        dirs[:] = sorted(n for n in dirs if (rel.count(os.sep) == 2 or not n.startswith(".")) and not os.path.islink(os.path.join(d, n)))
        if rel.count(os.sep) != 3:                          # the key directories only: TREE/BASE/DIGEST/ENV
            continue
        recs = {}
        for n in names:
            m = CR.REC_NAME_RE.fullmatch(n)
            if m:
                recs.setdefault(int(m.group(1)), []).append(os.path.join(d, n))
        for n in sorted(names):
            if not LOG_RE.fullmatch(n) or os.path.islink(os.path.join(d, n)):
                continue
            after = recs.get(int(n[:4]) + 1, [])
            if any(record_names_log(p, CR) for p in after):
                continue
            what = LEDGER_TOP + os.path.join(rel, n)
            if after:
                why = "no record names this log: the record %04d of its run has no log field (an aborted or interrupted run)" % (int(n[:4]) + 1)
            else:
                why = "no record names this log: no record %04d follows its pending record (a run still going, or killed)" % (int(n[:4]) + 1)
            out.append((what, why))
    return sorted(out)


def ledger_hidden(state):
    """(what, why) when the gate's ledger below the state directory, or a directory in it, cannot be listed, else None. A link to nothing, such as a
    disk that is not mounted, is not a seat without a ledger."""
    dirs = [os.path.join(state, "check-records")]
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError as e:
            own = d == dirs[0] or os.path.basename(d) in ("check-record-1", "check-record-2")
            if os.path.islink(d) or not (isinstance(e, FileNotFoundError) or (isinstance(e, NotADirectoryError) and not own)):
                return "state/" + clean(os.path.relpath(d, state)), "cannot be listed (%s)" % ("a link to nothing" if os.path.islink(d) else e.strerror or e)
            continue
        if d == dirs[0]:
            dirs += [os.path.join(d, n) for n in names if n.startswith("check-record-")]
    return None


def ledger_audit(CR, files):
    """[why] of every break in the chain of the whole ledger [(entry, bytes)] (spec 11.5), as lib/check_record.py audit finds them, read from the
    bytes in hand: every ledger_seq is unique and they run from 0 to HEAD's with no gap, every ledger_prev names the record one lower, and HEAD
    names the record with the highest ledger_seq with its sha256. Nothing is written, so the plan of an import (which writes nothing) audits
    the ledger too; tests/test_lead_state.sh holds this function to CR.audit on the same ledgers."""
    broken, recs, head = [], [], None
    for f, d in files:
        rel = f["rel"][len(LEDGER_TOP):]
        if rel == "HEAD":
            head = d
        elif CR.REC_NAME_RE.fullmatch(rel.rsplit("/", 1)[-1]):
            try:
                recs.append(CR.ledger_link(d) + (rel,))
            except ValueError as e:
                broken.append("%s: it is not readable (%s)" % (rel, e))
    by_seq = {}
    for r in recs:
        by_seq.setdefault(r[0], []).append(r)
    for ls in sorted(by_seq):
        if len(by_seq[ls]) > 1:
            broken.append("ledgerSeq %d is held by %s" % (ls, ", ".join(r[3] for r in by_seq[ls])))
    top = max(by_seq) if by_seq else None
    if top is not None:
        gaps = [n for n in range(top + 1) if n not in by_seq]
        if gaps:
            broken.append("no record has ledgerSeq %s" % ", ".join(str(n) for n in gaps[:10]))
    for ls, lp, _, rel in recs:
        if ls == 0:
            if lp is not None:
                broken.append("%s: ledgerSeq 0 with a ledgerPrev" % rel)
        elif lp is None or not any(r[2] == lp for r in by_seq.get(ls - 1, [])):
            broken.append("%s: ledgerPrev names no record of ledgerSeq %d" % (rel, ls - 1))
    text = None
    if head is not None:
        try:
            text = head[:4096].decode("ascii")
        except UnicodeDecodeError as e:
            text = ""
            broken.append("HEAD cannot be read (%s)" % e)
    if head is None:
        if recs:
            broken.append("HEAD is absent while the ledger holds records")
    elif text != "" or recs:
        m = CR.HEAD_RE.fullmatch(text)
        if not m:
            broken.append("HEAD is not `LEDGERSEQ HASH PATH`")
        elif not recs:
            broken.append("HEAD names %s, but the ledger holds no record" % m.group(3))
        else:
            hs, hsha, hrel = int(m.group(1)), m.group(2), os.path.normpath(m.group(3))
            if hs != top or not any(r[2] == hsha and r[3] == hrel for r in by_seq.get(top, [])):
                broken.append("HEAD (%d %s) is not the record with the highest ledgerSeq (%d)" % (hs, m.group(3), top))
    return broken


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
        self.entries = []        # [(cls, root, rel, bytes, mode)]
        self.left = []           # [{what, why}]
        self.placeholders = []   # [{path, pointer}]
        self.remote = None

    # -- collecting
    def left_out(self, what, why):
        self.left.append({"what": clean(what)[:300], "why": why})

    def read_file(self, path, shown):
        """(bytes, executable) of a regular file, or None (a link, a special file, one too large: left out and named)."""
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
            return f.read(FILE_MAX + 1), bool(st.st_mode & 0o100)

    def add(self, cls, rel, src, data=None):
        if not allowed(cls, "QARGI_HOME", rel, self.a.project):
            return
        exe = False
        if data is None:
            got = self.read_file(src, rel)
            if got is None:
                return
            data, exe = got
        self.entries.append((cls, "QARGI_HOME", rel, data, "0700" if exe and cls == "library" else "0600"))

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
            dirs[:] = sorted(n for n in dirs if not os.path.islink(os.path.join(d, n)) and not (skip and skip(os.path.join(d, n), True)))
            for n in sorted(files):
                p = os.path.join(d, n)
                if n.endswith(SKIP_SUFFIX) or (skip and skip(p, False)):
                    continue
                self.add(cls, os.path.join(rel_top, os.path.relpath(p, top)), p)
                if len(self.entries) > ENTRIES_MAX:
                    raise Fail("more than %d files to export: the bundle is not made" % ENTRIES_MAX)

    def add_ledger(self, top, rel_top, why, skip=None, head=None):
        """The files of one ledger directory. LedgerStop for a record (or HEAD, when given) that cannot go along and for a directory that could hide one."""
        CR = load_lib("check_record")

        def stop(path, what, way="Do not delete a record: make it readable, or put the file or directory itself in the place of the link. What is no record "
                                 "can be moved away"):
            raise LedgerStop("%s %s: %s" % (clean(rel_top + os.path.relpath(path, top)).removesuffix("/.")[:400], what, why), way)

        def unlisted(e):
            if e.filename != top or not isinstance(e, (FileNotFoundError, NotADirectoryError)):
                stop(e.filename, "cannot be listed (%s)" % (e.strerror or e))
        if os.path.islink(top):
            stop(top, "is a symbolic link")
        records = False
        for d, dirs, files in os.walk(top, onerror=unlisted):
            level = 0 if d == top else os.path.relpath(d, top).count(os.sep) + 1
            dirs[:] = sorted(n for n in dirs if not (skip and skip(os.path.join(d, n), level, True)))
            for n in dirs + sorted(files):
                p = os.path.join(d, n)
                if n not in dirs and skip and skip(p, level, False):
                    continue
                record = (level == 4 and CR.REC_NAME_RE.fullmatch(n)) or p == head
                if os.path.islink(p) and (record or level != 4):
                    stop(p, "is a symbolic link")
                if n in dirs:
                    if record:
                        stop(p, "is not a regular file")
                    if os.path.islink(p):
                        self.left_out(rel_top + os.path.relpath(p, top), "a symbolic link: never copied")
                    continue
                if n.startswith(".") or n in LEDGER_LOCKS:
                    continue
                entries, left = len(self.entries), len(self.left)
                self.add("checks", rel_top + os.path.relpath(p, top), p)
                if record and len(self.entries) == entries:
                    stop(p, "cannot go along (%s)" % (self.left[-1]["why"] if len(self.left) > left else "no bundle takes this name"))
                records = records or bool(record and p != head)
                if len(self.entries) > ENTRIES_MAX:
                    raise Fail("more than %d files to export: the bundle is not made" % ENTRIES_MAX)
        if head and records and not os.path.lexists(head):
            stop(head, "is missing beside the records", "Bring it back from a copy of the ledger: without it no seat takes the records in, and qargi gate writes none")

    def ledger(self, state):
        """LedgerStop when a record of the gate would stay behind unseen."""
        hidden = ledger_hidden(state)
        if hidden:
            raise LedgerStop("%s %s: what qargi gate recorded there, a fail too, would be unknown on the new seat" % hidden,
                             "Do not delete it: make it readable, or put the directory itself, with what it holds, in its place")
        strays = dict(ledger_strays(state))
        by_path = {os.path.join(state, w[len("state/"):]): w for w in strays}

        def ledger_skip(p, level, is_dir):
            n = os.path.basename(p)
            if p in by_path:                   # a log no record names is no part of the ledger: it would leave a verifying ledger out whole
                self.left_out(by_path[p], strays[by_path[p]])
                return True
            if level == 3 and os.path.islink(p):  # in the place of an env, whatever its name; os.walk takes a link to nothing for a file
                return False
            return (n.startswith(".") and not (is_dir and level == 3)) or (not is_dir and n in LEDGER_LOCKS)
        top = os.path.join(state, "check-records")
        self.add_ledger(os.path.join(top, "check-record-2"), LEDGER_TOP, "what qargi gate recorded there, a fail too, would be unknown on the new seat",
                        ledger_skip, os.path.join(top, "check-record-2", "HEAD"))
        self.add_ledger(os.path.join(top, "check-record-1"), OLD_LEDGER_TOP,
                        "qargi gate refuses a key for a record of version 1 there, and the new seat would not know of it")

    def unportable(self, key, path):
        refuse("lead-state-unportable", [("verb", self.verb), ("answer", clean(key)[:200] or "(top)"), ("path", clean(path)[:200] or "?")], self.verb, self.a.project)

    def machine_path(self, s):
        """A path of this machine (a root, the home directory, the tool) left in s, or None."""
        return machine_strings([s.encode()], self.roots, self.tokens)

    def portable_answers(self, rel, src, path_rule):
        """A JSON file of configuration (the answers, the marshal switch) in its portable form. With path_rule (the answers): the seat marker, the push
        grant, a value whose key names a secret and the user information of a URL are taken out (named under left_out); a path answer is stated
        against the roots and refused when it names an absolute path outside them; any other answer gets a placeholder where it names a root,
        recorded in `placeholders`, and is refused while it still names a path of this machine (the home directory, the tool)."""
        got = self.read_file(src, rel)
        if got is None:
            return
        try:
            obj = json.loads(got[0])
        except ValueError:
            self.left_out(rel, "not JSON")
            return
        bpath = bundle_path("answers", "QARGI_HOME", rel)
        if path_rule and isinstance(obj, dict):
            for what, why in untransferable(obj):
                self.left_out(what, why)
        for ptr, s in strings(obj):
            node, key = ptr_walk(obj, ptr)
            names = tuple(ptr_parts(ptr))
            if path_rule and names in PATH_KEYS + (REPO_TIER,) and names != ("repo", "path") \
                    and not path_answer_ok(names, s, self.roots.home, self.repo):
                self.unportable(ptr, s)                        # the import's rule: a bundle never carries a path answer an import refuses
            if path_rule and path_key(ptr):
                v = os.path.expanduser(s) if s.startswith("~") else s
                if not os.path.isabs(v):
                    continue                                    # a path relative to the repository travels as it is
                pv = portable_text(os.path.normpath(v), self.tokens)
                if not PLACEHOLDER_RE.match(pv):
                    self.unportable(ptr, v)
                node[key] = pv
                self.placeholders.append({"path": bpath, "pointer": ptr})
                continue
            ns = portable_text(s, self.tokens)
            if ns != s:
                if PLACEHOLDER_RE.search(s):
                    self.unportable(ptr, PLACEHOLDER_RE.search(s).group(0))       # a literal placeholder beside a root: an import could not tell them apart
                node[key] = ns
                self.placeholders.append({"path": bpath, "pointer": ptr})
            leak = self.machine_path(ns)
            if leak:
                self.unportable(ptr, leak)
        cls = "answers" if path_rule else "marshal"
        self.add(cls, rel, src, json_bytes(obj))

    def collect(self):
        P, conf, state = self.a.project, self.roots.conf, self.roots.state
        self.portable_answers("config/projects/%s.json" % P, os.path.join(conf, "projects", P + ".json"), True)
        T = load_lib("transfer")
        pk = os.path.join(conf, "packs")

        def pack_skip(p, is_dir):
            sub = os.path.relpath(p, pk)
            if T.pack_seed_only(sub):
                if sub in T.SEED_ONLY and is_dir:
                    for n in sorted(os.listdir(p)):
                        self.left_out("config/packs/%s/%s" % (sub, n), "a medium or a generator enters a library only through qargi packs seed")
                return True
            return T.pack_internal(sub)
        self.add_tree("library", pk, "config/packs", pack_skip)
        signers = os.path.join(state, "marshal", P + ".signers")
        if os.path.lexists(signers):
            self.add("marshal", "state/marshal/%s.signers" % P, signers)
        switch = os.path.join(state, "marshal", P + ".enabled")
        if os.path.lexists(switch):
            self.portable_answers("state/marshal/%s.enabled" % P, switch, False)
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
        import signoff
        kept = os.path.join(state, "history", "signoff")
        for n in sorted(os.listdir(kept)) if os.path.isdir(kept) else []:
            if n.startswith(P + "-") and n.endswith(".json"):
                self.left_out("state/history/signoff/" + n, signoff.not_carried(os.path.join(kept, n)))
            elif n.startswith(P + "-") and n.endswith(".report.md"):
                self.left_out("state/history/signoff/" + n, "the text of a review stays on this seat: read it here before the move")
        ledger = os.environ.get("GATE_LEDGER")
        if ledger and os.path.abspath(ledger) != os.path.join(state, "check-records"):
            self.left_out("the ledger of qargi gate named by GATE_LEDGER", "outside the state directory: copy it with the ledger's own means (qargi lead move-check names it)")
        else:
            self.ledger(state)
        self.memory()
        for what, why in not_carried(conf, state, P):
            self.left_out(what, why)
        self.left_out("the paths, host and user names in the records", "the records, the history and the ledger are copied byte for byte as facts (a signed record must still verify): "
                      "they may name paths, the host and the user of the seat that made them")
        self.audit = None
        audit = os.path.join(state, "audit.log")
        try:
            fd = os.open(audit, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                digest, n = sha256_fd(fd)
            finally:
                os.close(fd)
            self.audit = {"sha256": digest, "bytes": n}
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

        def dot(p, is_dir):
            if os.path.basename(p).startswith("."):
                self.left_out(os.path.relpath(p, self.roots.home), "a dot file or directory of a memory tier: never copied")
                return True
            return False
        for t in rows:
            if t.get("kind") != "dir" or t.get("tier") == "repo":
                continue
            loc = t.get("location")
            if not isinstance(loc, str) or not loc:
                continue
            loc = os.path.abspath(os.path.expanduser(loc))
            if not below(loc, base):
                self.left_out("the %s memory tier" % t.get("tier"), "outside QARGI_HOME/memory: copy it with the store's own means (qargi lead move-check names it)")
                continue
            self.add_tree("memory", loc, os.path.relpath(loc, self.roots.home), dot)
        bl = (self.answers.get("backlog") or {}).get("file") if isinstance(self.answers.get("backlog"), dict) else None
        if isinstance(bl, str) and bl:
            p = os.path.abspath(os.path.expanduser(bl))
            if below(p, base):
                self.add("memory", os.path.relpath(p, self.roots.home), p)
            elif os.path.isabs(os.path.expanduser(bl)) and not below(p, self.roots.repo):
                self.left_out("the backlog file", "outside QARGI_HOME/memory and the repository: copy it by hand (qargi lead move-check names it)")

    def repo_refs(self):
        """[(ref, sha)] of the local branches and pending release refs that the project's remote does not hold by the same name at the same commit,
        and the commits the bundle may take for granted: the tips the remote advertises now (git ls-remote), else, when it cannot be asked, its
        remote-tracking refs (said under left_out)."""
        self.remote_name = project_remote(self.repo, url_of(self.answers))
        tips = ls_remote(self.repo, self.remote_name)
        self.verified = tips is not None
        if tips is None:
            held = {}
            out = git(self.repo, "for-each-ref", '--format=%(refname) %(objectname)', "refs/remotes/%s/" % self.remote_name) if self.remote_name else ""
            for ln in (out or "").splitlines():
                parts = ln.split()
                if len(parts) == 2 and not parts[0].endswith("/HEAD"):
                    held["refs/heads/" + parts[0][len("refs/remotes/%s/" % self.remote_name):]] = parts[1]
            self.left_out("the check of the bundle's prerequisites against the remote",
                          "the remote %s could not be asked (git ls-remote failed): the bundle takes for granted the commits of its remote-tracking refs, "
                          "which may be stale" % (self.remote_name or "(none)"))
        else:
            held = {r: s for r, s in tips.items() if r.startswith("refs/heads/")}
        self.exclude = present_commits(self.repo, set((tips or held).values()))
        out = git(self.repo, "for-each-ref", '--format=%(refname) %(objectname)', "refs/heads/", "refs/qargi/pending/") or ""
        mine = []
        for ln in out.splitlines():
            parts = ln.split()
            if len(parts) == 2:
                mine.append((parts[0], parts[1]))
        return [(ref, sha) for ref, sha in mine if held.get(ref) != sha]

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
        if in_member_run(os.path.dirname(os.path.abspath(out)) or ".", self.repo, self.a.state, self.a.conf):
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

    def secret_scan(self, out):
        """The secret scan of the files written so far (everything but repo.bundle and the manifest) with an empty allowlist: a finding, or a scan
        that did not run, refuses the export. The verdict line names rule, file and line, never the secret."""
        S = load_lib("secret_scan")
        res = S.scan(out, tree=out, allow_path=os.devnull)
        if res.ok:
            return
        print("qargi: the secret scan of the bundle: %s" % clean(res.line()), file=sys.stderr)
        refuse("lead-state-secret", [("verb", self.verb), ("why", "finding" if res.findings else "not-run")], self.verb, self.a.project)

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
            files, masked = [], []
            for cls, rtn, rel, data, mode in sorted(self.entries, key=lambda e: bundle_path(e[0], e[1], e[2])):
                path = bundle_path(cls, rtn, rel)
                view = scan_view(rel, data) if cls == "release" else data
                write_new(out, path, view, written)          # a release record first as the scan reads it, its plan tokens masked
                if view is not data:
                    masked.append((path, data))
                entry = {"path": path, "sha256": sha256_bytes(data), "bytes": len(data), "class": cls, "root": rtn, "rel": rel}
                if cls == "library":
                    entry["mode"] = mode
                files.append(entry)
            for name, data in (("handoff.json", hj), ("handoff.md", hm)):
                write_new(out, name, data, written)
                files.append({"path": name, "sha256": sha256_bytes(data), "bytes": len(data), "class": "handoff", "root": None, "rel": None})
            self.secret_scan(out)
            for path, data in masked:                          # the scan passed: each release record's own bytes, as the manifest's sha256 says
                fd = os.open(os.path.join(out, path), os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
            refs = self.repo_refs()
            bundled, prereq = set(), []
            if refs:
                bpath = os.path.join(out, "repo.bundle")
                written.append(bpath)
                r = subprocess.run(["git"] + GIT_SAFE + ["-C", self.repo, "bundle", "create", bpath] + [r for r, _ in refs]
                                   + (['--not'] + self.exclude if self.exclude else []),
                                   capture_output=True, stdin=subprocess.DEVNULL, env=git_env(), timeout=3600)
                if r.returncode == 0 and os.path.isfile(bpath):
                    os.chmod(bpath, 0o600)
                    heads = git(self.repo, "bundle", "list-heads", bpath, check=True)
                    bundled = {ln.split()[1] for ln in heads.splitlines() if len(ln.split()) == 2}
                    prereq = bundle_prerequisites(bpath)
                    fd = os.open(bpath, os.O_RDONLY | os.O_NOFOLLOW)
                    try:
                        digest, n = sha256_fd(fd)
                    finally:
                        os.close(fd)
                    files.append({"path": "repo.bundle", "sha256": digest, "bytes": n, "class": "repo", "root": "REPO", "rel": ""})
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
                   "remote": {"name": self.remote_name if self.remote_name and ID_RE.match(self.remote_name) else None,
                              "verified": self.verified, "prerequisites": prereq},
                   "placeholders": self.placeholders,
                   "audit": self.audit, "not_copied": [{"what": w, "why": y} for w, y in NEVER], "left_out": self.left,
                   "steps": [{"name": n, "rule": RULE[n], "files": counts[n] if n != "repo" else len(refs), "done": False, "at": None} for n in STEP_NAMES]}
            text = checked(doc)
            leak = machine_strings([text.encode(), hj, hm] + [d for c, _, rel, d, _ in self.entries if c == "answers" or rel.endswith(".enabled")],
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
        if not self.verified:
            print("qargi: note: the remote %s could not be asked: the bundle takes for granted the commits of its remote-tracking refs (manifest left_out)"
                  % (self.remote_name or "(none)"), file=sys.stderr)
        return doc


def path_answer_ok(names, v, home, repo):
    """True when the path answer at NAMES with the value v (placeholders expanded) may travel: no `..` component anywhere; the repo tier's path
    relative to the repository; any other one relative (to the repository), or absolute below HOME/memory or the repository REPO, by its written
    form and by its real path (a link out of them does not count). The one rule of both sides: export refuses any other (lead-state-unportable),
    import refuses it in a bundle (lead-state-entry-refused, answer-path)."""
    if ".." in v.replace("\\", "/").split("/"):
        return False
    p = os.path.expanduser(v) if v.startswith("~") else v
    if names == REPO_TIER:
        return not os.path.isabs(p) and not v.startswith("~")
    if not os.path.isabs(p):
        return True
    tops = [os.path.join(home, "memory"), repo]
    return any(below(os.path.normpath(p), os.path.normpath(t)) for t in tops) and any(below(os.path.realpath(p), os.path.realpath(t)) for t in tops)


def untransferable(obj):
    """Takes out of the answers obj, in place, what never travels with a bundle, in either direction (export and import apply this one rule): the
    seat marker marshal.seat, the push grant lead.push, every value whose key names a secret (drop_secret_keys) and the user information of every
    URL (strip_userinfo). Returns [(what, why)], one for each taken out, in that order."""
    out = []
    if not isinstance(obj, dict):
        return out
    m = obj.get("marshal")
    if isinstance(m, dict) and "seat" in m:
        del m["seat"]
        out.append(("the answer marshal.seat (the seat marker)", "only the broker writes it (lead-seat R16): the new seat has its own, and an import never carries one"))
    lead = obj.get("lead")
    if isinstance(lead, dict) and "push" in lead:
        del lead["push"]
        out.append(("the answer lead.push (the push grant: its credential file and vault)",
                    "a managed lead holds no push key and no hosting token (lead-seat R101): the new seat's grant is issued again (qargi lead grant)"))
    for ptr in drop_secret_keys(obj):
        out.append(("the answer %s" % ptr, "its key names a secret (token, secret, password, authorization, credential): its value is never copied"))
    for ptr in strip_userinfo(obj):
        out.append(("the user information of the URL %s" % ptr, "a URL's user information can hold a credential: the bundle has the URL without it"))
    return out


def leaves(obj, names=()):
    """[(names, value)] of every value of obj that is no object with keys (a string, a number, a list, an empty object), in document order."""
    if isinstance(obj, dict) and obj:
        return [x for k, v in obj.items() for x in leaves(v, names + (k,))]
    return [(names, obj)] if names else []


ABSENT = object()


def value_at(obj, names):
    for n in names:
        if not isinstance(obj, dict) or n not in obj:
            return ABSENT
        obj = obj[n]
    return obj


def shown(v):
    """A value of an answer as a line of the plan shows it, whole: its JSON, with every character a line never shows written as an escape."""
    t = json.dumps(v, ensure_ascii=False)
    return "".join(("\\u%04x" % ord(c) if ord(c) <= 0xFFFF else "\\U%08x" % ord(c)) if unsafe_char(c) else c for c in t)


def dotted(names):
    return ".".join(str(n) for n in names)


def drop_secret_keys(obj, ptr=""):
    """Removes, in place, every value whose key names a secret (lib/transfer.py SECRET_KEY: a name is kept by nobody, a value never travels) that
    is a non-empty plain value; returns their pointers."""
    out = []
    if isinstance(obj, dict):
        for k in list(obj):
            p = ptr + "/" + ptr_part(k)
            v = obj[k]
            if SECRET_KEY.search(k) and v not in (None, "", False, [], {}) and not isinstance(v, (dict, list)):
                del obj[k]
                out.append(p)
            else:
                out += drop_secret_keys(v, p)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += drop_secret_keys(v, ptr + "/" + str(i))
    return out


def strip_userinfo(obj):
    """Takes the user information out of every URL of obj, in place; returns their pointers."""
    out = []
    for ptr, s in strings(obj):
        if USERINFO_RE.match(s):
            node, key = ptr_walk(obj, ptr)
            node[key] = USERINFO_RE.sub(r"\1", s)
            out.append(ptr)
    return out


# The fields of the release records that hold a plan token (12 hex digits of a sha256: lib/lib.sh plan_token), each by its exact place: the cut's
# token, start_token and the own_plan of each done step (lib/release.sh), a finish intent's ctx.prep_token. A token is no secret (it is the digest
# of a plan text), but twelve hex digits under a key named token can read as one to the secret scan; the receipt (P-V.owner.json) holds none.
TOKEN_FIELDS = ((re.compile(r"state/release/[^/]+\.cut\.json"), (("token",), ("start_token",), ("done", "*", "own_plan"))),
                (re.compile(r"state/finish-intent/[^/]+\.json"), (("ctx", "prep_token"),)))
PLAN_TOKEN = re.compile(r"[0-9a-f]{12}")
TOKEN_MASK = "0" * 12
JSON_LAYOUTS = (lambda o: json.dumps(o, indent=2, ensure_ascii=False) + "\n",                 # as jq writes a record
                lambda o: json.dumps(o, separators=(",", ":"), ensure_ascii=False) + "\n",    # as jq -c writes one
                lambda o: json.dumps(o, indent=1, ensure_ascii=False) + "\n")


def scan_view(rel, data):
    """The bytes the export's secret scan reads for the file rel: for a release record, the plan token of each field of TOKEN_FIELDS (by its exact
    place, a value of 12 hex digits only) masked, laid out as the record was (jq's layout, compact or one-space); every other byte, the same value
    in any other field included, is scanned. A record that no layout of JSON_LAYOUTS writes back byte for byte from its parsed object (another
    layout, a key given twice, whose first value the parse drops, any byte the parse does not keep) is scanned as it is, unmasked: a masked view
    of it would hide bytes. Any other file, and a record with no such token, is data itself."""
    fields = next((f for r, f in TOKEN_FIELDS if r.fullmatch(rel)), None)
    if not fields:
        return data
    try:
        obj = json.loads(data)
    except (ValueError, UnicodeError):
        return data
    if not isinstance(obj, dict):
        return data
    layout = next((d for d in JSON_LAYOUTS if d(obj).encode() == data), None)
    if layout is None:
        return data
    hit = []

    def mask(node, names):
        if not isinstance(node, dict):
            return
        head, rest = names[0], names[1:]
        for k in (list(node) if head == "*" else [head] if head in node else []):
            if rest:
                mask(node[k], rest)
            elif isinstance(node[k], str) and PLAN_TOKEN.fullmatch(node[k]):
                node[k] = TOKEN_MASK
                hit.append(k)
    for f in fields:
        mask(obj, f)
    return layout(obj).encode() if hit else data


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

class Item:
    """What an import does with one file entry: the target, the bytes and mode it writes, the action (write, same, merge, extend, kept,
    withheld, left: not written, named in the plan and the record), for a history the lines it adds, and the parts of the file it leaves out
    [(what, why)] (the lines of a history that are no entry of its kind)."""
    def __init__(self, f, target, want=b"", action="write", mode=0o600, lines=None, why="", left=(), files=None):
        self.f, self.target, self.want, self.action, self.mode, self.lines, self.why = f, target, want, action, mode, lines, why
        self.left = list(left)
        self.files = files       # the whole ledger: [(entry, bytes)] it writes as one directory (write_ledger), HEAD last; None for one file


class LedgerLook(Export):
    """The ledger part of an export, for move-check."""
    def __init__(self, a):
        self.a, self.entries, self.left = a, [], []

    def read_file(self, path, shown):
        got = super().read_file(path, shown)
        return got and (b"", got[1])


class Import:
    def __init__(self, a):
        self.a = a
        self.verb = VERB_IMPORT
        self.dir = os.path.abspath(a.dir)
        self.project = None

    def bad_manifest(self, why):
        refuse("lead-state-manifest-invalid", [("verb", self.verb), ("why", why)], self.verb)

    def entry_refused(self, path, why):
        refuse("lead-state-entry-refused", [("verb", self.verb), ("path", clean(path)[:200] or "?"), ("why", why)], self.verb, self.project)

    def conflict(self, what):
        refuse("lead-state-conflict", [("verb", self.verb), ("path", clean(what)[:200] or "?")], self.verb, self.project)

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
        if "import" in d or "plan" in d or "token" in d:
            self.bad_manifest("kind")                 # the record of an import, or a manifest carrying a plan, is no bundle's manifest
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
            if f.get("mode") == "0700" and f["class"] != "library":
                self.entry_refused(p, "outside-class")   # only a pack's file carries the executable bit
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
        by_path = {f["path"]: f for f in d["files"]}
        for x in d.get("placeholders") or []:
            f = by_path.get(x["path"])
            if f is None or not (f["class"] == "answers" or (f["class"] == "marshal" and f["rel"].endswith(".enabled"))):
                self.bad_manifest("placeholders")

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
        """The bytes of a listed file, checked against its length and sha256 (read without following a link). repo.bundle is hashed as a stream
        and not held: None."""
        p = os.path.join(self.dir, f["path"])
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            refuse("lead-state-digest-mismatch", [("verb", self.verb), ("path", clean(f["path"])[:200])], self.verb, self.project)
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                self.entry_refused(f["path"], "not-a-file")
            if f["class"] == "repo":
                digest, n = sha256_fd(fh.fileno())
                data = None
            else:
                data = fh.read(FILE_MAX + 1)
                digest, n = sha256_bytes(data), len(data)
        if n != f["bytes"] or digest != f["sha256"]:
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
        if in_member_run(self.repo):
            refuse("lead-state-member-run", [("verb", self.verb)], self.verb, self.project)
        self.roots = Roots(self.a.conf, self.a.state, self.repo, work_of(self.repo))

    # -- targets and what is there
    def checked_target(self, f, t, base):
        """t, once it is below base with no link on the way and no file of another kind there."""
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

    def target(self, f):
        """The absolute target of a file entry, checked: below its base, no link on the way."""
        return self.checked_target(f, self.roots.target(f["root"], f["rel"]), self.roots.base_of(f["root"], f["rel"]))

    def archive_dir(self):
        return os.path.join(self.roots.state, "lead-state", "imported", self.digest[:16])

    def archive_target(self, f):
        """Where a record of the releases goes: below the import's own archive, where no release verb reads it."""
        return self.checked_target(f, os.path.join(self.archive_dir(), f["rel"][len("state/"):]), self.roots.state)

    def expanded(self, f, data):
        """The JSON object of an answers or switch file with the placeholders the manifest names replaced by this side's roots; a placeholder
        anywhere else stays as it is written."""
        try:
            obj = json.loads(data)
        except ValueError:
            self.entry_refused(f["path"], "not-json")
        if not isinstance(obj, dict):
            self.entry_refused(f["path"], "not-json")
        for x in self.doc.get("placeholders") or []:
            if x["path"] != f["path"]:
                continue
            node, key = ptr_walk(obj, x["pointer"])
            if node is not None and isinstance(node[key], str):
                node[key] = self.roots.expand(node[key])
        return obj

    def have(self, t):
        try:
            fd = os.open(t, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        except OSError:
            self.conflict(t)
        with os.fdopen(fd, "rb") as fh:
            return fh.read(FILE_MAX + 1)

    def create_item(self, f, t, want, mode=0o600):
        """write where nothing is, same where the same bytes are, kept where this seat's file differs (named in the record)."""
        have = self.have(t)
        if have is None:
            return Item(f, t, want, "write", mode)
        if have == want:
            return Item(f, t, want, "same", mode)
        return Item(f, t, want, "kept", mode, why="this seat's file differs: kept, never written over")

    # -- the plan: what each entry does, decided on what this seat holds now
    def plan_answers(self, f, data, T):
        P = self.project
        t = self.target(f)
        doc = self.expanded(f, data)
        lines = []
        dropped = untransferable(doc)                       # the rule export applies: no seat marker (R16), push grant (R101), secret or URL user information
        for names in PATH_KEYS + (REPO_TIER,):
            v = get_in(doc, names)
            if isinstance(v, str) and names != ("repo", "path") and not path_answer_ok(names, v, self.roots.home, self.repo):
                self.entry_refused("%s: %s" % (f["path"], ".".join(names)), "answer-path")
        if not isinstance(doc.get("repo"), dict):
            doc["repo"] = {}
        doc["repo"]["path"] = self.repo                     # the answers name the repository the refs go into, never another
        stored = answers_of(self.a.conf, P)
        if stored is None and os.path.lexists(t):
            self.conflict(t)                                # a stored answers file that is no JSON object: the owner looks at it first
        key = "config/projects/%s.json" % P
        _, refused = T.check_ids({key: (json_bytes(doc), P)}, ["config"], [P])     # the bundle's own id, before the seat's values are kept
        if refused:
            code, pairs, proj = refused
            refuse(code, pairs, self.verb, proj)
        if stored is not None:
            sp = repo_of(stored)
            if sp and os.path.realpath(sp) != os.path.realpath(self.repo):
                self.conflict("%s: repo.path" % t)
            merged = merge_keep(stored, doc, "", [])
        else:
            merged = doc
        arch = {key: (json_bytes(merged), P)}
        hits = T.gate_answers(arch)
        gated = json.loads(arch[key][0])
        held_m = stored.get("marshal") if isinstance(stored, dict) and isinstance(stored.get("marshal"), dict) else {}
        T._held_exact(gated, ["marshal", "seat"], held_m)
        ids, refused = T.check_ids({key: (json_bytes(gated), P)}, ["config"], [P])
        if refused:
            code, pairs, proj = refused
            refuse(code, pairs, self.verb, proj)
        if ids:
            gated = json.loads(ids[key][0])
        want = json_bytes(gated)
        if stored is None:
            act = "write"
        elif json.loads(json_bytes(stored)) == gated:
            act = "same"
        else:
            act = "merge"
        self.effective = gated
        for _, keys in hits:
            for k in keys:
                lines.append("  held: %s (%s): this seat's value stays, the bundle's is not taken" % (k, held_why(k, T, T.trailer_rule_on(key))))
        for what, why in dropped:
            if what.startswith("the answer marshal.seat"):
                lines.append("  held: marshal.seat (the seat marker: only the broker writes it; the bundle's is not taken)")
            else:
                lines.append("  dropped: %s (%s)" % (what, why))
        lines += answer_changes(stored if isinstance(stored, dict) else {}, gated)
        return Item(f, t, want, act), ["  %s: %s; repo.path: %s" % (rel_shown(f), act, self.repo)] + lines

    def plan_library(self, entries, T):
        """The library's entries with the rules of qargi import: no transaction file, no medium or generator, origins marked restored, approvals and
        seals withheld unless this seat holds the same, acceptances withheld unless held, links merged; a pack file that differs is kept."""
        items, lines = [], []
        if not entries:
            return items, lines
        archive = {f["rel"]: (data, None, f.get("mode") == "0700") for f, data in entries}
        with transfer_stop("name-clash", self.verb, self.project):
            T.refuse_clashes(archive)
        with transfer_stop("record-invalid", self.verb, self.project):
            planned, marked = T.mark_restored(archive)
            planned, withheld = T.withhold_approvals(planned)
        with transfer_stop("acceptances-invalid", self.verb, self.project):
            planned, unaccepted = T.withhold_acceptances(planned)
        for f, _ in entries:
            rel = f["rel"]
            t = self.target(f)
            want, mode = planned[rel][0], (0o700 if planned[rel][2] else 0o600)
            if rel == "config/packs/links.json":
                it, ll = self.plan_links(f, t, want)
                items.append(it)
                lines += ll
                continue
            it = self.create_item(f, t, want, mode)
            sealed = self.sealed_pack(rel) if it.action == "write" else None
            if sealed:                                 # a file added to an approved pack would change what was approved, unseen
                it = Item(f, t, want, "left", mode, why="%s is %s on this seat: a file added to it would change what was approved; add it by hand and %s it "
                          "again (qargi %s seal %s)" % (sealed[0], sealed[2], "seal" if sealed[2] == "sealed" else "approve", sealed[1], sealed[3]))
            items.append(it)
        for k in sorted(withheld):
            if T.PROVIDER_RECORD.match(k):
                lines.append("  seal withheld: %s (seal it here: qargi provider seal %s)" % (k, k.split("/")[3]))
            else:
                lines.append("  approval withheld: %s (approve it here: qargi %s seal %s)" % (k, "skill" if k.split("/")[2] == "skills" else "tool",
                                                                                             pack_name(k)))
        if unaccepted:
            lines.append("  acceptances withheld: %d of config/packs/accepted.json (accept here: qargi skill accept PROJECT NAME)" % unaccepted)
        if marked:
            lines.append("  pack origins marked restored: %d (confirm one here: qargi skill|tool update NAME --set-origin URL --ref REF)" % len(marked))
        return items, lines

    def sealed_pack(self, rel):
        """(what, the verb's kind, approved|sealed, NAME) of the pack of this seat a library file rel would be added to, when this seat holds that
        pack approved (a skill's or a tool's record with its sha256) or sealed (a provider, catalog or extension pack's record: lib/provider.py
        seal_state reads it so); None for a record itself, a file of no pack, or a pack this seat does not hold so."""
        parts = rel.split("/")
        packs = os.path.join(self.roots.conf, "packs")
        if len(parts) >= 5 and parts[2] in ("skills", "providers") and parts[4:] != [".pack.json"]:
            name = parts[3]
            record = os.path.join(packs, parts[2], name, ".pack.json")
            what, kind = ("the skill %s" % name, "skill") if parts[2] == "skills" else ("the provider pack %s" % name, "provider")
        elif len(parts) == 4 and parts[2] == "tools" and parts[3].endswith(".json") and not parts[3].endswith(".pack.json") and len(parts[3]) > 5:
            name = parts[3][:-len(".json")]
            record = os.path.join(packs, "tools", name + ".pack.json")
            what, kind = "the tool %s" % name, "tool"
        else:
            return None
        try:
            fd = os.open(record, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as fh:
                d = json.loads(fh.read(FILE_MAX + 1))
        except (OSError, ValueError, UnicodeError):
            return None
        if not isinstance(d, dict) or not isinstance(d.get("sha256"), str) or not d["sha256"]:
            return None
        if kind == "provider":
            return None if d.get("sealed") is False else (what, kind, "sealed", name)
        return what, kind, "approved", name

    def plan_links(self, f, t, want):
        """links.json: this seat's links stay, the bundle's that this seat lacks are added; every added link is named in the plan."""
        try:
            theirs = json.loads(want)
        except ValueError:
            self.entry_refused(f["path"], "not-json")
        if not (isinstance(theirs, dict) and isinstance(theirs.get("links"), list)):
            self.entry_refused(f["path"], "not-json")
        have = self.have(t)
        mine = None
        if have is not None:
            try:
                mine = json.loads(have)
            except ValueError:
                mine = None
            if not (isinstance(mine, dict) and isinstance(mine.get("links"), list)):
                return Item(f, t, want, "kept", why="this seat's links.json is not what qargi writes: kept"), []
        base = mine["links"] if mine else []
        add = [x for x in theirs["links"] if x not in base]
        lines = ["  link to add: %s" % link_text(x) for x in add]
        if mine is None:
            return Item(f, t, json_bytes(dict(theirs)), "write"), lines
        if not add:
            return Item(f, t, have, "same"), lines
        return Item(f, t, json_bytes(dict(mine, links=base + add)), "merge"), lines

    def plan_marshal(self, f, data):
        """The signers, the switch and the accepted marks: authority of this seat's owner. Written only where this seat holds the same file."""
        t = self.target(f)
        want = json_bytes(self.expanded(f, data)) if f["rel"].endswith(".enabled") else data
        have = self.have(t)
        same = have is not None and (have == want or (f["rel"].endswith(".enabled") and json_equal(have, want)))
        if same:
            return Item(f, t, want, "same"), []
        P = self.project
        if f["rel"].endswith(".signers"):
            lines = []
            for ln in data.decode(errors="replace").split("\n"):
                if ln.strip() and not ln.lstrip().startswith("#"):
                    lines.append("  signer withheld: %s (trust it here: qargi marshal signers add --project %s --line %s)" % (clean(ln)[:300], shlex.quote(P), shlex.quote(clean(ln))))
            return Item(f, t, want, "withheld", why="the trusted signers are the owner's (qargi marshal signers add)"), lines
        if f["rel"].endswith(".enabled"):
            try:
                sw = json.loads(want)
            except ValueError:
                sw = {}
            sw = sw if isinstance(sw, dict) else {}
            rem, integ = clean(str(sw.get("remote") or "origin")), clean(str(sw.get("integrity") or "off"))
            # the command a person pastes: every value the bundle chose is one word of the shell (shlex.quote), never a command of its own
            return (Item(f, t, want, "withheld", why="the switch is the owner's (qargi marshal enable)"),
                    ["  switch withheld: remote %s, integrity %s (make it here: qargi marshal enable --project %s --remote %s%s)"
                     % (rem, integ, shlex.quote(P), shlex.quote(rem), "" if integ == "off" else " --integrity " + shlex.quote(integ))])
        try:
            n = len(json.loads(data))
        except (ValueError, TypeError):
            n = 0
        return (Item(f, t, want, "withheld", why="the accepted marks are this seat's (it accepts the shared records again under its own signers)"),
                ["  accepted marks withheld: %d (this seat accepts the shared records again on first sight, under its own signers)" % n])

    def plan_history(self, f, data):
        """The history's lines this seat lacks, each a valid entry of the kind qargi-history-entry of this project; any other line is left out
        and named by its number. The mark of a sign-off (`signoff`, lib/signoff.py) never comes in: its entry does, without it."""
        t = self.target(f)
        have = self.have(t) or b""
        mine = set(have.splitlines())
        good, left = [], []
        for n, ln in enumerate(data.splitlines(), 1):
            if not ln.strip():
                continue
            why = history_problem(ln, self.project)
            if why:
                left.append(("%s line %d" % (f["rel"], n), why))
                continue
            e = json.loads(ln)
            if "signoff" in e and ln not in mine:          # a line this seat holds already is its own, mark and all
                del e["signoff"]
                ln = json.dumps(e, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
                left.append(("%s line %d: the mark of a sign-off" % (f["rel"], n), "a sign-off counts on the seat whose qargi feature review wrote it; the entry comes in without it"))
            good.append(ln)
        add = [ln for ln in good if ln not in mine]
        act = "same" if not add else ("write" if not os.path.lexists(t) else "extend")
        return Item(f, t, b"".join(ln + b"\n" for ln in good), act, lines=add, left=left)

    def plan_record(self, f, data, me):
        """A local record of the marshal (state/features/P-NAME.json): imported only when it is one by the store's own rules (marshal_store
        local_r2 and sane, the feature name); a record whose lead is this seat's lead (me: its lead id and instance id) comes in without its
        lead and lease, so the import never makes this seat the lead of a feature. The plan's line names the record's lead id and status as the
        bundle has them. -> (Item, the lines of the plan)."""
        MS = load_lib("marshal_store")
        name = f["rel"][len("state/features/%s-" % self.project):-len(".json")]
        try:
            rec = json.loads(data.decode("utf-8"))
        except (UnicodeError, ValueError):
            rec = None
        why = None
        if not MS.NAME_RE.match(name) or len(name) > 40:
            why = "its name is not a feature name"
        elif not isinstance(rec, dict) or not MS.local_r2(rec):
            why = "not a local record of the marshal of this release (record 2, a lead with an instance and no user or host)"
        else:
            why = MS.sane(rec)
        if why:
            return Item(f, self.target(f), data, "left", why=why), []
        ld = MS.lead_of(rec)
        who = "lead %s, status %s" % (clean(str(ld.get("id")))[:128] if ld else "none", clean(str(rec.get("status", "none")))[:40])   # as the bundle has them
        note = ""
        if ld and ((me["lead"] and ld.get("id") == me["lead"]) or (me["instance"] and ld.get("instance") == me["instance"])):
            rec["lead"] = None
            rec.pop("renewed_at", None)
            data = (json.dumps(rec, indent=1) + "\n").encode("utf-8")      # the form of marshal_store write_local
            note = " (it names this seat's lead %s: imported without its lead and lease, so the feature has none here)" % clean(str(ld.get("id")))[:128]
        it = self.create_item(f, self.target(f), data)
        return it, ["  record %s (%s): %s%s" % (name, who, it.action, note)]

    def plan_ledger(self, entries):
        """The files of the gate's ledger (state/check-records/check-record-2/...), all or nothing: the records, the logs and HEAD
        come in as one item, and only when this seat holds no ledger (ledger_held) and the whole ledger verifies (ledger_problem: every record of
        every key directory as qargi gate verifies a key directory, against CHECK_RECORD_TRUST or the trust set of a base commit this repository held
        before the bundle was fetched; the chain of the whole ledger and its HEAD as the gate's audit reads them). Otherwise the whole ledger is left
        out with one line of the plan, so no partial ledger (records without HEAD, a HEAD without its records) can result. A file outside the
        layout of the ledger, and the lock of a key directory, are left out and named on their own: they are no part of it. -> ([Item], the lines
        of the plan)."""
        CR = load_lib("check_record")
        keyed, files, items, lines = {}, [], [], []
        head = None
        for f, data in entries:
            rel = f["rel"][len(LEDGER_TOP):]
            parts = rel.split("/")
            if len(parts) == 5 and CR.OID_RE.fullmatch(parts[0]) and (parts[1] == "root" or CR.OID_RE.fullmatch(parts[1])) \
                    and CR.HEX64_RE.fullmatch(parts[2]) and CR.ENV_RE.fullmatch(parts[3]):
                if parts[4] == "lock":
                    items.append(Item(f, self.target(f), data, "left", why="the lock of a key directory: no state"))
                    continue
                keyed.setdefault(tuple(parts[:4]), []).append((parts[4], f, data))
                files.append((f, data))
            elif rel == "HEAD":
                head = (f, data)
            else:
                items.append(Item(f, self.target(f), data, "left", why="outside the layout of the ledger (check-record-2/TREE/BASE/DIGEST/ENV/)"))
        if head:
            files.append(head)                         # written last
        if not files:
            return items, lines
        target = self.ledger_dir()
        whole = {"path": "records/" + LEDGER_TOP[len("state/"):], "rel": LEDGER_TOP, "class": "checks"}
        have, why = self.ledger_held(target, files)
        n_rec = n_keys = 0
        if why is None:
            why, n_rec, n_keys, against = self.ledger_problem(CR, keyed, files)
        if why:
            items.append(Item(whole, target, action="left", files=files,
                              why="the whole ledger of qargi gate, %d file(s): %s; a ledger comes in whole or not at all: %s" % (len(files), why, LEDGER_HELP)))
            return items, lines
        items.append(Item(whole, target, action=have, files=files))
        lines.append("  ledger: %d record(s) of %d key director(ies) verified against %s, its chain and HEAD checked: the whole ledger comes in (%d file(s)): %s"
                     % (n_rec, n_keys, against, len(files), have))
        for f, _ in files:
            if CR.REC_NAME_RE.fullmatch(f["rel"].rsplit("/", 1)[-1]):
                lines.append("  ledger record %s: %s" % (f["rel"][len(LEDGER_TOP):], have))
        return items, lines

    def plan_old_ledger(self, entries):
        """The files of version 1 beside the ledger (state/check-records/check-record-1/...), each on its own: written where nothing is, and kept where this
        seat's file differs, since qargi gate goes by the name alone. Nothing here can verify them, and all that one can do is refuse a key."""
        CR = load_lib("check_record")
        self.ledger_dir(OLD_LEDGER_TOP)
        items = []
        for f, data in entries:
            parts = f["rel"][len(OLD_LEDGER_TOP):].split("/")
            t = self.target(f)
            if parts != ["HEAD"] and not (len(parts) == 5 and CR.OID_RE.fullmatch(parts[0]) and (parts[1] == "root" or CR.OID_RE.fullmatch(parts[1]))
                                          and CR.ENV_RE.fullmatch(parts[3]) and OLD_NAME_RE.fullmatch(parts[4])):  # parts[2]: the gate looks below any digest
                items.append(Item(f, t, data, "left", why="outside the layout of the ledger (check-record-1/TREE/BASE/DIGEST/ENV/)"))
            else:
                items.append(self.create_item(f, t, data))
        n = sum(CR.REC_NAME_RE.fullmatch(it.f["rel"].rsplit("/", 1)[-1]) is not None and it.action != "left" for it in items)
        if not n:
            return items, []
        ledger = os.environ.get("GATE_LEDGER")
        if ledger and os.path.abspath(ledger) != os.path.join(self.roots.state, "check-records"):
            then = "but the gate of this seat looks in the ledger GATE_LEDGER names (%s): copy check-record-1 there before the next gate run, or a fail of version 1 is not seen" % clean(ledger)[:200]
        else:
            then = "qargi gate refuses the keys they stand under"
        return items, ["  ledger: %d record(s) of version 1 are taken along, not verified: %s" % (n, then)]

    def ledger_dir(self, top=LEDGER_TOP):
        """The directory of TOP below the state directory, once no link is on the way to it."""
        target = os.path.join(self.roots.state, top[len("state/"):].rstrip("/"))
        shown = "records/" + top[len("state/"):]
        for p in (os.path.dirname(target), target):
            if os.path.islink(p):
                self.entry_refused(shown, "link")
            if os.path.lexists(p) and not os.path.isdir(p):
                self.entry_refused(shown, "not-a-file")
        return target

    def ledger_held(self, target, files):
        """(write or same, None) when this seat holds no ledger (no directory, or one that holds no file but locks: a lock is no state of a ledger,
        and the gate leaves append.lock behind a run that wrote no record) or exactly the bundle's (an import that wrote it and stopped before it
        recorded the step), else (None, why: it says what this seat holds): this seat's ledger is one chain under its own HEAD, and two are never
        merged."""
        ledger = os.environ.get("GATE_LEDGER")
        if ledger and os.path.abspath(ledger) != os.path.dirname(target):
            return None, "this seat's ledger is the one GATE_LEDGER names (%s), not the state directory's" % clean(ledger)[:200]
        found = {}
        if os.path.lexists(target):
            for d, dirs, names in os.walk(target, followlinks=False):
                for n in dirs + names:
                    p = os.path.join(d, n)
                    if os.path.islink(p) or not (os.path.isdir(p) or os.path.isfile(p)):
                        return None, "this seat holds a ledger of its own (%s: a link or a special file, %s)" % (target, clean(os.path.relpath(p, target))[:200])
                    if os.path.isfile(p) and n not in LEDGER_LOCKS:
                        found[os.path.relpath(p, target)] = self.have(p)
        if not found:
            return "write", None
        want = {f["rel"][len(LEDGER_TOP):]: d for f, d in files}
        if found == want:
            return "same", None
        CR = load_lib("check_record")
        recs = [r for r in found if CR.REC_NAME_RE.fullmatch(r.rsplit("/", 1)[-1])]
        more = [r for r in found if r not in recs and r != "HEAD"]
        holds = ", ".join(["%d record(s)" % len(recs) if recs else "no record"] + (["HEAD"] if "HEAD" in found else []) + (["%d other file(s)" % len(more)] if more else []))
        return None, "this seat holds a ledger of its own (%s: %s)" % (target, holds)

    def clear_locks(self, target):
        """Removes the locks (and the directories) of a ledger directory this seat holds with locks only, which ledger_held counts as no ledger and
        the rename of the staged ledger needs gone; anything else there is a conflict (a ledger that appeared meanwhile). Each lock is taken first,
        an exclusive flock that does not wait (the gate holds append.lock and a key directory's lock while it runs, and a reader holds a shared
        one): a lock held by another is a conflict, and nothing is removed until every lock is held here. Only a path whose descriptor is held
        here, and that is still the file held (its device and inode), is unlinked, and only a directory seen while the locks were taken is
        removed: a file or a directory that appeared after (a gate run that made its key directory's lock meanwhile, say) is a conflict and is
        left as it is. A gate run that opened a lock before it was unlinked sees, after its flock, that the path is no longer its file and opens
        it again (lib/check_record.py)."""
        held, seen = {}, set()
        try:
            for d, dirs, names in os.walk(target, followlinks=False):
                seen.update(os.path.normpath(os.path.join(d, n)) for n in dirs)
                for n in names:
                    p = os.path.normpath(os.path.join(d, n))
                    if n not in LEDGER_LOCKS:
                        self.conflict(target)
                    try:
                        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
                    except OSError:
                        self.conflict(target)
                    held[p] = fd
                    if not stat.S_ISREG(os.fstat(fd).st_mode):
                        self.conflict(target)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError:
                        self.conflict(p)

            def same(p):
                fd = held.get(p)
                try:
                    st, have = os.lstat(p), os.fstat(fd) if fd is not None else None
                except OSError:
                    return False
                return have is not None and (st.st_dev, st.st_ino) == (have.st_dev, have.st_ino)
            plan = []
            for d, dirs, names in os.walk(target, topdown=False, followlinks=False):     # nothing is removed before all of it is what was locked
                for n in names:
                    p = os.path.normpath(os.path.join(d, n))
                    if not same(p):
                        self.conflict(p)
                    plan.append((p, False))
                for n in dirs:
                    p = os.path.normpath(os.path.join(d, n))
                    if p not in seen:
                        self.conflict(p)
                    plan.append((p, True))
            for p, is_dir in plan:
                if is_dir:
                    try:
                        os.rmdir(p)
                    except OSError:
                        self.conflict(p)
                elif not same(p):
                    self.conflict(p)
                else:
                    os.unlink(p)
        finally:
            for fd in held.values():
                os.close(fd)

    def ledger_trusted_base(self, base):
        """True when a ref of this repository that the bundle does not name (and none of the import's fetch namespace) reaches the commit BASE: a
        commit this repository held before the bundle was fetched, never one the bundle brought (the import moves only the refs it names)."""
        named = {r["ref"] for r in self.doc["refs"]}
        out = git(self.repo, "for-each-ref", '--contains', base, '--format=%(refname)')
        return bool(out) and any(r and r not in named and not r.startswith(IMPORT_NS) for r in out.splitlines())

    def ledger_problem(self, CR, keyed, files):
        """(why the ledger does not verify, or None, the records, the key directories, the trust it was verified against). Every key directory
        holds only records and logs, at least one record, and every record verifies as qargi gate verifies a key directory
        (lib/check_record.py verify_keydir: its form, its chain, its profile and env and its signature) against CHECK_RECORD_TRUST, else the
        .check-record/ of its base commit, which must be one this repository held before the bundle was fetched (ledger_trusted_base); each log
        NNNN.log is the one the log field of its key's record NNNN+1 names, by sha256 and length (a log no record names is none of the ledger);
        then the chain of the whole ledger and its HEAD pass the gate's audit (check_record.audit)."""
        env_trust = os.environ.get("CHECK_RECORD_TRUST")
        against = "CHECK_RECORD_TRUST" if env_trust else "the trust set of each key's base commit"
        trusts, n_rec = {}, 0

        def trust_of(base):
            if base not in trusts:
                try:
                    if env_trust:
                        trusts[base] = (CR.Trust.from_dir(env_trust), None)
                    elif base is None:
                        trusts[base] = (None, "its key has no base commit, so no trust set (set CHECK_RECORD_TRUST)")
                    elif not self.ledger_trusted_base(base):
                        trusts[base] = (None, "its base commit is not one this repository held before the bundle was fetched (no ref the bundle does not "
                                              "name reaches it), so no trust set is read from it (set CHECK_RECORD_TRUST)")
                    else:
                        trusts[base] = (CR.GitRepo(self.repo).trust(base), None)
                except (CR.UsageError, OSError, ValueError) as e:
                    trusts[base] = (None, "no trust set to verify it against (%s)" % clean(str(e))[:200])
            return trusts[base]
        try:
            for (tree, base, digest, env), fl in sorted(keyed.items()):
                key = "%s/%s/%s/%s" % (tree, base, digest, env)
                odd = sorted(n for n, _, _ in fl if not (CR.REC_NAME_RE.fullmatch(n) or re.fullmatch(r"[0-9]{4}\.log", n)))
                if odd:
                    return "%s/%s is no record or log of a key directory" % (key, odd[0]), 0, 0, against
                trust, no_trust = trust_of(None if base == "root" else base)
                if trust is None:
                    return "the key %s: %s" % (key, no_trust), 0, 0, against
                ent = {n: CR.Entry(n, True, (lambda d=d: d)) for n, _, d in fl if not n.endswith(".log")}
                res = CR.verify_keydir(ent, CR.Ctx(trust, CR.Key(tree, None if base == "root" else base, digest, env), lock="free"))
                if not res.records:
                    return "the key directory %s holds no record" % key, 0, 0, against
                for r in res.records:
                    if not r.valid:
                        return "the record %s/%s does not verify against %s: %s" % (key, r.name, against, clean((r.problems or ["not valid"])[0])[:200]), 0, 0, against
                if res.unexpected or res.repeated:
                    return "the key directory %s is not well formed (%s)" % (key, "; ".join(res.lines()[:-1])[:200]), 0, 0, against
                by_seq = {r.seq: r for r in res.records}
                for n, _, d in sorted(fl, key=lambda x: x[0]):
                    if not n.endswith(".log"):
                        continue
                    r = by_seq.get(int(n[:4]) + 1)                 # the record after the pending one that started the run names its log
                    log = r.obj.get("log") if r is not None and isinstance(r.obj, dict) else None
                    if not isinstance(log, dict):
                        return "%s/%s is named by the log field of no record (a record %04d would)" % (key, n, int(n[:4]) + 1), 0, 0, against
                    if log.get("sha256") != sha256_bytes(d) or log.get("bytes") != len(d):
                        return "%s/%s does not match the log field of its record %s (sha256 and length)" % (key, n, r.name), 0, 0, against
                n_rec += len(res.records)
        except (CR.UsageError, ValueError, KeyError, TypeError) as e:
            return "the ledger cannot be verified (%s)" % clean(str(e))[:200], 0, 0, against
        finally:
            for tr, _ in trusts.values():
                if tr is not None:
                    tr.close()
        broken = ledger_audit(CR, files)
        if broken:
            return "the chain of the whole ledger: %s" % clean(broken[0])[:200], 0, 0, against
        return None, n_rec, len(keyed), against

    def plan_memory(self, f, data, tops):
        """A note of a memory tier: written (create) only inside one of tops, the places this seat's stored answers give; one of another project's
        tier is refused; any other is left out and named. A target outside the project tier is named in the plan by its path."""
        t = self.target(f)
        nt = os.path.normpath(t)
        top = next(((d, tier) for d, tier in tops if below(nt, d)), None)
        if top is None:
            projects = os.path.join(self.roots.home, "memory", "projects")
            if below(nt, projects) and not below(nt, os.path.join(projects, self.project)):
                self.entry_refused(f["path"], "outside-class")   # another project's tier
            return Item(f, t, data, "left", why="no memory tier of this seat's answers holds it: copy it by hand if it is wanted"), []
        it = self.create_item(f, t, data)
        if top[1] == "project":
            return it, []
        return it, ["  outside the project tier (%s): %s: %s" % (top[1], t, it.action)]

    def memory_elsewhere(self, items, tops):
        """On a fresh seat (no stored answers) whose bundle places the project tier elsewhere than this seat's default place: the one line of the
        plan that says how many of its notes are left out and why (each is named too), or []."""
        import tiers
        if answers_of(self.a.conf, self.project) is not None or not isinstance(self.effective, dict):
            return []
        try:
            rows = tiers.resolve(self.effective, self.project)
        except Exception:                      # noqa: BLE001  (answers the tiers module refuses place no tier)
            return []
        loc = next((t.get("location") for t in rows if t.get("tier") == "project" and t.get("kind") == "dir"), None)
        mine = next((d for d, tier in tops if tier == "project"), None)
        if not isinstance(loc, str) or not loc or not mine:
            return []
        loc = os.path.normpath(os.path.abspath(os.path.expanduser(loc)))
        if loc == mine or not below(loc, os.path.join(self.roots.home, "memory")):
            return []
        rel = os.path.relpath(loc, self.roots.home)
        n = sum(1 for it in items if it.action == "left" and below(it.f["rel"], rel))
        if not n:
            return []
        return ["  left out: %d note(s) of the project tier, which the bundle's answers place at %s: a fresh seat takes notes only into its default "
                "project tier (%s), never where a bundle's answers point one; once these answers are stored, copy the notes by hand from %s"
                % (n, rel, mine, os.path.join(self.dir, rel))]

    def memory_tops(self):
        """[(directory or file, tier)] below QARGI_HOME/memory where an import may write a note, from this seat's stored answers alone (never the
        bundle's): the project tier (where they place it, else its default place) and the shared and system tiers only where they place them, and
        the backlog file they name there. A fresh seat, or one whose answers place no tier, takes notes into its project tier only."""
        import tiers
        base = os.path.join(self.roots.home, "memory")
        stored = answers_of(self.a.conf, self.project)
        ans = stored if isinstance(stored, dict) else {}
        mem = ans.get("memory") if isinstance(ans.get("memory"), dict) else {}
        placed = mem.get("tiers") if isinstance(mem.get("tiers"), dict) else {}
        out = []
        try:
            rows = tiers.resolve(ans, self.project)
        except Exception:                      # noqa: BLE001  (answers the tiers module refuses name no tier)
            rows = []
        for t in rows:
            loc, tier = t.get("location"), t.get("tier")
            if t.get("kind") != "dir" or tier == "repo" or not isinstance(loc, str) or not loc or (tier != "project" and tier not in placed):
                continue
            loc = os.path.normpath(os.path.abspath(os.path.expanduser(loc)))
            if below(loc, base):
                out.append((loc, tier))
        bl = (ans.get("backlog") or {}).get("file") if isinstance(ans.get("backlog"), dict) else None
        if isinstance(bl, str) and bl:
            p = os.path.normpath(os.path.abspath(os.path.expanduser(bl)))
            if below(p, base):
                out.append((p, "backlog file"))
        return out

    def plan_refs(self, remote, fetched=False):
        """[(ref, sha, old or None, action)] with action create, same or forward; a ref that moved elsewhere, is checked out, or would be unrelated
        to the remote-tracking branch of its name, is refused. Before the fetch a bundled commit this clone lacks is checked once it is fetched."""
        out = []
        checked_out = set()
        wl = git(self.repo, "worktree", "list", '--porcelain') or ""
        for ln in wl.splitlines():
            if ln.startswith("branch "):
                checked_out.add(ln[len("branch "):].strip())
        for r in self.doc["refs"]:
            ref, sha = r["ref"], r["sha"]
            present = self.has_commit(sha)
            if not present and (fetched or not r["bundled"]):
                refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "commit-absent")], self.verb, self.project)
            have = git(self.repo, "rev-parse", "-q", '--verify', ref + "^{commit}")
            have = have.strip() if have else None
            if have is None:
                if git(self.repo, "rev-parse", "-q", '--verify', ref) is not None:
                    self.conflict(ref)
                act = "create"
            elif have == sha:
                act = "same"
            elif ref in checked_out:
                self.conflict(ref)
            elif present:
                if not is_ancestor(self.repo, have, sha):
                    self.conflict(ref)
                act = "forward"
            else:
                act = "forward"                             # decided once the bundle is fetched
            if present and act != "same" and remote and ref.startswith("refs/heads/"):
                rt = git(self.repo, "rev-parse", "-q", '--verify', "refs/remotes/%s/%s^{commit}" % (remote, ref[len("refs/heads/"):]))
                rt = rt.strip() if rt else None
                if rt and not (is_ancestor(self.repo, rt, sha) or is_ancestor(self.repo, sha, rt)):
                    self.conflict("%s (unrelated to %s/%s)" % (ref, remote, ref[len("refs/heads/"):]))
            out.append((ref, sha, have, act))
        return out

    def has_commit(self, sha):
        t = git(self.repo, "cat-file", "-t", sha)
        return bool(t) and t.strip() == "commit"

    def make_plan(self, done):
        """(items by class, the refs plan, the lines of the plan): decided on what this seat holds now, nothing written."""
        T = transfer(self.a.conf, self.a.state)
        items = {n: [] for n in STEP_NAMES}
        lines = {n: [] for n in STEP_NAMES}
        data = {f["path"]: self.content(f) for f in self.doc["files"] if f["class"] not in ("repo", "handoff") and not done[f["class"]]["done"]}
        self.effective = None
        for f in self.doc["files"]:
            c = f["class"]
            if c != "answers" or done[c]["done"]:
                continue
            it, ll = self.plan_answers(f, data[f["path"]], T)
            items[c].append(it)
            lines[c] += ll
        if not done["library"]["done"]:
            its, ll = self.plan_library([(f, data[f["path"]]) for f in self.doc["files"] if f["class"] == "library"], T)
            items["library"] += its
            lines["library"] += ll
        tops = self.memory_tops()
        me = source_of(self.a.state)                     # this seat's lead id and instance id: a record that names them comes in without its lead
        ledger = [(f, data[f["path"]]) for f in self.doc["files"] if f["class"] == "checks" and not f["rel"].endswith(".jsonl") and not done["checks"]["done"]]
        for top, plan in ((OLD_LEDGER_TOP, self.plan_old_ledger), (LEDGER_TOP, self.plan_ledger)):
            entries = [e for e in ledger if e[0]["rel"].startswith(top)]
            if entries:
                its, ll = plan(entries)
                items["checks"] += its
                lines["checks"] += ll
        for f in self.doc["files"]:
            c = f["class"]
            if c in ("repo", "handoff", "answers", "library") or done[c]["done"] or (c == "checks" and not f["rel"].endswith(".jsonl")):
                continue
            d = data[f["path"]]
            if c == "records":
                it, ll = self.plan_record(f, d, me)
                lines[c] += ll
            elif c == "marshal":
                it, ll = self.plan_marshal(f, d)
                lines[c] += ll
            elif c == "release":
                it = self.create_item(f, self.archive_target(f), d)
                if it.action == "kept":
                    self.conflict(it.target)            # the import's own archive holds another file of that name: it was changed by hand
            elif c == "checks" and f["rel"].endswith(".jsonl"):
                it = self.plan_history(f, d)
            elif c == "memory":
                it, ll = self.plan_memory(f, d, tops)
                lines[c] += ll
            else:
                it = self.create_item(f, self.target(f), d)
            items[c].append(it)
        if not done["memory"]["done"]:
            lines["memory"] += self.memory_elsewhere(items["memory"], tops)
        refs = []
        self.remote = project_remote(self.repo, url_of(self.effective or answers_of(self.a.conf, self.project) or {}))
        if not done["repo"]["done"]:
            if any(r["bundled"] for r in self.doc["refs"]):
                self.verify_bundle()
            refs = self.plan_refs(self.remote)
        return items, refs, lines

    def plan_text(self, items, refs, lines, done):
        src = self.doc["source"]
        out = ["lead state import of %s: the bundle sha256:%s, exported by lead %s of instance %s with qargi %s at %s"
               % (self.project, self.digest, src["lead"] or "unknown", src["instance"] or "unknown", self.doc["tool_version"], self.doc["created"]),
               "into the repository %s (root commit %s); never carried over: the instance id, keys and tokens, plans, grants, the audit log; "
               "no approval, seal, acceptance, signer or switch is taken that this seat does not hold already" % (self.repo, self.doc["root_commit"][:12])]
        for name in STEP_NAMES:
            if done[name]["done"]:
                out.append("step %s: done earlier (%s)" % (name, done[name]["at"]))
                continue
            if name == "repo":
                out.append("step repo (fast-forward): %d ref(s)" % len(refs))
                for ref, sha, old, act in refs:
                    out.append("  %s %s %s%s" % (act, ref, sha[:12], " from %s" % old[:12] if act == "forward" and old else ""))
                continue
            if name == "handoff":
                out.append("step handoff (report): what the new session believes; the note handoff.md of the bundle")
                continue
            its = items[name]
            counts = {}
            for it in its:
                counts[it.action] = counts.get(it.action, 0) + 1
            out.append("step %s (%s): %s" % (name, RULE[name], ", ".join("%d %s" % (counts[k], k) for k in sorted(counts)) or "nothing"))
            if name == "release" and its:
                out.append("  archived as facts in %s: no release verb reads them there (no cut, approval or finish carries over)" % self.archive_dir())
            for it in its:
                if it.action in ("kept", "withheld") and name not in ("marshal",):
                    out.append("  %s: %s (%s)" % (it.action, rel_shown(it.f), it.why))
                elif it.action == "left":
                    out.append("  left out: %s (%s)" % (rel_shown(it.f), it.why))
                elif it.action == "extend":
                    out.append("  extend: %s by %d line(s)" % (rel_shown(it.f), len(it.lines or [])))
                for what, why in it.left:
                    out.append("  left out: %s (%s)" % (what, why))
            out += lines[name]
        return "\n".join(clean_line(x) for x in out) + "\n"

    # -- the record of the import
    def record_path(self):
        return os.path.join(self.roots.state, "lead-state", "import-%s.json" % self.digest[:16])

    def load_record(self):
        p = self.record_path()
        if not os.path.lexists(p):
            rec = json.loads(self.raw)
            rec["import"] = {"bundle": self.digest, "started": iso(), "finished": None, "plans": [], "kept": [], "withheld": [], "left_out": []}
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
        for k in ("plans", "kept", "withheld", "left_out"):
            rec["import"].setdefault(k, [])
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
    def write_item(self, it):
        t = it.target
        os.makedirs(os.path.dirname(t), mode=0o700, exist_ok=True)
        tmp = "%s.qargi-import.%d" % (t, os.getpid())
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, it.mode)
        try:
            os.fchmod(fd, it.mode)
            with os.fdopen(fd, "wb") as fh:
                fh.write(it.want)
            if it.action == "write":
                os.link(tmp, t)              # never over a file that appeared meanwhile
                os.unlink(tmp)
            else:
                os.replace(tmp, t)           # merge: the answers under their lock, links.json under the library's
        except FileExistsError:
            os.unlink(tmp)
            self.conflict(t)
        except BaseException:
            if os.path.lexists(tmp):
                os.unlink(tmp)
            raise

    def write_ledger(self, it):
        """The whole ledger as one directory: every file written (its bytes verified again) into CHECK-RECORD-2.qargi-import.PID beside it, then
        renamed into place, which succeeds only where no ledger is (none, or a directory that holds locks only, which is emptied first): a ledger that appeared meanwhile is a conflict
        and nothing of the bundle's is left in it."""
        os.makedirs(os.path.dirname(it.target), mode=0o700, exist_ok=True)
        stage = "%s.qargi-import.%d" % (it.target, os.getpid())
        os.mkdir(stage, 0o700)
        try:
            for f, _ in it.files:
                data = self.content(f)
                p = os.path.join(stage, f["rel"][len(LEDGER_TOP):])
                os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
                fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
            if os.path.lexists(it.target):
                self.clear_locks(it.target)
            try:
                os.rename(stage, it.target)
            except OSError:
                self.conflict(it.target)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise

    def extend_history(self, it):
        """The history's lines this seat lacks, appended in the bundle's order under the flock of the file (lib/history.py append), never a rewrite."""
        os.makedirs(os.path.dirname(it.target), mode=0o700, exist_ok=True)
        fd = os.open(it.target, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                self.conflict(it.target)
            have = b""
            while True:
                b = os.pread(fd, CHUNK, len(have))
                if not b:
                    break
                have += b
            mine = set(have.splitlines())
            add = [ln for ln in it.want.splitlines() if ln.strip() and ln not in mine]
            if add:
                data = (b"\n" if have and not have.endswith(b"\n") else b"") + b"".join(ln + b"\n" for ln in add)
                while data:
                    n = os.write(fd, data)
                    data = data[n:]
                os.fsync(fd)
            return len(add)
        finally:
            os.close(fd)

    def withdraw_owned_refs(self, it, say):
        """Before the answers are stored: the approved copy of runs.owned_refs goes when they change what it stands on (lib/owned_approval.py withdraw)."""
        O = load_lib("owned_approval")
        try:
            line = O.withdraw(self.project, answers_of(self.a.conf, self.project), json.loads(it.want), self.roots.state)
        except (O.approved_store.Damaged, OSError) as e:
            raise Fail("the approved copy of runs.owned_refs of %s could not be removed (%s): its answers were not stored" % (self.project, e))
        if line:
            say("  " + line)

    def step_files(self, name, items, rec, say):
        n = {}
        for it in items:
            act = it.action
            if it.files is not None:                       # the whole ledger: one directory, or nothing of it
                if act == "write":
                    self.write_ledger(it)
                elif act == "left":
                    rec["import"]["left_out"].append({"what": rel_shown(it.f), "why": it.why})
                n[act] = n.get(act, 0) + 1
                continue
            if it.f["class"] != "repo":
                self.content(it.f)                         # the bytes are verified again right before they are written
            if act in ("write", "merge") and not (name == "checks" and it.f["rel"].endswith(".jsonl")):
                if name == "answers":
                    self.withdraw_owned_refs(it, say)
                self.write_item(it)
            elif act in ("write", "extend"):
                self.extend_history(it)
            elif act == "kept":
                rec["import"]["kept"].append(clean(it.target)[:300])
            elif act == "withheld":
                rec["import"]["withheld"].append({"what": rel_shown(it.f), "why": it.why})
            elif act == "left":
                rec["import"]["left_out"].append({"what": rel_shown(it.f), "why": it.why})
            for what, why in it.left:
                rec["import"]["left_out"].append({"what": what, "why": why})
            n[act] = n.get(act, 0) + 1
        say("step %s: %s" % (name, ", ".join("%d %s" % (n[k], WORD.get(k, k)) for k in sorted(n)) or "nothing to do"))

    def verify_bundle(self):
        """The path of repo.bundle once git verified it against the repository, its heads are exactly the bundled refs of the manifest and its
        prerequisites the ones the manifest names."""
        bundled = {r["ref"]: r["sha"] for r in self.doc["refs"] if r["bundled"]}
        f = next(x for x in self.doc["files"] if x["class"] == "repo")
        self.content(f)
        bpath = os.path.join(self.dir, f["path"])
        rem = self.doc.get("remote") or {}
        if rem and sorted(rem.get("prerequisites") or []) != bundle_prerequisites(bpath):
            refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "heads")], self.verb, self.project)
        for p in rem.get("prerequisites") or []:
            if not self.has_commit(p):
                refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "commit-absent")], self.verb, self.project)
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

    def clean_leftovers(self, items, say):
        """Removes the temporary files a killed import left: NAME.qargi-import.PID next to each file this plan writes (write_item makes them) and
        import-DIGEST.json.PID.tmp next to the records of the imports (save). Only a regular file or a link of that name is removed, never a directory;
        the import's lock is held, so no running import owns one."""
        wanted, ledgers = {}, set()
        for its in items.values():
            for it in its:
                d, base = os.path.split(it.target)
                wanted.setdefault(d, set()).add(base)
                if it.files is not None:
                    ledgers.add(it.target)
        found = []
        for d in sorted(wanted):
            try:
                names = os.listdir(d)
            except OSError:
                continue
            found += [os.path.join(d, n) for n in names if LEFTOVER.fullmatch(n) and LEFTOVER.fullmatch(n).group(1) in wanted[d]]
        own = os.path.join(self.roots.state, "lead-state")
        try:
            found += [os.path.join(own, n) for n in os.listdir(own) if RECORD_TMP.fullmatch(n)]
        except OSError:
            pass
        for p in sorted(found):
            try:
                if stat.S_ISDIR(os.lstat(p).st_mode):
                    if LEFTOVER.fullmatch(p).group(1) not in ledgers:
                        continue
                    shutil.rmtree(p)                   # the staging directory of the ledger a killed import left (write_ledger)
                    say("removed what a killed import left: %s" % p)
                    continue
                os.unlink(p)
            except FileNotFoundError:
                continue
            say("removed what a killed import left: %s" % p)

    def clean_ns(self):
        """Removes every ref of the import's own namespace, the ones a killed import left too."""
        for ln in (git(self.repo, "for-each-ref", '--format=%(refname)', IMPORT_NS) or "").splitlines():
            if ln.startswith(IMPORT_NS):
                git(self.repo, "update-ref", "-d", ln)

    def fetch_bundle(self):
        """The bundled refs fetched into the import's namespace by exact refs; their heads checked. The refs are not made here."""
        bundled = [r for r in self.doc["refs"] if r["bundled"]]
        if not bundled:
            return
        bpath = self.verify_bundle()
        ns = IMPORT_NS + self.digest[:16] + "/"
        specs = ["%s:%s%s" % (r["ref"], ns, r["ref"][len("refs/"):]) for r in bundled]
        r = subprocess.run(["git"] + GIT_SAFE + ["-C", self.repo, "fetch", '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules',
                                                 '--quiet', bpath] + specs,
                           capture_output=True, stdin=subprocess.DEVNULL, env=git_env(), timeout=3600)
        if r.returncode != 0:
            refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "fetch")], self.verb, self.project)
        for b in bundled:
            have = git(self.repo, "rev-parse", "-q", '--verify', ns + b["ref"][len("refs/"):])
            if not have or have.strip() != b["sha"]:
                refuse("lead-state-bundle-invalid", [("verb", self.verb), ("why", "heads")], self.verb, self.project)

    def step_repo(self, refs, say):
        n = {"create": 0, "same": 0, "forward": 0}
        for ref, sha, old, act in refs:
            n[act] += 1
            if act == "same":
                continue
            if git(self.repo, "update-ref", "-m", "qargi lead state import", ref, sha, old or "") is None:
                self.conflict(ref)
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
        imp = rec.get("import") or {}
        for w in imp.get("withheld") or []:
            say("  withheld: %s (%s)" % (w["what"], w["why"]))
        for k in imp.get("kept") or []:
            say("  kept (this seat's file differs, the bundle's was not written): %s" % k)
        for w in imp.get("left_out") or []:
            say("  left out: %s (%s)" % (w["what"], w["why"]))
        say("next: read %s; report what you believe (host, repository, branch and HEAD, the feature tips, who leads, the skills you see) and have it checked against the note before you act;"
            % os.path.join(self.dir, "handoff.md"))
        say("      who leads after a move is the owner's takeover (qargi marshal takeover, a plan token and the owner's words); run qargi marshal status --all")

    def run(self):
        if in_member_run(self.dir, self.a.repo or None, self.a.state, self.a.conf):
            refuse("lead-state-member-run", [("verb", self.verb)], self.verb)
        self.read_manifest()
        self.verify_files()
        self.resolve_repo()
        apply = bool(self.a.plan or self.a.approved)
        out = sys.stderr if self.a.json else sys.stdout                             # with --json standard output is the record alone

        def say(s):
            print(clean_line(s), file=out)
        rec, resumed = self.load_record()
        done = {s["name"]: s for s in rec["steps"]}
        if all(s["done"] for s in rec["steps"]):
            say("the import of this bundle is done (%s): nothing to do" % rec["import"]["finished"])
            self.report(rec, say)                      # a completed import changes nothing: it says again what the session believes
            if self.a.json:
                sys.stdout.write(checked(rec))
            return 0
        if not apply:
            items, refs, lines = self.make_plan(done)
            text = self.plan_text(items, refs, lines, done)
            tok = sha256_bytes(text.encode())[:12]
            apply_line = "qargi lead state import %s%s%s --plan %s --approved " % (shlex.quote(self.dir), " --repo %s" % shlex.quote(self.repo) if self.a.repo else "",
                                                                                   " --json" if self.a.json else "", tok)
            if self.a.json:                              # the plan object of every gated verb (lib/jsonplan.py), not a document of the kind
                JP = load_lib("jsonplan")
                sys.stdout.write(json.dumps({"verb": self.verb, "plan": text, "token": tok, "apply": apply_line + shlex.quote(JP.GO_AHEAD), "exit": 0}, indent=1) + "\n")
            else:
                sys.stdout.write(text)
                print("plan token: %s   (apply with: %s\"...\")" % (tok, apply_line))
            return 0
        if not self.a.approved:
            raise Fail("lead state import needs --approved WORDS (the owner's words) with --plan: run it without --plan for the plan; nothing was changed")
        T = transfer(self.a.conf, self.a.state)
        os.makedirs(os.path.join(self.roots.state, "lead-state"), mode=0o700, exist_ok=True)
        lock = os.open(os.path.join(self.roots.state, "lead-state", ".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Fail("another import is running (the lock %s is held): nothing was changed" % os.path.join(self.roots.state, "lead-state", ".lock"))
            with contextlib.ExitStack() as locks:
                try:
                    locks.enter_context(load_lib("answers_lock").import_held(self.roots.conf))
                    locks.enter_context(load_lib("answers_lock").held(self.roots.conf, self.project))
                except load_lib("answers_lock").LockError as e:
                    raise Fail(str(e))
                if any(f["class"] == "library" for f in self.doc["files"]) and not done["library"]["done"]:
                    os.makedirs(os.path.join(self.roots.conf, "packs"), mode=0o700, exist_ok=True)
                    with transfer_stop("lock", self.verb, self.project):
                        locks.enter_context(T.library_locked(os.path.join(self.roots.conf, "packs"), True))
                rec, resumed = self.load_record()          # read again under the lock
                done = {s["name"]: s for s in rec["steps"]}
                items, refs, lines = self.make_plan(done)  # decided again under the locks: what is applied is what this plan says
                text = self.plan_text(items, refs, lines, done)
                tok = sha256_bytes(text.encode())[:12]
                if not self.a.plan:
                    refuse("plan-missing", [("verb", self.verb), ("token", tok)], self.verb, self.project)
                if self.a.plan != tok:
                    refuse("plan-stale", [("verb", self.verb), ("moved", "unrecorded"), ("token", tok)], self.verb, self.project)
                try:
                    # the audit line first: the owner's words and the bundle's digest are on record before anything of the bundle enters the repository
                    load_lib("procenv").audit("lead-state-import", "project=%s bundle=sha256:%s plan=%s repo=%s" % (self.project, self.digest, tok, self.repo),
                                              approved=self.a.approved, state=self.roots.state)
                    self.clean_leftovers(items, say)
                    self.clean_ns()
                    if not done["repo"]["done"]:
                        self.fetch_bundle()
                        refs = self.plan_refs(self.remote, fetched=True)   # every commit is here now: the refs are checked whole before one is made
                    rec["import"]["plans"].append({"token": tok, "at": iso()})
                    if resumed:
                        say("resuming the import of %s (started %s)" % (self.project, rec["import"]["started"]))
                    self.save(rec)
                    for name in STEP_NAMES:
                        st = done[name]
                        if st["done"]:
                            say("step %s: done earlier (%s)" % (name, st["at"]))
                            continue
                        if name == "repo":
                            self.step_repo(refs, say)
                        elif name == "handoff":
                            self.report(rec, say)
                        else:
                            self.step_files(name, items[name], rec, say)
                        st["done"], st["at"] = True, iso()
                        if name == "handoff":
                            rec["import"]["finished"] = st["at"]
                        self.save(rec)
                finally:
                    self.clean_ns()
            if self.a.json:
                sys.stdout.write(checked(rec))
            return 0
        finally:
            os.close(lock)


WORD = {"write": "written", "merge": "merged", "same": "already there", "kept": "kept (this seat's differ)", "withheld": "withheld", "extend": "extended",
        "left": "left out"}


def json_equal(a, b):
    try:
        return json.loads(a) == json.loads(b)
    except ValueError:
        return False


def history_problem(line, project):
    """Why a line of a bundle's history is no entry of this project's history (the kind qargi-history-entry, its project), or None."""
    try:
        text = line.decode("utf-8")
        found = J.validate(J.registry_path("qargi-history-entry"), text)
    except UnicodeError:
        return "not UTF-8"
    except J.RegistryError as e:
        raise Defect("the kind qargi-history-entry cannot be checked: %s" % e)
    if found:
        return "not an entry of the kind qargi-history-entry (%s %s)" % (found[0][0], clean(found[0].message)[:120])
    if json.loads(text).get("project") != project:
        return "an entry of another project"
    return None


def kept_from_member(names):
    """True when the guard keeps the answer at NAMES from a member (lib/guard.py member_kept_answer, the one predicate of qargi project set), and for
    a key with a dot in it, which no dotted path names alone."""
    return any("." in n for n in names) or load_lib("guard").member_kept_answer(dotted(names)) is not None


def path_answer(names):
    """True for a path answer: PATH_KEYS, and the path of any memory tier (memory.tiers.NAME.path, the repo tier's included)."""
    return names in PATH_KEYS or (len(names) == 4 and names[:2] == ("memory", "tiers") and names[3] == "path")


def canon(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def answer_changes(stored, merged):
    """The lines of the plan that say what the answers MERGED add to or change in STORED (this seat's, {} on a fresh seat), with no cap: each path
    answer (path_answer) and each answer the guard keeps from a member (kept_from_member: the commands, environments and remotes a lead runs, the
    scrub and identity answers, runs, packs, a profile's runtime, a role's tools, the models answers) with its value, and the dotted name of every
    other one. repo.path is the step's own line."""
    lines, added, changed = [], [], []
    for names, v in leaves(merged):
        old = value_at(stored, names)
        if names == ("repo", "path") or (old is not ABSENT and canon(old) == canon(v)):
            continue
        valued = "path" if path_answer(names) else "guarded" if kept_from_member(names) else None    # backlog.file is both: its place is what it says
        if valued and old is ABSENT:
            lines.append("  %s answer to add: %s = %s" % (valued, dotted(names), shown(v)))
        elif valued:
            lines.append("  %s answer to change: %s = %s (this seat's: %s)" % (valued, dotted(names), shown(v), shown(old)))
        elif old is ABSENT:
            added.append(dotted(names))
        else:
            changed.append(dotted(names))
    if added:
        lines.append("  adds the answers this seat lacks: %s" % ", ".join(added))
    if changed:
        lines.append("  changes the answers: %s" % ", ".join(changed))
    return lines


def held_why(key, T, rule_on=False):
    if key == T.REPO_PATH:
        return "the owner's rules of the project ask more: only qargi project set changes its repository, with a plan token and the owner's words"
    if key in T.OWNER_HELD:
        return "an owner answer: only qargi project set and unset change it, with a plan token and the owner's words"
    if key in T.PUSH_HELD:
        return "a push answer: only qargi project set changes it, a widening with a plan token and the owner's words"
    if key in T.REQUEST_HELD:
        return "where the push requests of this seat go and where their answers are read: only qargi project set and unset change it"
    if key in T.CHECK_HELD:
        return "a check of the project: only qargi project set and unset change it, with a plan token and the owner's words"
    if key in T.TRAILER_HELD and rule_on:
        return "the attribution rule is on here: only qargi project set changes it, a weakening with a plan token and the owner's words"
    if key in T.PROVIDER_KEYS:
        return "only qargi provider enable|disable|accept store it, with a plan token and an approval"
    if key in T.OWN_VERB_KEYS:
        return "only %s stores it, with a plan token and an approval" % T.OWN_VERB_KEYS[key]
    return "the lead's own answer, which a bundle does not set"


def pack_name(k):
    parts = k.split("/")
    if parts[2] == "skills":
        return parts[3]
    n = parts[3]
    return n[:-len(".pack.json")] if n.endswith(".pack.json") else n[:-len(".json")] if n.endswith(".json") else n


def link_text(x):
    if not isinstance(x, dict):
        return clean(json.dumps(x))[:200]
    return "%s at scope %s%s%s" % (clean(str(x.get("pack")))[:100], clean(str(x.get("scope")))[:40],
                                   " project %s" % clean(str(x["project"]))[:40] if "project" in x else "",
                                   " role %s" % clean(str(x["role"]))[:40] if "role" in x else "")


def rel_shown(f):
    return f["rel"] if f.get("rel") else f["path"]


def clean_line(s):
    """One line of the plan or the report: every character of UNSAFE_CATEGORIES taken out, a newline and a carriage return included, so text a bundle
    chose can neither start a line of its own nor reorder the line it is in."""
    return clean(s)


# ---- move-check ---------------------------------------------------------------------------------------------------

HELD = ("prepared", "signed", "push-attempted")


def repo_losses(repo, url, lost):
    """What the repository holds that a bundle does not carry: uncommitted changes and stashes, and the tags and other refs the remote does not
    hold, a stale remote-tracking ref, a remote that cannot be asked."""
    if not repo or not toplevel(repo):
        return
    wl = git(repo, "worktree", "list", '--porcelain') or ""
    for ln in wl.splitlines():
        if ln.startswith("worktree "):
            w = ln[len("worktree "):]
            st = git(w, "status", '--porcelain', '--untracked-files=normal')
            if st and st.strip():
                lost.append({"kind": "dirty", "what": "the work tree %s has uncommitted changes (%d path(s))" % (clean(w), len(st.splitlines())),
                             "next": "commit them on a branch, or discard them"})
    stashes = (git(repo, "stash", "list") or "").splitlines()
    if stashes:
        lost.append({"kind": "stash", "what": "%d stash(es) in the repository" % len(stashes), "next": "apply each on a branch and commit it, or drop it (git stash list)"})
    remote = project_remote(repo, url)
    tips = ls_remote(repo, remote) if remote else {}         # no remote: the bundle carries the whole history, and nothing is taken for granted
    if tips is None:
        lost.append({"kind": "remote", "what": "the remote %s cannot be asked (git ls-remote failed)" % remote,
                     "next": "make the remote reachable: a bundle takes for granted what the remote holds, so it is checked against it"})
        return
    out = git(repo, "for-each-ref", '--format=%(refname) %(objectname)') or ""
    for ln in out.splitlines():
        parts = ln.split()
        if len(parts) != 2:
            continue
        ref, sha = parts
        if ref.startswith(("refs/heads/", "refs/qargi/pending/", IMPORT_NS)) or ref == "refs/stash":
            continue
        if ref.startswith("refs/remotes/"):
            rest = ref[len("refs/remotes/"):]
            if not remote or not rest.startswith(remote + "/") or rest.endswith("/HEAD"):
                continue
            want = tips.get("refs/heads/" + rest[len(remote) + 1:])
            if want != sha:
                lost.append({"kind": "remote", "what": "the remote-tracking ref %s is stale (the remote has %s)" % (clean(rest), (want or "no such branch")[:12]),
                             "next": "git fetch --prune %s, then check again" % remote})
            continue
        if tips.get(ref) == sha:
            continue
        if ref.startswith("refs/tags/"):
            lost.append({"kind": "tag", "what": "the tag %s is not on the remote %s" % (clean(ref[len("refs/tags/"):]), remote or "(none)"),
                         "next": "push it to the project's remote, or delete it: a bundle carries no tag"})
        else:
            lost.append({"kind": "ref", "what": "the ref %s is not on the remote %s at that commit" % (clean(ref), remote or "(none)"),
                         "next": "push it, or delete it: a bundle carries only branches and pending release refs"})


REQUEST_RECORD_MAX = 1 << 20


def request_record(path):
    """(the JSON object of a record, None when it is absent; why it cannot be read): a link, a special file, one too large or not JSON is unread."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None, None
    except OSError as e:
        return None, "%s: %s" % (os.path.basename(path), e.strerror or "cannot be opened")
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "%s is not a regular file" % os.path.basename(path)
        data = os.read(fd, REQUEST_RECORD_MAX + 1)
    finally:
        os.close(fd)
    if len(data) > REQUEST_RECORD_MAX:
        return None, "%s is larger than %d bytes" % (os.path.basename(path), REQUEST_RECORD_MAX)
    try:
        rec = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "%s is not JSON" % os.path.basename(path)
    return (rec, None) if isinstance(rec, dict) else (None, "%s is not a JSON object" % os.path.basename(path))


def request_open(state, project, version, kind):
    """(open, closed or unread; " --hotfix" for the tag request of a hotfix's finish, else ""; why unread) of the request for the owner's signature
    in STATE/sign-requests/PROJECT-VERSION-KIND. Open only while the record that the verb taking the signature in reads holds it unused and
    unexpired: for the tag, .request of the finish's record (release or hotfix), state prepared, kind release-tag; for the release files,
    STATE/release/PROJECT-VERSION.sign-request.json. A request with no record, used (used_at) or expired is one no verb takes in: closed."""
    now = iso()
    if kind == "files":
        rec, why = request_record(os.path.join(state, "release", "%s-%s.sign-request.json" % (project, version)))
        if why:
            return "unread", "", why
        if rec is None or rec.get("used_at"):
            return "closed", "", None
        exp = rec.get("expires")
        return ("open" if not isinstance(exp, str) or exp > now else "closed"), "", None
    out, whys = ("closed", ""), []
    for k in ("release", "hotfix"):
        rec, why = request_record(os.path.join(state, "finish-intent", "%s-%s-%s.json" % (project, k, version)))
        if why:
            whys.append(why)
            continue
        req = rec.get("request") if rec else None
        if not isinstance(req, dict) or req.get("kind") != "release-tag" or rec.get("state") != "prepared" or req.get("used_at"):
            continue
        exp = req.get("expires")
        if not isinstance(exp, str) or exp > now:
            out = ("open", " --hotfix" if k == "hotfix" else "")
    if out[0] == "open" or not whys:
        return out[0], out[1], None
    return "unread", "", "; ".join(whys)


RELEASE_VERSION = r"([0-9]+\.[0-9]+\.[0-9]+)"   # the versions qargi release takes (lib/release.sh): the project's name is split off exactly


def move_check(a):
    """{project, ok, lost: [{kind, what, next}], left_out: [{what, why}]}: what a move of the lead would lose now, and what a bundle leaves out."""
    L, RS = load_lib("lead_usage"), load_lib("run_state")
    answers = answers_of(a.conf, a.project) or {}
    repo = repo_of(answers)
    url = url_of(answers)
    lost = []
    for run in RS.open_runs(a.state, repo, url):
        d, slug, role, base, what = run
        lost.append({"kind": "run", "what": "a local run is %s: %s (%s %s on %s)" % (what, clean(d), clean(role), clean(slug), clean(base)), "next": RS.closing(run)})
    for n in L.conflicts(a.state, a.project):
        lost.append({"kind": "merge", "what": "a merge is in conflict (%s under the conflicts directory)" % clean(n),
                     "next": "resolve it and run the same command with --resolved, or abandon it"})
    for what, pid in L.busy(a.state, a.project):
        lost.append({"kind": "suite", "what": "the whole suite is running (%s, pid %d)" % (clean(what), pid), "next": "wait for it to end"})
    import finish_request
    lost += [{"kind": "finish", "what": clean(x.partition(": ")[0]), "next": clean(x.partition(": ")[2] or x)} for x in finish_request.waits(a.state, a.project)]
    d = os.path.join(a.state, "finish-intent")
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        m = re.fullmatch(r"%s-(release|hotfix)-%s\.json" % (re.escape(a.project), RELEASE_VERSION), n)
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
    d = os.path.join(a.state, "sign-requests")
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        m = re.fullmatch(r"%s-%s-(tag|files)" % (re.escape(a.project), RELEASE_VERSION), n)
        if not m or not os.path.isdir(os.path.join(d, n)):
            continue
        ver = clean(m.group(1))
        state, hotfix, why = request_open(a.state, a.project, m.group(1), m.group(2))
        if state == "closed":
            continue
        if state == "unread":
            lost.append({"kind": "release", "what": "not checked: the record of the request for the owner's signature in state/sign-requests/%s cannot be read (%s), "
                                                    "so whether it is open is unknown" % (clean(n), why),
                         "next": "read the record (qargi release status %s%s says what it holds), or remove the request's directory when it is used" % (ver, hotfix)})
            continue
        if m.group(2) == "tag":
            lost.append({"kind": "release", "what": "the request for the owner's signature of the tag of %s is open (state/sign-requests/%s): its signature is taken in on "
                                                    "this seat only" % (ver, clean(n)),
                         "next": "take the signature in first: qargi release sign-tag %s%s --signature FILE" % (ver, hotfix)})
        else:
            lost.append({"kind": "release", "what": "the request for the owner's signature of the release files of %s is open (state/sign-requests/%s): its signature is "
                                                    "taken in on this seat only" % (ver, clean(n)),
                         "next": "take the signature in first: qargi release sign %s --signature FILE" % ver})
    d = os.path.join(a.state, "release")
    for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        m = re.fullmatch(r"%s-%s\.cut\.json" % (re.escape(a.project), RELEASE_VERSION), n)
        if not m:
            continue
        try:
            with open(os.path.join(d, n)) as f:
                cut = json.load(f)
        except (OSError, ValueError):
            continue
        approval = cut.get("approval") if isinstance(cut, dict) else None
        if not isinstance(approval, dict) or not approval.get("words"):
            continue
        steps = cut.get("steps") if isinstance(cut.get("steps"), list) else []
        doneset = cut.get("done") if isinstance(cut.get("done"), dict) else {}
        left = [s for s in steps if isinstance(s, str) and s not in doneset]
        if left:
            lost.append({"kind": "release", "what": "the approved cut of %s has steps not done (%s): its approval stays on this seat" % (clean(m.group(1)), ", ".join(clean(s) for s in left)),
                         "next": "run the steps first (qargi release plan %s shows where the cut is)" % clean(m.group(1))})
    repo_losses(repo, url, lost)
    import tiers
    home = os.path.abspath(PA.root())
    base = os.path.join(home, "memory")
    try:
        rows = tiers.resolve(answers, a.project)
    except Exception:                      # noqa: BLE001
        rows = []
    for t in rows:
        loc = t.get("location")
        if t.get("kind") == "dir" and t.get("tier") != "repo" and isinstance(loc, str) and loc:
            p = os.path.abspath(os.path.expanduser(loc))
            if os.path.isdir(p) and not below(p, base):
                lost.append({"kind": "memory", "what": "the %s memory tier lies outside QARGI_HOME/memory (%s)" % (t.get("tier"), clean(p)),
                             "next": "move it below QARGI_HOME/memory (and the answer memory.tiers.%s.path), or copy it by hand after the move" % t.get("tier")})
    bl = (answers.get("backlog") or {}).get("file") if isinstance(answers.get("backlog"), dict) else None
    if isinstance(bl, str) and bl and os.path.isabs(os.path.expanduser(bl)):
        p = os.path.abspath(os.path.expanduser(bl))
        if not below(p, base) and not (repo and below(p, repo)):
            lost.append({"kind": "memory", "what": "the backlog file lies outside QARGI_HOME/memory and the repository (%s)" % clean(p),
                         "next": "move it there (and the answer backlog.file), or copy it by hand after the move"})
    ledger = os.environ.get("GATE_LEDGER")
    if ledger and os.path.abspath(ledger) != os.path.join(os.path.abspath(a.state), "check-records") and os.path.isdir(ledger):
        lost.append({"kind": "ledger", "what": "the ledger of qargi gate lies outside the state directory (GATE_LEDGER %s)" % clean(ledger),
                     "next": "copy it with the ledger's own means after the move"})
    left = [{"what": w, "why": y} for w, y in not_carried(a.conf, a.state, a.project)]
    if not (ledger and os.path.abspath(ledger) != os.path.join(os.path.abspath(a.state), "check-records")):
        left += [{"what": w, "why": y} for w, y in ledger_strays(a.state)]
        try:
            LedgerLook(a).ledger(a.state)
        except LedgerStop as e:
            lost.append({"kind": "ledger", "what": e.what, "next": e.next})
    return {"project": a.project, "ok": not lost, "lost": lost, "left_out": left}


# ---- the command line ------------------------------------------------------------------------------------------------

def main(argv):
    # flags are single-quoted: tests/test_help.py treats a double-quoted option string as a user-facing option that commands.py must describe;
    # --state, --conf and --repo of export are passed by lib/lead.sh
    p = argparse.ArgumentParser(prog="lead_state.py", allow_abbrev=False)
    p.add_argument("verb", choices=("export", "import", "move-check"))
    p.add_argument("dir", nargs="?")
    p.add_argument('--state', required=True)
    p.add_argument('--conf', required=True)
    p.add_argument('--project', default="")
    p.add_argument('--repo', default="")
    p.add_argument('--out', default="")
    p.add_argument('--plan', default="")
    p.add_argument('--approved', default="")
    p.add_argument('--json', action="store_true")
    try:
        a = p.parse_args(argv)
    except SystemExit:
        return 2
    try:
        if a.verb == "import":
            if not a.dir:
                print("qargi: usage: qargi lead state import DIR [--repo DIR] [--plan TOKEN --approved WORDS] [--json]", file=sys.stderr)
                return 2
            return Import(a).run()
        if a.plan or a.approved:
            print("qargi: --plan and --approved belong to lead state import", file=sys.stderr)
            return 2
        if not PROJECT_RE.fullmatch(a.project):
            print("qargi: which project? Give --project NAME or run this inside its repository", file=sys.stderr)
            return 2
        if answers_of(a.conf, a.project) is None:
            print("qargi: no stored answers for project %s" % clean(a.project), file=sys.stderr)
            return 2
        if a.verb == "move-check":
            r = move_check(a)
            if a.json:
                print(json.dumps(r, indent=1))
            else:
                if r["ok"]:
                    print("nothing would be lost: the lead's state of %s can move (qargi lead state export --out DIR)" % a.project)
                else:
                    print("a move of the lead of %s would lose:" % a.project)
                    for x in r["lost"]:
                        print("  - %s; next: %s" % (x["what"], x["next"]))
                if r["left_out"]:
                    print("a bundle does not carry (the new seat makes its own, or you copy it by hand):")
                    for x in r["left_out"]:
                        print("  - %s: %s" % (x["what"], x["why"]))
            return 0 if r["ok"] else 1
        if not a.out:
            print("qargi: usage: qargi lead state export --out DIR [--project P] [--json]", file=sys.stderr)
            return 2
        import finish_request
        held = finish_request.waits(a.state, a.project)
        if held:
            print("  " + clean(held[0]), file=sys.stderr)
            refuse("finish-request-waits", [], "lead state export", a.project)
        doc = Export(a).run()
        if a.json:
            sys.stdout.write(checked(doc))
        else:
            print("wrote the lead state of %s to %s: %d files, %d refs (%d in repo.bundle); read handoff.md there"
                  % (a.project, a.out, len(doc["files"]), len(doc["refs"]), sum(1 for r in doc["refs"] if r["bundled"])))
        r = move_check(a)
        if not r["ok"]:
            print("qargi: note: a move now would lose %d thing(s) (qargi lead move-check lists them)" % len(r["lost"]), file=sys.stderr)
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

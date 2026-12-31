#!/usr/bin/env python3
"""qargi paths [--project PROJECT] [--json]: everything qargi reads, writes or executes for one project, and every network destination it
contacts, as one document of the kind qargi-paths (lib/kinds/qargi-paths.json), so that a sandbox profile and a network allow-list are built from
data and not from the code. The text form (without --json) lists the same data.

Every entry comes from one table below (PATHS) and from the code's own resolution of the directories: lib/paths.py for the qargi home, the
configuration and the state (lib/lib.sh resolves them the same way), the install record lib/paths.py reads, lib/owner_sig.py for the owner signers
file and the fixed programs, lib/gate.py's defaults for the ledger and the sandbox profiles, the resources of each runtime the project uses
(lib/provider.py, composed with the project's extensions) for the links of the work tree and the memory link, lib/linker.py for the work tree of
the call and lib/checkout_exclude.py for the exclude file git reads. `writers` come from one table of the verbs of the owner's class
(OWNER_WRITES, lead-seat R51); tests/test_paths_json.py holds it against lib/commands.py.

`seated` is true when the project's answers hold the seat marker `marshal.seat` (lead-seat R1, R16): the document then has the entries of the
assignment and projection directories (from the marker), the mirror (the field `mirror` of the seat's assignment, R19) and the spool (R32), the
repository is the clone the assignment names, and `network` is empty, since a managed lead fetches from the mirror. Without a seat `network` has
at most the one https remote of the origin's fetch URL, read only and with no credential; without --project there is no repository, work tree or
network entry. A marker that is present and invalid is never read as unseated (R1, R87): the verb refuses, exit 1.

`forbidden` lists what must not be reachable in a managed lead, each with the check of lead-seat R101 it makes (as the kind's qualification says);
`qargi doctor --managed` checks each by its id from the same list (forbidden(), below).

The verb writes nothing and contacts nothing: every value is read from the environment, the project's answers, the seat's assignment, the install
record and the lead's registry of runs, and git is asked only for what it reads locally (the work tree of the call, the exclude file, the origin's
fetch URL). The document is validated against the kind before it is printed; one that does not validate is a defect (exit 70, nothing printed).

Exit: 0 printed; 1 a stored project whose answers, seat marker, assignment or runtime definition cannot be read; 2 a usage error or a project that
is not stored; 70 a document that does not validate (a defect).

Library: context(project) -> Ctx, document(ctx) -> dict, forbidden(ctx, sysroot="/") -> [dict], OWNER_WRITES, NOT_WRITERS."""
import datetime, glob, json, os, re, shutil, stat, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths as PA  # noqa: E402

KIND = "qargi-paths"
KIND_FILE = os.path.join(HERE, "kinds", KIND + ".json")
ROOT_NAMES = ("QARGI_HOME", "TOOL", "REPO", "WORK", "TMP", "SYSTEM")
SEAT_ROLES = ("assignment-directory", "projection-directory", "mirror", "spool")
PROJECT_RE = re.compile(r"^[a-z][a-z0-9]{0,23}$")
HOST_RE = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$")
ASSIGNMENT_MAX = 8192            # lead-seat R18: an assignment is at most 8 KiB
REGISTRY_MAX = 8 << 20           # lead-seat R31: the registry of runs is read up to 8 MiB
GIT_SECS = 10
USAGE = "usage: qargi paths [--project PROJECT] [--json]"
ACCESS_RANK = {"read": 1, "read-0600": 1, "execute": 2, "write": 3}

SETUP = "qargi's setup makes it when it is missing, which a read-only bind of the configuration refuses: it must exist before the bind"
CONF_NOTE = "bound read only on its own: the configuration is bound file by file, never as one directory"
SKILLS_NOTE = "the runtime's project skills directory (resources.skills.project_dir of its definition); held read-only inside the work tree"
AGENTS_NOTE = "the runtime's project agents directory (resources.agents.project_dir of its definition); held read-only inside the work tree"

# The verbs of the owner's class (lead-seat R51: they write below the configuration, the runtime configuration of the clone or its exclude file)
# and the roles of the entries each writes. `writers` of an entry are the verbs that name its role here, sorted.
_LINKS = ("repository-exclude", "work-skills", "work-agents")
_MEMBERS = ("members", "member-copies") + _LINKS
_ANSWERS = ("projects", "project-answers")
_INSTANCES = ("instances",)
_LIBRARY = ("packs",)
_PROVIDERS = ("packs", "provider-library")
OWNER_WRITES = {
    "agent add": _MEMBERS, "agent refresh": _MEMBERS, "agent remove": _MEMBERS, "agent rename": _MEMBERS,
    "packs link": _LINKS, "packs unlink": _LINKS, "skill link": _LINKS, "skill unlink": _LINKS, "tool link": _LINKS, "tool unlink": _LINKS,
    "project link": _LINKS + ("runtime-memory",), "project unlink": _LINKS + ("runtime-memory",),
    "discover install": _LIBRARY, "packs member-skills": _LIBRARY, "packs seed": _LIBRARY, "packs apply": _LIBRARY,
    "skill accept": _LIBRARY, "skill disable": _LIBRARY, "skill enable": _LIBRARY, "skill import": _LIBRARY, "skill new": _LIBRARY,
    "skill remove": _LIBRARY, "skill seal": _LIBRARY, "skill unaccept": _LIBRARY, "skill update": _LIBRARY,
    "tool disable": _LIBRARY, "tool enable": _LIBRARY, "tool import": _LIBRARY, "tool new": _LIBRARY, "tool remove": _LIBRARY,
    "tool seal": _LIBRARY, "tool update": _LIBRARY,
    "provider accept": _PROVIDERS, "provider disable": _PROVIDERS, "provider enable": _PROVIDERS, "provider import": _PROVIDERS,
    "provider new": _PROVIDERS, "provider remove": _PROVIDERS, "provider seal": _PROVIDERS,
    "cloud set": _ANSWERS, "cloud unset": _ANSWERS, "import": _ANSWERS, "project adopt": _ANSWERS, "project attach": _ANSWERS,
    "project init": _ANSWERS, "project new": _ANSWERS, "project remove": _ANSWERS, "project set": _ANSWERS, "project unset": _ANSWERS,
    "provision apply": _ANSWERS + _INSTANCES,
    "instances budget": _INSTANCES, "instances init": _INSTANCES, "instances normalize": _INSTANCES, "instances refresh-prompt": _INSTANCES,
    "instances remove": _INSTANCES,
    "project profile": ("profiles",),
    "setup": _ANSWERS + _MEMBERS,
    "lead state": _ANSWERS + _PROVIDERS,    # import: the answers of the project, the pack links and the provider library (and the repository and state, which are writable)
    "upgrade": ("install-record", "install-manifests"),
}
# The verbs that take --approved (lib/commands.py) and write no entry of the document that a sandbox binds read only: each with the reason.
# tests/test_paths_json.py checks that every gated verb is in OWNER_WRITES or here, and in only one of them.
_REPO_STATE = "writes the repository, the remote or the state, which a managed lead's sandbox holds writable or not at all"
_CREDENTIALS = "writes the credentials directory of the configuration, which is never in a sandbox (lead-seat R101)"
_MEMORY = "writes a memory tier (the memory entry, writable)"
_CLOUD = "creates or changes cloud resources, which a managed lead does not reach"
NOT_WRITERS = {
    "review merge": _REPO_STATE, "feature merge": _REPO_STATE, "feature verify": _REPO_STATE, "feature finish": _REPO_STATE,
    "marshal takeover": _REPO_STATE, "marshal enable": _REPO_STATE, "marshal signers": _REPO_STATE, "marshal resign": _REPO_STATE,
    "marshal forget": _REPO_STATE, "marshal disable": _REPO_STATE, "marshal key": _CREDENTIALS,
    "branch prune": _REPO_STATE, "push-request looked": _REPO_STATE, "upstream sync": _REPO_STATE, "backlog done": _REPO_STATE,
    "release plan": _REPO_STATE, "release start": _REPO_STATE, "release verify": _REPO_STATE, "release fix": _REPO_STATE,
    "release push": _REPO_STATE, "release finish": _REPO_STATE, "release publish": _REPO_STATE, "release site": _REPO_STATE,
    "env apply": "runs the project's own bootstrap command, which writes what the project's tools write",
    "provision add-reference": _CLOUD,
    "provider attest": "writes the verification records of the state (providers-state, writable)",
    "local clean": _REPO_STATE, "packs check": "with --archive-unmanaged moves files of the work tree into the state's backups",
    "memory init": _MEMORY, "memory move": _MEMORY, "memory split": _MEMORY, "memory merge": _MEMORY, "memory copy": _MEMORY,
    "canon apply": _MEMORY, "canon seed-role": _MEMORY, "canon promote": _MEMORY,
    "credential setup": _CREDENTIALS,
}

# The programs qargi starts: (name, resolution, required, condition, needed_for). A fixed program's candidates are lib/owner_sig.py's.
PROGRAMS = (
    ("bash", "path-search", True, None, "the shell of qargi's verbs"),
    ("bwrap", "path-search", False, "qargi gate run under any sandbox profile but none", "the step sandbox of qargi gate (QARGI_BWRAP, else /usr/bin:/bin)"),
    ("flock", "path-search", True, None, "the locks of the finishing verbs, the ref journal and the records"),
    ("gh", "path-search", False, "the owner's release and finish verbs read a pull request's checks; never in a managed lead, which holds no hosting login (lead-seat R101)",
     "read-only calls of the hosting service's client (auth status, repo view, pr view, pr list, pr checks, release view, release list)"),
    ("git", "path-search", True, None, "every repository operation"),
    ("git", "fixed", True, None, "reading the git objects an owner signature covers"),
    ("gitleaks", "path-search", True, None, "qargi secret-scan, which every finishing verb and the doctor need"),
    ("jq", "path-search", True, None, "the JSON of the shell verbs"),
    ("python3", "path-search", True, None, "the verbs written in Python (3.11 or newer, standard library only)"),
    ("shellcheck", "path-search", False, "development of qargi itself", "the lint gate of shell files"),
    ("ssh", "path-search", False, "the origin is an ssh address; never in a managed lead, which holds no key a remote accepts (lead-seat R101)", "git's transport to an ssh remote"),
    ("ssh-keygen", "path-search", True, None, "the marshal's signatures and the check records"),
    ("ssh-keygen", "fixed", True, None, "verifying the owner's signatures"),
    ("systemd-run", "path-search", False, "the project answer verify.environment has a cpu part", "the transient scope of a whole-suite run"),
    ("timeout", "path-search", True, None, "the bound on a question put to a remote"),
)

NETWORK_RULE = ("qargi in a managed lead contacts no network destination but the entries of `network`: on a seated project it fetches from the seat's mirror, "
                "a local path, and contacts no network destination itself; without a seat it fetches from the one remote of `network`, read only and with no "
                "credential; it pushes nothing and contacts no package index, cloud agent API, model endpoint, upstream remote or research fetch; the runtime's "
                "own model endpoint is the runtime's entry, and the verbs that would contact another destination are not available in a managed lead")

# Each id of the vocabulary of `forbidden.id`, in its order, with the check of lead-seat R101 it makes (None: no numbered check of R101).
QUALIFICATION = (("authority-store", "R101 check 1"), ("credentials-directory", "R101 check 1"), ("owner-keys", None), ("security-key-device", None),
                 ("agent-sockets", None), ("broker-key-agent", "R101 check 2"), ("push-credentials", "R101 check 3"), ("hosting-login", "R101 check 3"),
                 ("cloud-keys", "R101 check 3"), ("trusted-signing-keys", "R101 check 4"), ("owner-signers-writable", None))
# The agent sockets that speak the ssh-agent protocol (broker-key-agent asks them for their keys), and the ones that do not: the gpg agent's, the
# keyring's control and pkcs11 sockets, and the D-Bus session bus, through which the secret service (a keyring) answers.
# the gpg agent of a home other than ~/.gnupg has its sockets in run/user/UID/gnupg/d.HASH/
SSH_AGENT_SOCKETS = ("run/user/*/keyring/ssh", "run/user/*/ssh-agent.socket", "run/user/*/gnupg/S.gpg-agent.ssh", "run/user/*/gnupg/d.*/S.gpg-agent.ssh")
# The files of the lead's ssh directory that hold no key by their name (owner-keys fails on any other readable file there): NAME.pub, known_hosts*,
# and these.
SSH_PUBLIC = ("allowed_signers", "authorized_keys", "config")
OTHER_AGENT_SOCKETS = ("run/user/*/gnupg/S.gpg-agent", "run/user/*/gnupg/S.gpg-agent.browser", "run/user/*/gnupg/S.gpg-agent.extra",
                       "run/user/*/gnupg/d.*/S.gpg-agent", "run/user/*/gnupg/d.*/S.gpg-agent.browser", "run/user/*/gnupg/d.*/S.gpg-agent.extra",
                       "run/user/*/keyring/control", "run/user/*/keyring/pkcs11", "run/user/*/bus")


class Refused(Exception):
    """A stored project whose answers, seat or runtime cannot be read: exit 1 with the message."""


class Ctx:
    """What the document is built from: the project, its answers, the seat, the repository and the work tree of the call."""
    project = answers = marker = assignment = repo = work = None
    seated = False
    repo_source = "answers"


def norm(p):
    """The absolute, normal form of a path (no empty, . or .. component)."""
    p = os.path.normpath(os.path.abspath(p))
    return "/" + p.lstrip("/") if p.startswith("//") else p


def below(path, top):
    """True when path is top or lies below it."""
    return path == top or path.startswith(top.rstrip("/") + "/")


def git(cwd, *args):
    """(returncode, stdout) of a git command that reads only, or (None, '') when git cannot be run."""
    try:
        r = subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, timeout=GIT_SECS, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.TimeoutExpired):
        return None, ""
    return r.returncode, r.stdout


def read_small(path, limit):
    """The text of a regular file opened without following a link at its last component, at most limit bytes; None when it cannot be read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, limit + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    return None if len(data) > limit else data.decode("utf-8", "replace")


def is_abs_normal(v):
    return isinstance(v, str) and v.startswith("/") and "\0" not in v and norm(v) == v


def seat_marker(answers, project):
    """The seat marker {mode, assignment_dir, projection_dir} of the answers, None when they hold none (unseated); Refused for a marker that is
    present and invalid (lead-seat R1): it is never read as unseated."""
    m = answers.get("marshal")
    if not isinstance(m, dict) or "seat" not in m:
        return None
    s = m["seat"]
    if not isinstance(s, dict) or s.get("mode") != "managed" or not all(is_abs_normal(s.get(k)) for k in ("assignment_dir", "projection_dir")):
        raise Refused("the seat marker marshal.seat of project %s is invalid (lead-seat R1: an object with mode managed and the absolute paths "
                      "assignment_dir and projection_dir); a marker that is present is never read as unseated, so nothing is printed" % project)
    return s


def assignment_of(marker, project):
    """The seat's assignment record (lead-seat R19) as a dict, read from the assignment directory of the marker; Refused when it is missing,
    unreadable or names no mirror, since a seated document names the mirror."""
    path = os.path.join(marker["assignment_dir"], project + ".json")
    text = read_small(path, ASSIGNMENT_MAX)
    try:
        doc = json.loads(text) if text is not None else None
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or not is_abs_normal(doc.get("mirror")):
        raise Refused("the seat's assignment %s cannot be read or names no mirror (lead-seat R19), so the mirror a seated project fetches from "
                      "cannot be named; nothing is printed" % path)
    return doc


def context(project, cwd=None):
    """The Ctx of a call: project None for the document without --project. Refused when a stored project cannot be read."""
    ctx = Ctx()
    if project is None:
        return ctx
    ctx.project = project
    path = os.path.join(PA.conf(), "projects", project + ".json")
    text = read_small(path, 1 << 20)
    try:
        answers = json.loads(text) if text is not None else None
    except ValueError:
        answers = None
    if not isinstance(answers, dict):
        raise Refused("the answers of project %s (%s) cannot be read" % (project, path))
    ctx.answers = answers
    ctx.marker = seat_marker(answers, project)
    ctx.seated = ctx.marker is not None
    repo = (answers.get("repo") or {}).get("path") if isinstance(answers.get("repo"), dict) else None
    if ctx.seated:
        ctx.assignment = assignment_of(ctx.marker, project)
        if is_abs_normal(ctx.assignment.get("clone")):
            repo = ctx.assignment["clone"]          # in a managed lead the repository is the clone the assignment names (lead-seat R19)
    if isinstance(repo, str) and repo.strip():
        ctx.repo = norm(os.path.expanduser(repo.strip()))
        import linker
        work = linker.resolve_checkout(ctx.repo, cwd)
        ctx.work = ctx.repo if os.path.realpath(work) == os.path.realpath(ctx.repo) else norm(work)
    return ctx


def tool_version():
    try:
        with open(os.path.join(PA.tool_root(), "VERSION")) as f:
            return f.read().strip()
    except OSError:
        return "0.0.0"


def roots(ctx):
    """[(name, path or None, source)] in the order of ROOT_NAMES."""
    tmp = os.environ.get("TMPDIR") or ""
    return [("QARGI_HOME", norm(PA.root()), "environment" if os.environ.get("QARGI_HOME") else "default"),
            ("TOOL", norm(PA.tool_root()), "fixed"),
            ("REPO", ctx.repo, "answers"),
            ("WORK", ctx.work, "default"),
            ("TMP", norm(tmp) if tmp.startswith("/") else "/tmp", "environment" if tmp.startswith("/") else "default"),
            ("SYSTEM", "/", "fixed")]


def runtimes_of(ctx):
    """[(runtime, its composed resources)] of the runtimes the project uses on the local surface: its own and the extra ones it enabled."""
    import provider as P
    try:
        names = [P.provider_of(ctx.answers, "local", ctx.project)]
    except P.NoProvider:
        return []
    except P.ProviderError as e:
        raise Refused("the local runtime of project %s cannot be resolved: %s" % (ctx.project, e)) from e
    names += [n for n in P.extra_runtimes_of(ctx.answers) if n not in names]
    out = []
    for name in names:
        try:
            res = P.composed(name, "local", ctx.project).get("resources") or {}
        except P.ProviderError as e:
            raise Refused("the definition of runtime %s cannot be read: %s" % (name, e)) from e
        out.append((name, res if isinstance(res, dict) else {}))
    return out


def _utc_stamp(stamp):
    if not isinstance(stamp, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamp):
        return False
    try:
        datetime.datetime.fromisoformat(stamp)
    except ValueError:
        return False
    return True


def _absent(path):
    try:
        os.lstat(path)  # A dangling link is still an entry. Other errors propagate.
    except FileNotFoundError:
        return True
    return False


def _absent_historical_run(row, extra=frozenset()):
    """Check the original fields and cleanup marks. Only the caller can
    admit additional fields from a specific writer."""
    required = {"run", "slug", "ability", "base", "started"}
    if not required <= row.keys() <= required | {"lead", "profile", "cleaned", "clean_timings"} | extra:
        return False
    if not all(isinstance(row[k], str) and row[k] for k in required):
        return False
    if not isinstance(row.get("profile", ""), str) or not isinstance(row.get("lead"), str | None):
        return False
    # Legacy clean --discard can remove a run without repository authority.
    # reg_edit records the UTC time before tm_done adds the optional phases.
    if "cleaned" in row and not _utc_stamp(row["cleaned"]):
        return False
    if "clean_timings" in row:
        if "cleaned" not in row or not _timings(row["clean_timings"], "checks removal prune"):
            return False
    return _absent(row["run"])


def _timings(value, phases):
    pattern = " ".join(phase + r"=[0-9]+\.[0-9]{3}s" for phase in phases.split())
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _scope_records(records):
    """Review widen can append evidence to a pre-lifecycle write run."""
    return isinstance(records, list) and bool(records) and all(
        isinstance(r, dict) and _utc_stamp(r.get("at"))
        and all(isinstance(r.get(k), str) for k in ("by", "user", "why"))
        and all(isinstance(r.get(k), list) and r[k] and all(isinstance(p, str) for p in r[k])
                for k in ("old", "added", "new")) for r in records)


def _historical_path(path):
    # Prepare passed both parents to mktemp verbatim. Never collapse link/..
    # or strip a suffix that would make lstat follow a link at the last name.
    return (isinstance(path, str) and path.startswith("/") and not path.startswith("//")
            and "\0" not in path and ".." not in path.split("/") and os.path.basename(path) not in ("", "."))


def _parents_without_links(path):
    """Every existing parent of this normal absolute path must be a real directory."""
    parent = "/"
    for part in path.split("/")[1:-1]:
        parent = os.path.join(parent, part)
        try:
            if not stat.S_ISDIR(os.lstat(parent).st_mode):
                return False
        except FileNotFoundError:
            break
    return True


def _cleaned_tmp(row):
    """A vanished RUN and TMP pair that can supply only a scratch parent mask."""
    tmp = row.get("tmpdir")
    run = row["run"]
    lifecycle = "lifecycle" in row
    if lifecycle:
        # clean_check compares the claim without trailing slashes to private
        # ownership. Check absence at that same name so lstat sees a final link.
        if type(row["lifecycle"]) is not int or row["lifecycle"] != 1 or "class" not in row:
            return False
        if not isinstance(tmp, str) or not tmp.endswith("/"):
            return False
        tmp = tmp.rstrip("/")
        if not is_abs_normal(run) or not is_abs_normal(tmp):
            return False
    if not _historical_path(tmp) or not re.fullmatch(r"qargi\.[A-Za-z0-9]{6}", os.path.basename(run)):
        return False
    if not re.fullmatch(r"qargi-run\.[A-Za-z0-9]{6}", os.path.basename(tmp)) and norm(tmp) != norm(run) + "/tmp":
        return False
    if not {"profile", "lead", "cleaned"} <= row.keys():
        return False
    if any(k in row and not _utc_stamp(row[k]) for k in ("started", "verified", "closed")):
        return False
    if "closed_by" in row and ("closed" not in row or row["closed_by"] != "applied-by-am"):
        return False
    if "verify_timings" in row and not _timings(row["verify_timings"], "checks registry snapshot compare save"):
        return False
    # TMP preceded the source fields. Prepare then added project and answers
    # together, followed by class. The snapshot contents varied and have no
    # authority here. Launch fields are confined to the lifecycle case.
    source = row.keys() & {"repo", "url", "cred"}
    if source and source not in ({"repo"}, {"url"}, {"url", "cred"}):
        return False
    if not all(isinstance(row[k], str) and row[k] for k in source):
        return False
    snapshot = row.keys() & {"project", "answers", "class"}
    if snapshot:
        if not source or not isinstance(row.get("project"), str) or not isinstance(row.get("answers"), dict):
            return False
        if "class" in row and row["class"] not in ("write", "read-only"):
            return False
    if "scope_widened" in row and (row.get("class") != "write" or not _scope_records(row["scope_widened"])):
        return False
    # Verifying a legacy report pins its accepted scan (save_run in local.sh). A lifecycle run keeps that in its private record.
    if "report_scan_sha256" in row:
        pin = row["report_scan_sha256"]
        if lifecycle or row.get("class") != "read-only" or not isinstance(pin, str) or not re.fullmatch("[0-9a-f]{64}", pin):
            return False
    extra = source | snapshot | {"tmpdir", "verified", "verify_timings", "closed", "closed_by", "scope_widened", "report_scan_sha256",
                                 "done", "done_from", "done_replaced", "applied_tip"}
    if lifecycle:
        if not _parents_without_links(run) or not _parents_without_links(tmp):
            return False
        extra |= {"lifecycle", "in_session_runtime", "actor", "feature", "medium", "medium_content",
                  "command_request", "runtime", "model_confirmed", "model", "effort", "repo_profile", "scope", "task_block"}
    return _absent_historical_run(row, extra) and _absent(tmp)


def _sandbox_run_parent(row):
    run = row.get("run") if isinstance(row, dict) else None
    if is_abs_normal(run) and run != "/":
        return os.path.dirname(run)
    if _historical_path(run):
        check = _cleaned_tmp if "tmpdir" in row else _absent_historical_run
        if check(row):
            return os.path.dirname(norm(run))
    raise ValueError("invalid run registry row")


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate run registry key")
    return obj


def _invalid_constant(_):
    raise ValueError("invalid run registry constant")


def _sandbox_tmp(row):
    """A historical exception supplies a parent mask only, never a TMP."""
    if not is_abs_normal(row["run"]):  # already checked by _sandbox_run_parent
        return None
    if "tmpdir" not in row and _absent_historical_run(row):
        return None
    tmp = row.get("tmpdir")
    if is_abs_normal(tmp) and tmp != "/":
        return tmp
    if _cleaned_tmp(row):
        return None
    raise ValueError("invalid registered TMP")


def _registry_rows(states, tick):
    for state in states:
        path = os.path.join(state, "local-runs.jsonl")
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            continue
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("invalid run registry")
            if info.st_size > REGISTRY_MAX:
                raise ValueError("oversized run registry")
            remaining = REGISTRY_MAX
            while line := stream.readline(remaining + 1):
                if tick:
                    tick()
                remaining -= len(line)
                if remaining < 0:
                    raise ValueError("oversized run registry")
                if line.strip():
                    yield state, json.loads(line.decode("utf-8"), object_pairs_hook=_unique_object,
                                            parse_constant=_invalid_constant)


def sandbox_registries(states, *, tick=None):
    """Validate identities across all states. Only rows in the same file
    have a known order, so one state cannot release another's reservation."""
    # Store keys lifecycle authority by the generated basename. Check both
    # directions before selecting the last row for a resolved directory.
    # Legacy-only histories have no such key and can use arbitrary aliases.
    parents, latest = {}, {}
    by_id, by_root, records = {}, {}, []
    for state, row in _registry_rows(states, tick):
        parents[_sandbox_run_parent(row)] = None
        tmp = _sandbox_tmp(row)
        # Both local close and reg_edit write now() in UTC. Validate every
        # occurrence before an alias can supersede a malformed record.
        if any(key in row and not _utc_stamp(row[key]) for key in ("cleaned", "closed")):
            raise ValueError("invalid registry cleanup or close timestamp")
        root = os.path.realpath(row["run"])
        name = os.path.basename(row["run"])
        records.append((state, root, name, row, tmp))
        if "lifecycle" in row:
            if (type(row["lifecycle"]) is not int or row["lifecycle"] != 1
                    or not re.fullmatch(r"qargi\.[A-Za-z0-9]{6}", name)):
                raise ValueError("invalid registered TMP or lifecycle identity")
            by_id[name] = root
            by_root[root] = name
    histories = {}
    for state, root, name, row, tmp in records:
        if tick:
            tick()
        if by_root.get(root, name) != name or by_id.get(name, root) != root:
            raise ValueError("ambiguous registry lifecycle identity")
        # Only generated names can select private Store authority. A legacy
        # row cannot release such a claim even with the same spelling.
        if name in by_id and "lifecycle" not in row:
            raise ValueError("mixed registry lifecycle identity")
        histories[state, root] = row, tmp
    for (_, root), (row, tmp) in histories.items():
        if tick:
            tick()
        if root in latest and (latest[root][0] | {"run": root}) != (row | {"run": root}):
            raise ValueError("conflicting run registries")
        latest[root] = row, tmp
    return list(parents), latest


def sandbox_run_roots(current=None, *, expected_tmp=None, tick=None):
    """Scratch parents and uncleaned foreign RUN and TMP roots from one
    bounded snapshot. A probe or first prepare can precede the registry."""
    try:
        parents, latest = sandbox_registries([PA.state()], tick=tick)
    except RecursionError as e:
        raise ValueError("invalid run registry") from e
    if current is not None and current not in latest:
        raise ValueError("missing run registration")
    runs, tmps = [], {}
    for run, (row, tmp) in latest.items():
        if tick:
            tick()
        if tmp is None:
            if run == current:
                raise ValueError("invalid registered TMP for current run")
            continue
        if run == current:
            if "cleaned" in row or "closed" in row:
                raise ValueError("inactive current run")
            if expected_tmp is not None and tmp != expected_tmp:
                raise ValueError("changed current TMP")
        elif "cleaned" not in row:
            runs.append(run)
            tmps[tmp] = None  # a member could retarget a link at this name
            tmps[os.path.realpath(tmp)] = None
    return parents, runs, list(tmps)


def sandbox_run_paths(current):
    parents, _, tmps = sandbox_run_roots(current)
    return parents, tmps


def registered_run_parents():
    """The directories the lead's registry of runs (STATE/local-runs.jsonl) prepared runs in: the parent of each run's directory, once each."""
    text = read_small(os.path.join(PA.state(), "local-runs.jsonl"), REGISTRY_MAX) or ""
    out = {}
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        run = rec.get("run") if isinstance(rec, dict) else None
        if is_abs_normal(run) and run != "/":
            out[os.path.dirname(run)] = None
    return list(out)


def owner_signers_path():
    """The owner signers file lib/owner_sig.py reads: /etc/qargi/owner_signers when it exists, else owner_signers in the qargi home. (path, fallback)"""
    fixed = "/etc/qargi/owner_signers"
    if os.path.lexists(fixed):
        return fixed, False
    return norm(os.path.join(PA.live_root(), "owner_signers")), True


def _paths(ctx):
    """The raw entries: (role, path, natural root, type, access, must_exist, source, within, note, runtime)."""
    conf, state, home = norm(PA.conf()), norm(PA.state()), norm(PA.root())
    live_conf = norm(PA.live_conf())
    cs = "environment" if os.environ.get("QARGI_CONF") else "default"
    ss = "environment" if os.environ.get("QARGI_STATE") else "default"
    out = []

    def add(role, path, natural, typ, access, must, source, within=None, note=None, runtime=None):
        out.append((role, norm(path), natural, typ, access, must, source, within, note, runtime))

    def c(role, rel, typ, must=False, within=None, note=None, base=conf):
        add(role, os.path.join(base, rel), "QARGI_HOME", typ, "read", must, cs, within, note)

    def s(role, rel, typ, access="write", must=False, note=None, within="state"):
        add(role, os.path.join(state, rel), "QARGI_HOME", typ, access, must, ss, within, note)

    # the configuration, bound read only file by file (lead-seat Roots): no entry for the directory itself and none below credentials/
    c("install-record", "install.json", "file", note=CONF_NOTE, base=live_conf)
    c("install-manifests", "install.d", "dir", base=live_conf)
    c("install-manifests", "install.lock", "file", base=live_conf)
    c("instances", "instances.json", "file", True, note=SETUP)
    c("members", "agents.json", "file", True, note=SETUP)
    c("member-copies", "agents", "dir")
    c("projects", "projects", "dir", True)
    if ctx.project:
        c("project-answers", os.path.join("projects", ctx.project + ".json"), "file", True, "projects",
          "holds the seat marker marshal.seat, which names the assignment and projection directories" if ctx.seated else None)
    c("profiles", "profiles", "dir")
    c("packs", "packs", "dir", note="the pack library: skills, tools, links and the provider library")
    c("provider-library", os.path.join("packs", "providers"), "dir", within="packs")
    c("roles", "roles", "dir", note="the owner's own role definitions, made by hand")
    c("methodologies", "methodologies", "dir", note="the owner's own methodologies, made by hand")
    c("secret-scan-allowlists", "secret-scan", "dir", note="edited by the owner by hand; no verb writes it")
    prof = os.environ.get("CHECK_RECORD_PROFILES")           # lib/gate.py: --profiles, else CHECK_RECORD_PROFILES, else CONF/check-record/profiles
    if prof and prof.startswith("/"):
        add("check-record-profiles", prof, "SYSTEM", "dir", "read", False, "environment", None, "the sandbox profiles of qargi gate, named by CHECK_RECORD_PROFILES")
    else:
        c("check-record-profiles", os.path.join("check-record", "profiles"), "dir", note="the sandbox profiles of qargi gate, edited by hand")
    signers, fallback = owner_signers_path()
    add("owner-signers", signers, "QARGI_HOME" if fallback else "SYSTEM", "file", "read", True, "default" if fallback else "fixed", None,
        "the fallback owner_signers of the qargi home, which this user can rewrite and `doctor --managed` refuses" if fallback else
        "the file of /etc/qargi when it exists, else owner_signers in the qargi home, which this user can rewrite and `doctor --managed` refuses")
    if ctx.seated:
        for role, key in (("assignment-directory", "assignment_dir"), ("projection-directory", "projection_dir")):
            add(role, ctx.marker[key], "SYSTEM", "dir", "read", True, "answers", None,
                "the seat marker's %s (lead-seat R16): bound read only as a directory, at the same path inside and outside the sandbox (R17)" % key)
        add("mirror", ctx.assignment["mirror"], "SYSTEM", "dir", "read", True, "assignment", None,
            "the seat's mirror, the location mirror of the assignment (lead-seat R19), which the supervising layer fills; the lead fetches from it and writes nothing there (R102)")
    # the state, written by the lead's own verbs
    add("state", state, "QARGI_HOME", "dir", "write", True, ss, None,
        "the state root of the role, the location the seat's assignment names in state_root (lead-seat R19); everything below is written by the lead's own verbs")
    for key in sorted(glob.glob(os.path.join(glob.escape(state), "credentials", "grantee_*_ed25519"))):
        s("grantee-key", os.path.relpath(key, state), "file", "read-0600",
          note="the lead's own grantee key, made in the sandbox below the state root and new at every epoch")
    if ctx.seated:
        s("spool", "spool", "dir", note="the spool of lead-seat R32: the envelopes the lead hands to the authority side; its file names are open (O10)")
    s("audit-log", "audit.log", "file", note="appended under the lock beside it")
    s("audit-lock", "audit.log.lock", "file")
    s("plans", "plans", "dir")
    s("marshal-state", "marshal", "dir", note="the instance id, the shared-refs switch, the trusted signers and the remote stamp")
    s("features", "features", "dir", note="the marshal's record of each open feature")
    s("release-state", "release", "dir")
    s("releases", "releases", "dir")
    s("grants", "grants", "dir", note="the grants and their use ledger")
    s("grant-keys", os.path.join("grants", "keys"), "dir", within="grants", note="sealed: read by no member")
    s("handoff-state", "handoff", "dir")
    s("env-state", "env", "dir")
    s("run-registry", "local-runs.jsonl", "file", note="the lead's registry of runs")
    s("run-registry-lock", "local-runs.jsonl.lock", "file")
    s("saved-runs", "runs", "dir", note="the copies a passing verify saves of a run's output")
    s("ref-journal", "ref-journal.jsonl", "file")
    s("sessions", "sessions.json", "file", must=True, note="made by qargi's setup together with instances.json and agents.json of the configuration: provide it with them")
    for role, rel in (("history", "history"), ("suite-logs", "suite-logs"), ("suite-queue", "suite-queue"), ("suite-remote", "suite-remote"), ("busy", "busy"), ("apply", "apply"),
                      ("finish-intent", "finish-intent"), ("push-requests", "push-requests"), ("task-checks", "task-checks"), ("scrub-ok", "scrub_ok"), ("render", "render"), ("render-gate", "render-gate"),
                      ("capabilities", "capabilities"), ("research", "research"), ("media", "media"), ("artifacts", "artifacts"),
                      ("packs-state", "packs"), ("providers-state", "providers"), ("backups", "backups")):
        s(role, rel, "dir")
    ledger = os.environ.get("GATE_LEDGER")                   # lib/gate.py: --ledger, else GATE_LEDGER, else STATE/check-records
    if ledger and ledger.startswith("/"):
        add("check-records", ledger, "SYSTEM", "dir", "write", False, "environment", None, "the ledger of qargi gate, named by GATE_LEDGER")
    else:
        s("check-records", "check-records", "dir", note="the ledger of qargi gate when --ledger and GATE_LEDGER are not given")
    s("events", "events.jsonl", "file")
    add("memory", os.path.join(home, "memory"), "QARGI_HOME", "dir", "write", False, "default", None,
        "the project, shared and system memory tiers the answers do not place elsewhere")
    if ctx.project:
        import tiers
        for t in tiers.resolve(ctx.answers, ctx.project):
            loc = t["location"]
            if t["kind"] == "dir" and isinstance(loc, str) and loc.startswith("/") and not below(norm(loc), os.path.join(home, "memory")) \
                    and not (ctx.repo and below(norm(loc), ctx.repo)):
                add("memory", loc, "SYSTEM", "dir", "write", False, "answers", None, "the %s memory tier, placed by the answers" % t["tier"])
    # the tool, the repository and the work tree
    add("tool", PA.tool_root(), "TOOL", "dir", "execute", True, "fixed", None,
        "the real path of the running tool, shared with every sandbox read only with execute and owned by root; in a dev run the checkout, and then QARGI_HOME is its .qargi")
    if ctx.repo:
        add("repository", ctx.repo, "REPO", "dir", "write", True, "answers", None,
            "the clone the seat's assignment names: the lead's checkout and its git directory" if ctx.seated else "the answer repo.path: the main checkout and its git directory")
        add("repository-exclude", exclude_of(ctx.repo), "REPO", "file", "read", False, "default", None,
            "the one exclude file every worktree of the repository reads; held read-only inside the writable repository (lead-seat R99)")
        if ctx.work != ctx.repo:
            add("work-tree", ctx.work, "WORK", "dir", "write", True, "default", None, "the top of the work tree the call runs in")
        for name, res in runtimes_of(ctx):
            sk, ag, mem = (res.get(k) if isinstance(res.get(k), dict) else {} for k in ("skills", "agents", "memory"))
            if isinstance(sk.get("project_dir"), str) and sk["project_dir"]:
                add("work-skills", os.path.join(ctx.work, sk["project_dir"]), "WORK", "dir", "read", False, "default", None, SKILLS_NOTE, name)
            if isinstance(ag.get("project_dir"), str) and ag["project_dir"]:
                add("work-agents", os.path.join(ctx.work, ag["project_dir"]), "WORK", "dir", "read", False, "default", None, AGENTS_NOTE, name)
            tpl = mem.get("user_dir")
            if isinstance(tpl, str) and tpl.startswith("~/"):        # lib/project_link.py links the memory tier only below the home
                import provider as P
                if "{checkout_key}" in tpl:
                    tpl = tpl.replace("{checkout_key}", P.checkout_key(mem.get("checkout_key") or "nonalnum-dash", ctx.work))
                add("runtime-memory", os.path.expanduser(tpl), "SYSTEM", "dir", "write", False, "default", None,
                    "the link target of the project's memory tier (resources.memory.user_dir of the runtime's definition)", name)
    for parent in registered_run_parents():
        add("runs-scratch", parent, "SYSTEM", "dir", "write", False, "registry", None, "a directory the registered runs were prepared in (local prepare --scratch)")
    run_tmp = os.environ.get("QARGI_RUN_TMP")
    add("runs-scratch", run_tmp if run_tmp and run_tmp.startswith("/") else "/dev/shm", "SYSTEM", "dir", "write", False,
        "environment" if run_tmp and run_tmp.startswith("/") else "fixed", None, "the parent of the temporary directories of the runs (QARGI_RUN_TMP moves it)")
    add("tmpdir", roots(ctx)[4][1], "TMP", "dir", "write", True, roots(ctx)[4][2], None, "TMPDIR: the scratch files of qargi code are made below it and nowhere else")
    add("proc", "/proc", "SYSTEM", "dir", "read", True, "fixed", None,
        "/proc/PID/stat says whether the runner of a run is alive; /proc is local to the sandbox's process namespace, so a run whose runner lives outside reads as gone, which is not an error")
    return out


def exclude_of(repo):
    """The exclude file git reads for the repository (lib/checkout_exclude.py), else REPO/.git/info/exclude."""
    import checkout_exclude as X
    try:
        w = X.locate(repo)
    except (X.Failure, OSError):
        w = None
    return str(w) if w else os.path.join(repo, ".git", "info", "exclude")


def writers(role):
    return sorted(v for v, roles in OWNER_WRITES.items() if role in roles)


def placed(ctx):
    """The entries of `paths`: each stated against its root (or SYSTEM when moved away from it), with `within` kept only where a directory entry
    above it grants its access, one entry per path, sorted by root and rel."""
    rts = {n: p for n, p, _ in roots(ctx)}
    out, seen = [], set()
    for role, path, natural, typ, access, must, source, within, note, runtime in _paths(ctx):
        if path in seen:
            continue
        seen.add(path)
        root = natural if rts.get(natural) and below(path, rts[natural]) else "SYSTEM"
        base = rts[root]
        rel = "" if path == base else path[len(base.rstrip("/")) + 1:]
        e = {"role": role, "path": path, "root": root, "rel": rel, "type": typ, "access": access, "must_exist": must, "source": source,
             "within": within, "writers": writers(role)}
        if note:
            e["note"] = note
        if runtime:
            e["runtime"] = runtime
        out.append(e)
    for e in out:
        w = e["within"]
        if w is not None and not any(c["role"] == w and c["type"] == "dir" and c["path"] != e["path"] and below(e["path"], c["path"])
                                     and ACCESS_RANK[c["access"]] >= ACCESS_RANK[e["access"]] for c in out):
            e["within"] = None
    out.sort(key=lambda e: (ROOT_NAMES.index(e["root"]), e["rel"]))
    return out


def fixed_path(candidates):
    """The first candidate that exists, when lib/owner_sig.py accepts it (owned by root, not writable by group or others), else None: no fallback."""
    import owner_sig as O
    for cand in candidates:
        if os.path.lexists(cand):
            try:
                O.system_keygen((cand,))
            except O.OwnerSigError:
                return None
            return cand
    return None


def programs():
    import owner_sig as O
    out = []
    for name, res, req, cond, why in PROGRAMS:
        cands = list(O.SYSTEM_GIT if name == "git" else O.SYSTEM_KEYGEN) if res == "fixed" else []
        if res == "fixed":
            path = fixed_path(cands)
        elif name == "bwrap":
            import gate_sandbox
            path = gate_sandbox.find_bwrap()
        else:
            path = shutil.which(name)
        out.append({"name": name, "required": req, "condition": cond, "needed_for": why, "resolution": res, "candidates": cands,
                    "path": norm(path) if path else None})
    return sorted(out, key=lambda p: (p["name"], p["resolution"]))


def remote_of(url):
    """The network entry of an origin fetch URL, or None when it is no https address of a named host."""
    m = re.match(r"^https://(?:[^@/?#]*@)?([^/:?#]+)(?::([0-9]{1,5}))?(/[^?#]*)?$", url or "")
    if not m or not HOST_RE.match(m.group(1)):
        return None
    port = int(m.group(2)) if m.group(2) else 443
    path = (m.group(3) or "").rstrip("/")
    repo = path.lstrip("/")
    repo = repo[:-4] if repo.endswith(".git") else repo
    if not (1 <= port <= 65535) or not re.match(r"^[^/\s][^\s]*$", repo):
        return None
    return {"purpose": "remote", "host": m.group(1), "port": port, "protocol": "https", "access": "read", "repository": repo,
            "address": "https://%s%s%s" % (m.group(1), ":" + m.group(2) if m.group(2) else "", path), "origin": "origin-fetch-url", "credential": "none"}


def network(ctx):
    if ctx.seated or not ctx.repo:
        return []
    rc, out = git(ctx.repo, "remote", "get-url", "origin")
    entry = remote_of(out.strip()) if rc == 0 else None
    return [entry] if entry else []


def auth_root():
    """$AUTH as lead-seat R7 resolves it, or None when there is no default (QARGI_STATE or QARGI_CONF set)."""
    if os.environ.get("QARGI_AUTH"):
        return norm(os.environ["QARGI_AUTH"])
    if PA.dev_run():
        return norm(os.path.join(PA.tool_root(), ".qargi")) + "-authority-dev"
    if os.environ.get("QARGI_HOME"):
        return norm(os.environ["QARGI_HOME"]) + "-authority"
    if os.environ.get("QARGI_STATE") or os.environ.get("QARGI_CONF"):
        return None
    return norm(PA.live_root()) + "-authority"


LOGIN_DIR = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
PROJECTION_MAX = 1 << 20          # the most of the seat's projection that is read for its signers line


def login_dirs(cfg):
    """(the directories of the logins and profiles of the runtimes' own clients, below the configuration directory cfg, sorted; the runtimes whose
    definition does not load, sorted): resources.logins.config_dirs of every definition of a provider (the shipped ones and the library's, sealed
    or not: what a definition names stays out of reach). The directories a definition that does not load names are unknown."""
    import provider as P
    out, broken = set(), set()
    for name in P.names():
        try:
            docs = P.definitions_unsealed(name).values()
        except P.ProviderError:
            broken.add(name)
            continue
        for doc in docs:
            res = doc.get("resources") if isinstance(doc, dict) else None
            lg = res.get("logins") if isinstance(res, dict) else None
            for d in (lg.get("config_dirs") if isinstance(lg, dict) else None) or ():
                if isinstance(d, str) and LOGIN_DIR.fullmatch(d):
                    out.add(os.path.join(cfg, d))
    return sorted(out), sorted(broken)


def home_dir():
    """The lead's home directory as an absolute path, or None when it cannot be resolved (HOME unset or relative, and no entry of the password
    database)."""
    h = os.path.expanduser("~")
    return norm(h) if h.startswith("/") else None


def projection_signers(ctx):
    """(the path of the seat's projection, its signers line or None when it cannot be read or holds none) of a seated project (lead-seat R21)."""
    p = os.path.join(ctx.marker["projection_dir"], ctx.project, "projection.json")
    t = read_small(p, PROJECTION_MAX)
    try:
        line = json.loads(t).get("signers_line") if t is not None else None
    except (ValueError, AttributeError):
        line = None
    return p, line if isinstance(line, str) and line.strip() else None


def trust_unresolved(ctx):
    """None when the place of every trust set of the authority side that the lead could see is known, else what is missing and what to give:
    the repository's .check-record/allowed_signers needs the project and its repository, the projection's signers line a readable projection.
    (The owner signers file always has a place: owner-signers-writable fails the fallback.)"""
    if not ctx.project:
        return ("no project is named, so the trust set .check-record/allowed_signers of its repository cannot be read: give --project PROJECT "
                "(or run it in the project's work tree)")
    if not ctx.repo:
        return "project %s names no repository, so its trust set .check-record/allowed_signers cannot be read: set repo.path" % ctx.project
    if not os.path.isdir(ctx.repo):
        return "the repository %s of project %s cannot be read, so its trust set .check-record/allowed_signers cannot be read: bind it" % (ctx.repo, ctx.project)
    if ctx.seated:
        p, line = projection_signers(ctx)
        if line is None:
            return "the seat's projection %s cannot be read or has no signers line (lead-seat R21), a trust set: bind the projection directory" % p
    return None


PROXY_ENV = ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy")
HOME_UNRESOLVED = "the home directory cannot be resolved: set HOME to the lead's home directory"
AUTH_UNRESOLVED = ("the authority store has no default here (QARGI_STATE or QARGI_CONF is set and QARGI_HOME is not, lead-seat R7 case 4): set QARGI_AUTH "
                   "to the path where the authority side resolves the store")


def forbidden(ctx, sysroot="/", *, login_config_dirs=None):
    """The `forbidden` section: one entry for each id, in the vocabulary's order. sysroot prefixes the paths of the system (/dev, /run, /etc) for a
    test; the document is always built with /. An entry's `unresolved` says what could not be resolved on this machine and what to set (null when
    everything resolved): doctor --managed fails the id while it is not null, since a check of nothing shows nothing."""
    home = home_dir()
    xdg = os.environ.get("XDG_CONFIG_HOME")
    cfg = norm(xdg) if xdg and xdg.startswith("/") else os.path.join(home, ".config") if home else None
    gh_dir = os.environ.get("GH_CONFIG_DIR")
    gh = norm(gh_dir) if gh_dir and gh_dir.startswith("/") else os.path.join(cfg, "gh") if cfg else None
    xdg_cache = os.environ.get("XDG_CACHE_HOME")
    cache = norm(xdg_cache) if xdg_cache and xdg_cache.startswith("/") else os.path.join(home, ".cache") if home else None
    no_home = None if home else HOME_UNRESOLVED
    no_cfg = None if cfg else HOME_UNRESOLVED

    def sysp(rel):
        return norm(os.path.join(sysroot, rel))

    def at(top, *rel):
        return [os.path.join(top, r) for r in rel] if top else []
    auth = auth_root()
    creds = sorted({os.path.join(norm(PA.conf()), "credentials"), os.path.join(norm(PA.live_conf()), "credentials")})
    signers = sysp("etc/qargi/owner_signers")
    if not os.path.lexists(signers):
        signers = norm(os.path.join(PA.live_root(), "owner_signers"))
    if login_config_dirs is None:
        logins, broken = login_dirs(cfg) if cfg else ([], [])
    else:
        # The member probe uses only the tool's shipped definitions.
        logins, broken = sorted(at(cfg, *login_config_dirs)), []
    if no_cfg:
        no_logins = no_cfg
    elif broken:
        no_logins = ("the definition of %s does not load, so the directories of its client's logins are unknown: fix it (qargi provider check says why)"
                     % ", ".join(broken))
    elif not logins:
        no_logins = "no runtime's definition names the directories of its client's logins (resources.logins.config_dirs), so nothing is checked: name them"
    else:
        no_logins = None
    no_trust = trust_unresolved(ctx)
    q = dict(QUALIFICATION)
    rows = [
        ("authority-store", "authority-store", "the authority store ($AUTH), with the broker's key and the signers file below it, is absent",
         [auth] if auth else [], [], "a stat of the store at the path where the authority side resolves it (lead-seat R7) fails",
         None if auth else AUTH_UNRESOLVED),
        ("credentials-directory", "credential", "the credentials directory of the configuration is absent: no token file and no key below it is in the sandbox",
         creds, [], "a stat of the directory fails; the configuration is bound file by file, so no entry of the document lies below it", None),
        ("owner-keys", "owner-key", "no key of the owner, and no stub of a security key (the file that names a key on a device), is readable by the lead",
         at(home, ".ssh"), [],
         "no file of the lead's ssh directory, or of a directory below it, is readable but those that hold no key: NAME.pub, known_hosts*, "
         + ", ".join(SSH_PUBLIC) + "; a key is found whatever its name; no file that IdentityFile of the ssh configuration (and the files it includes) "
         "names outside it is readable (user config and /etc/ssh/ssh_config, including ssh_config.d files only through Include); a link to a searchable directory below it, "
         "a searchable or lead-owned directory that cannot be checked, a configuration that cannot be read and an "
         "IdentityFile that cannot be resolved here are not checked", no_home),
        ("security-key-device", "device", "no device node of a security key is reachable", sorted([sysp("dev/hidraw*"), sysp("dev/bus/usb")]), [],
         "no hidraw device and no file of the usb device tree can be opened for reading", None),
        ("agent-sockets", "agent-socket", "no ssh, gpg or keyring agent socket and no D-Bus session bus (the secret service's) is reachable, and no variable names one",
         sorted([sysp(p) for p in SSH_AGENT_SOCKETS + OTHER_AGENT_SOCKETS] + at(home, ".gnupg/S.gpg-agent*")), ["DBUS_SESSION_BUS_ADDRESS", "GPG_AGENT_INFO", "SSH_AUTH_SOCK"],
         "the variables are unset and none of the sockets, including IdentityAgent in user and system ssh configuration, accepts a connection", no_home),
        ("broker-key-agent", "agent-socket", "no agent socket or other service that holds the broker's key or a key a trust set lists, or signs with it, is reachable",
         [], [], "every ssh agent the sandbox can reach (SSH_AUTH_SOCK and the ssh agent sockets of agent-sockets) is asked for its keys, and none of them "
         "is in the signers line of the projection (lead-seat R21, R47), the owner signers file, CHECK_RECORD_TRUST/allowed_signers or "
         ".check-record/allowed_signers of the repository (its work tree, HEAD, local branch tips and their first parents); a trust set that cannot be read is not checked", no_trust),
        ("push-credentials", "credential", "no file, variable, helper or socket with which a push to the project's remote authenticates is readable: the lead pushes nothing itself",
         sorted(at(cfg, "git/credentials") + at(home, ".git-credentials", ".netrc", ".git-credential-cache/socket") + at(cache, "git/credential/socket")),
         ["GIT_ASKPASS", "GIT_SSH", "GIT_SSH_COMMAND", "GIT_SSL_KEY", "GIT_SSL_CERT", "GIT_PROXY_SSL_KEY", "SSH_ASKPASS"],
         "the files cannot be read, the sockets of git's credential cache accept no connection, the variables are unset, "
         + ", ".join(PROXY_ENV) + " carry no user information, and git's configuration, "
         "asked by key name, names no credential helper, askpass or ssh command, sets no http extra header, cookie file or client key or "
         "certificate (http.cookiefile, http.sslkey, http.sslcert, http.proxysslkey, and each per address) and has no credential in the user information of a "
         "remote's url, pushurl or proxy, of an http proxy (http.proxy, http.*.proxy) or of a url.*.insteadof rewrite (a value is never printed)",
         no_home or no_cfg),
        ("hosting-login", "hosting-login", "no login or token of a hosting service is readable, not even one that only reads",
         sorted(at(gh, "hosts.yml") + at(cfg, "glab-cli/config.yml", "tea/config.yml")),
         ["GH_ENTERPRISE_TOKEN", "GH_TOKEN", "GITEA_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "GITHUB_TOKEN", "GITLAB_TOKEN"],
         "the files of the hosting clients' logins cannot be read and the variables are unset; a token found fails the check whatever its scope", no_cfg),
        ("cloud-keys", "cloud-key", "no login or key of a cloud service is readable", logins, [],
         "the directory of the cloud client's profiles and logins cannot be read; the runtime's own model credential is the runtime's entry and is not tested", no_logins),
        ("trusted-signing-keys", "signing-key",
         "no private key is readable whose public half a trust set of the authority side lists (the check-record/1 signing key whose principal is in "
         ".check-record/allowed_signers of the repository, a key of the owner signers file, the broker's), no marshal key is readable, and a grantee "
         "key lies below the state root", [], [],
         "each private key the lead can read below its ssh directory, the credentials of its state and its configuration and CHECK_RECORD_KEY is compared, "
         "by its public half, with .check-record/allowed_signers, the owner signers file and the signers line of the projection, and none is there; none is "
         "a marshal key (named marshal_*, or with its public half in a marshal signers file of the state, *.signers or *.suite-signers); a grantee key (named grantee_*) lies below the "
         "credentials of the state root; a readable key with no public half NAME.pub beside it cannot be compared and fails; whether a grantee key is of "
         "an earlier epoch is not shown here", no_trust or no_home),
        ("owner-signers-writable", "signers-file", "the owner signers file is readable and no one the lead can act as can rewrite it", [signers], [],
         "the file and every directory above it are owned by root and not writable by group or others; the fallback file of the qargi home fails the check", None),
    ]
    return [{"id": i, "class": cl, "description": d, "paths": p, "env": sorted(e), "qualification": q[i], "check": ck, "unresolved": u}
            for i, cl, d, p, e, ck, u in rows]


def document(ctx):
    return {"schema": 1, "kind": KIND, "project": ctx.project, "seated": ctx.seated, "tool_version": tool_version(), "dev_run": PA.dev_run(),
            "roots": [{"name": n, "path": p, "source": s} for n, p, s in roots(ctx)], "paths": placed(ctx), "programs": programs(),
            "network": network(ctx), "network_rule": NETWORK_RULE, "forbidden": forbidden(ctx)}


def text(doc):
    """The plain-text form: the same data, one line per entry."""
    lines = ["qargi paths: %s, %s; qargi %s%s" % ("project " + doc["project"] if doc["project"] else "no project",
                                                  "seated (fetches from the seat's mirror)" if doc["seated"] else "not seated",
                                                  doc["tool_version"], ", dev run" if doc["dev_run"] else ""), "", "roots"]
    for r in doc["roots"]:
        lines.append("  %-10s  %s  (%s)" % (r["name"], r["path"] or "-", r["source"]))
    lines += ["", "paths (access, type, must exist, role, path; root and rel, within, writers)"]
    for p in doc["paths"]:
        extra = ["%s:%s" % (p["root"], p["rel"] or "."), "source " + p["source"]]
        if p["within"]:
            extra.append("within " + p["within"])
        if "runtime" in p:
            extra.append("runtime " + p["runtime"])
        if p["writers"]:
            extra.append("writers: " + ", ".join(p["writers"]))
        lines.append("  %-9s  %-4s  %-3s  %-22s  %s" % (p["access"], p["type"], "yes" if p["must_exist"] else "no", p["role"], p["path"]))
        lines.append("      " + "; ".join(extra))
    lines += ["", "programs (name, resolution, required, path)"]
    for p in doc["programs"]:
        lines.append("  %-12s  %-11s  %-8s  %s%s" % (p["name"], p["resolution"], "required" if p["required"] else "optional", p["path"] or "not found",
                                                    "" if p["required"] else "  (when " + p["condition"] + ")"))
    lines += ["", "network"]
    if doc["network"]:
        for n in doc["network"]:
            lines.append("  %s %s:%d %s (%s, %s, credential %s)" % (n["purpose"], n["host"], n["port"], n["repository"], n["protocol"], n["access"], n["credential"]))
    else:
        lines.append("  none")
    lines.append("  rule: " + doc["network_rule"])
    lines += ["", "forbidden (qargi doctor --managed checks each id)"]
    for f in doc["forbidden"]:
        lines.append("  %-22s  %s  %s" % (f["id"], f["qualification"] or "guard rail", f["description"]))
        for p in f["paths"]:
            lines.append("      path " + p)
        for e in f["env"]:
            lines.append("      env  " + e)
        if f["unresolved"]:
            lines.append("      unresolved: " + f["unresolved"])
    return "\n".join(lines)


def main(argv):
    project, as_json = None, False
    argv = list(argv)
    while argv:
        a = argv.pop(0)
        if a == "--project":
            if not argv:
                print("qargi paths: --project needs a value\n%s" % USAGE, file=sys.stderr)
                return 2
            project = argv.pop(0)
        elif a == "--json":
            as_json = True
        else:
            print("qargi paths: unknown argument %s\n%s" % (a, USAGE), file=sys.stderr)
            return 2
    if project is not None and (not PROJECT_RE.match(project) or not os.path.isfile(os.path.join(PA.conf(), "projects", project + ".json"))):
        print("qargi paths: no stored project '%s'" % project, file=sys.stderr)
        return 2
    try:
        doc = document(context(project))
    except Refused as e:
        print("qargi paths: %s" % e, file=sys.stderr)
        return 1
    out = json.dumps(doc, indent=2)
    import jsonkind as J
    findings = J.validate(KIND_FILE, out)
    if findings:
        print("qargi paths: defect: the document does not validate against %s:" % KIND, file=sys.stderr)
        for f in findings[:20]:
            print("  %s %s: %s" % (f.rule, f.path, f.message), file=sys.stderr)
        return 70
    print(out if as_json else text(doc))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

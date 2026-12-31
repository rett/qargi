#!/usr/bin/env python3
"""The draft kind `qargi-paths` (lib/kinds/qargi-paths.json): the document of `qargi paths --json [--project P]`, which says what qargi reads, writes
and executes for one project and which network destinations it contacts, so that a sandbox profile is built from data. The verb is not built yet
(managed lead, task M1a); this file holds the full example document of the kind, in its seated form, and checks

  1. the registry file is well formed, registered in lib/kinds/MANIFEST.json with its own digest, and a draft of the verb `paths --json` that writes nothing;
  2. the example (a whole document for a seated project with every role and every forbidden id, which fetches from the seat's mirror and has no
     network entry) validates against the registry file, and so do the form of a project without a seat (one remote, read only, no credential)
     and the form without --project;
  3. the example keeps the rules a validator cannot say (path = root path + rel, every entry stated against a root that has a path, `within` names a
     role that grants at least its access, the configuration bound file by file and nothing below its credentials directory, the seat's entries and
     the network as `seated` says, a runtime on the entries a runtime places, the ids of `forbidden` in the vocabulary's order and mapped to the
     checks of lead-seat R101), and uses every word of the `role` vocabulary, so the list and the example cannot drift apart;
  4. each field's rule breaks on its own: a document with a rule broken once is refused by the rule that says so.

The draft kind `qargi-lead-state` (lib/kinds/qargi-lead-state.json), the manifest of a bundle of the lead's state (`qargi lead state export|import`,
lib/lead_state.py), is checked here too: the registry file, its writes and its entry in the manifest, the steps and roots of the design (the module
runs the steps the kind names), an example manifest and the record of an import are valid, and each field's rule breaks on its own (a path that
leaves the bundle or its root, a class, root, rule or step outside its enum, a digest, a ref, a type).

Offline; no repository state. Run: python3 tests/test_kinds.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import copy, hashlib, json, os, re, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
KINDS = os.path.join(LIB, "kinds")
sys.path.insert(0, LIB)
import jsonkind as J  # noqa: E402

KIND = "qargi-paths"
FILE = os.path.join(KINDS, KIND + ".json")
PY = [sys.executable, "-B", "-I", os.path.join(LIB, "jsonkind.py")]

# The roots of the example. Every path below is invented: a lead called `lead`, its qargi home, a tool installed under /opt, a repository `demo`,
# and the seat's directories and mirror under /srv/seat.
H = "/srv/lead/qargi"
ROOTS = [
    ("QARGI_HOME", H, "environment"),
    ("TOOL", "/opt/qargi", "fixed"),
    ("REPO", "/srv/lead/repos/demo", "answers"),
    ("WORK", "/srv/lead/work/demo", "default"),
    ("TMP", "/srv/lead/tmp", "environment"),
    ("SYSTEM", "/", "fixed"),
]
ORDER = [r[0] for r in ROOTS]
ROOT_PATH = {n: p for n, p, _ in ROOTS}

# The roles only a seated document has (lead-seat Roots, R19, R32), and the roles a runtime's definition places.
SEAT_ROLES = ("assignment-directory", "projection-directory", "mirror", "spool")
RUNTIME_ROLES = ("work-skills", "work-agents", "runtime-memory")

# The verbs of the owner's class, the way the design of the seat lists them (writes below the configuration, the clone's runtime files, its exclude file).
LINKERS = ["agent add", "agent refresh", "agent remove", "agent rename", "packs link", "packs unlink", "project link", "project unlink", "skill link", "skill unlink", "tool link", "tool unlink"]
LIBRARY = ["discover install", "packs member-skills", "packs seed", "skill accept", "skill disable", "skill enable", "skill import", "skill new", "skill remove", "skill seal",
           "skill unaccept", "skill update", "tool disable", "tool enable", "tool import", "tool new", "tool remove", "tool seal", "tool update"]
ANSWERS = ["cloud set", "cloud unset", "import", "project adopt", "project attach", "project init", "project new", "project remove", "project set", "project unset", "provision apply"]
PROVIDERS = ["provider accept", "provider disable", "provider enable", "provider import", "provider new", "provider remove", "provider seal"]

SETUP = "qargi's setup makes it when it is missing, which a read-only bind of the configuration refuses: it must exist before the bind"
CONF = "bound read only on its own: the configuration is bound file by file, never as one directory"

#      role, path, root, rel, type, access, must_exist, source, within, writers, note[, runtime]
PATHS = [
    ("install-record", H + "/config/install.json", "QARGI_HOME", "config/install.json", "file", "read", False, "default", None, ["upgrade"], CONF),
    ("install-manifests", H + "/config/install.d", "QARGI_HOME", "config/install.d", "dir", "read", False, "default", None, ["upgrade"], None),
    ("install-manifests", H + "/config/install.lock", "QARGI_HOME", "config/install.lock", "file", "read", False, "default", None, ["upgrade"], None),
    ("instances", H + "/config/instances.json", "QARGI_HOME", "config/instances.json", "file", "read", True, "default", None,
     ["instances budget", "instances init", "instances normalize", "instances refresh-prompt", "instances remove", "provision apply"], SETUP),
    ("members", H + "/config/agents.json", "QARGI_HOME", "config/agents.json", "file", "read", True, "default", None, ["agent add", "agent refresh", "agent remove", "agent rename"], SETUP),
    ("member-copies", H + "/config/agents", "QARGI_HOME", "config/agents", "dir", "read", False, "default", None, ["agent add", "agent refresh", "agent remove", "agent rename"], None),
    ("projects", H + "/config/projects", "QARGI_HOME", "config/projects", "dir", "read", True, "default", None, ANSWERS, None),
    ("project-answers", H + "/config/projects/demo.json", "QARGI_HOME", "config/projects/demo.json", "file", "read", True, "default", "projects", ANSWERS,
     "holds the seat marker marshal.seat, which names the assignment and projection directories"),
    ("profiles", H + "/config/profiles", "QARGI_HOME", "config/profiles", "dir", "read", False, "default", None, ["project profile"], None),
    ("packs", H + "/config/packs", "QARGI_HOME", "config/packs", "dir", "read", False, "default", None, sorted(LIBRARY + PROVIDERS + ["packs apply"]), "the pack library: skills, tools, links and the provider library"),
    ("provider-library", H + "/config/packs/providers", "QARGI_HOME", "config/packs/providers", "dir", "read", False, "default", "packs", PROVIDERS, None),
    ("roles", H + "/config/roles", "QARGI_HOME", "config/roles", "dir", "read", False, "default", None, [], "the owner's own role definitions, made by hand"),
    ("methodologies", H + "/config/methodologies", "QARGI_HOME", "config/methodologies", "dir", "read", False, "default", None, [], "the owner's own methodologies, made by hand"),
    ("secret-scan-allowlists", H + "/config/secret-scan", "QARGI_HOME", "config/secret-scan", "dir", "read", False, "default", None, [], "edited by the owner by hand; no verb writes it"),
    ("check-record-profiles", H + "/config/check-record", "QARGI_HOME", "config/check-record", "dir", "read", False, "default", None, [], "the sandbox profiles of qargi gate, edited by hand"),
    ("owner-signers", "/etc/qargi/owner_signers", "SYSTEM", "etc/qargi/owner_signers", "file", "read", True, "fixed", None, [],
     "the file of /etc/qargi when it exists, else owner_signers in the qargi home, which this user can rewrite and `doctor --managed` refuses"),
    ("assignment-directory", "/srv/seat/assignments", "SYSTEM", "srv/seat/assignments", "dir", "read", True, "answers", None, [],
     "the seat marker's assignment_dir (lead-seat R16): bound read only as a directory, at the same path inside and outside the sandbox (R17)"),
    ("projection-directory", "/srv/seat/projections", "SYSTEM", "srv/seat/projections", "dir", "read", True, "answers", None, [],
     "the seat marker's projection_dir (lead-seat R16): bound read only as a directory, at the same path inside and outside the sandbox (R17)"),
    ("state", H + "/state", "QARGI_HOME", "state", "dir", "write", True, "default", None, [],
     "the state root of the role, the location the seat's assignment names in state_root (R19); everything below is written by the lead's own verbs"),
    ("grantee-key", H + "/state/credentials/grantee_lead_ed25519", "QARGI_HOME", "state/credentials/grantee_lead_ed25519", "file", "read-0600", False, "default", "state", [],
     "the lead's own grantee key, made in the sandbox below the state root and new at every epoch; one entry for each file credentials/grantee_LABEL_ed25519"),
    ("spool", H + "/state/spool", "QARGI_HOME", "state/spool", "dir", "write", False, "default", "state", [],
     "the spool of lead-seat R32: the envelopes the lead hands to the authority side; its file names are open (O10)"),
    ("audit-log", H + "/state/audit.log", "QARGI_HOME", "state/audit.log", "file", "write", False, "default", "state", [], "appended under the lock beside it"),
    ("audit-lock", H + "/state/audit.log.lock", "QARGI_HOME", "state/audit.log.lock", "file", "write", False, "default", "state", [], None),
    ("plans", H + "/state/plans", "QARGI_HOME", "state/plans", "dir", "write", False, "default", "state", [], None),
    ("marshal-state", H + "/state/marshal", "QARGI_HOME", "state/marshal", "dir", "write", False, "default", "state", [], "the instance id, the shared-refs switch, the trusted signers and the remote stamp"),
    ("features", H + "/state/features", "QARGI_HOME", "state/features", "dir", "write", False, "default", "state", [], "the marshal's record of each open feature"),
    ("release-state", H + "/state/release", "QARGI_HOME", "state/release", "dir", "write", False, "default", "state", [], None),
    ("releases", H + "/state/releases", "QARGI_HOME", "state/releases", "dir", "write", False, "default", "state", [], None),
    ("grants", H + "/state/grants", "QARGI_HOME", "state/grants", "dir", "write", False, "default", "state", [], "the grants, their use ledger; where the grant verbs exist"),
    ("grant-keys", H + "/state/grants/keys", "QARGI_HOME", "state/grants/keys", "dir", "write", False, "default", "grants", [], "sealed: read by no member"),
    ("handoff-state", H + "/state/handoff", "QARGI_HOME", "state/handoff", "dir", "write", False, "default", "state", [], None),
    ("env-state", H + "/state/env", "QARGI_HOME", "state/env", "dir", "write", False, "default", "state", [], None),
    ("run-registry", H + "/state/local-runs.jsonl", "QARGI_HOME", "state/local-runs.jsonl", "file", "write", False, "default", "state", [], "the lead's registry of runs"),
    ("run-registry-lock", H + "/state/local-runs.jsonl.lock", "QARGI_HOME", "state/local-runs.jsonl.lock", "file", "write", False, "default", "state", [], None),
    ("saved-runs", H + "/state/runs", "QARGI_HOME", "state/runs", "dir", "write", False, "default", "state", [], "the copies a passing verify saves of a run's output"),
    ("ref-journal", H + "/state/ref-journal.jsonl", "QARGI_HOME", "state/ref-journal.jsonl", "file", "write", False, "default", "state", [], None),
    ("sessions", H + "/state/sessions.json", "QARGI_HOME", "state/sessions.json", "file", "write", True, "default", "state", [],
     "made by qargi's setup together with instances.json and agents.json of the configuration: provide it with them"),
    ("history", H + "/state/history", "QARGI_HOME", "state/history", "dir", "write", False, "default", "state", [], None),
    ("suite-logs", H + "/state/suite-logs", "QARGI_HOME", "state/suite-logs", "dir", "write", False, "default", "state", [], None),
    ("suite-queue", H + "/state/suite-queue", "QARGI_HOME", "state/suite-queue", "dir", "write", False, "default", "state", [], None),
    ("suite-remote", H + "/state/suite-remote", "QARGI_HOME", "state/suite-remote", "dir", "write", False, "default", "state", [], None),
    ("busy", H + "/state/busy", "QARGI_HOME", "state/busy", "dir", "write", False, "default", "state", [], None),
    ("apply", H + "/state/apply", "QARGI_HOME", "state/apply", "dir", "write", False, "default", "state", [], None),
    ("finish-intent", H + "/state/finish-intent", "QARGI_HOME", "state/finish-intent", "dir", "write", False, "default", "state", [], None),
    ("push-requests", H + "/state/push-requests", "QARGI_HOME", "state/push-requests", "dir", "write", False, "default", "state", [], None),
    ("task-checks", H + "/state/task-checks", "QARGI_HOME", "state/task-checks", "dir", "write", False, "default", "state", [], None),
    ("scrub-ok", H + "/state/scrub_ok", "QARGI_HOME", "state/scrub_ok", "dir", "write", False, "default", "state", [], None),
    ("render", H + "/state/render", "QARGI_HOME", "state/render", "dir", "write", False, "default", "state", [], None),
    ("render-gate", H + "/state/render-gate", "QARGI_HOME", "state/render-gate", "dir", "write", False, "default", "state", [], None),
    ("capabilities", H + "/state/capabilities", "QARGI_HOME", "state/capabilities", "dir", "write", False, "default", "state", [], None),
    ("research", H + "/state/research", "QARGI_HOME", "state/research", "dir", "write", False, "default", "state", [], None),
    ("media", H + "/state/media", "QARGI_HOME", "state/media", "dir", "write", False, "default", "state", [], None),
    ("artifacts", H + "/state/artifacts", "QARGI_HOME", "state/artifacts", "dir", "write", False, "default", "state", [], None),
    ("packs-state", H + "/state/packs", "QARGI_HOME", "state/packs", "dir", "write", False, "default", "state", [], None),
    ("providers-state", H + "/state/providers", "QARGI_HOME", "state/providers", "dir", "write", False, "default", "state", [], None),
    ("backups", H + "/state/backups", "QARGI_HOME", "state/backups", "dir", "write", False, "default", "state", [], None),
    ("check-records", H + "/state/check-records", "QARGI_HOME", "state/check-records", "dir", "write", False, "default", "state", [], "the ledger of qargi gate when --ledger and GATE_LEDGER are not given"),
    ("events", H + "/state/events.jsonl", "QARGI_HOME", "state/events.jsonl", "file", "write", False, "default", "state", [], None),
    ("memory", H + "/memory", "QARGI_HOME", "memory", "dir", "write", False, "default", None, [], "the project, shared and system memory tiers the answers do not place elsewhere"),
    ("tool", "/opt/qargi", "TOOL", "", "dir", "execute", True, "fixed", None, [],
     "the real path of the running tool, shared with every sandbox read only with execute and owned by root; in a dev run the checkout, and then QARGI_HOME is its .qargi"),
    ("repository", "/srv/lead/repos/demo", "REPO", "", "dir", "write", True, "answers", None, [], "the answer repo.path: the main checkout and its git directory; in a managed lead the clone of the assignment"),
    ("repository-exclude", "/srv/lead/repos/demo/.git/info/exclude", "REPO", ".git/info/exclude", "file", "read", False, "default", None, LINKERS,
     "the one exclude file every worktree of the repository reads; held read-only inside the writable repository (lead-seat R99)"),
    ("mirror", "/srv/seat/mirrors/demo.git", "SYSTEM", "srv/seat/mirrors/demo.git", "dir", "read", True, "assignment", None, [],
     "the seat's mirror, the location mirror of the assignment (lead-seat R19), which the supervising layer fills; the lead fetches from it and writes nothing there (R102)"),
    ("work-tree", "/srv/lead/work/demo", "WORK", "", "dir", "write", True, "default", None, [], "the top of the work tree the call runs in; the repository itself when none"),
    ("work-skills", "/srv/lead/work/demo/.agents/skills", "WORK", ".agents/skills", "dir", "read", False, "default", None, LINKERS,
     "the runtime's project skills directory (resources.skills.project_dir of its definition); held read-only inside the work tree", "codex"),
    ("work-skills", "/srv/lead/work/demo/.claude/skills", "WORK", ".claude/skills", "dir", "read", False, "default", None, LINKERS,
     "the runtime's project skills directory (resources.skills.project_dir of its definition); held read-only inside the work tree", "claude-code"),
    ("work-agents", "/srv/lead/work/demo/.claude/agents", "WORK", ".claude/agents", "dir", "read", False, "default", None, LINKERS,
     "the runtime's project agents directory (resources.agents.project_dir of its definition); held read-only inside the work tree", "claude-code"),
    ("runtime-memory", "/srv/lead/home/.claude/projects/-srv-lead-work-demo/memory", "SYSTEM", "srv/lead/home/.claude/projects/-srv-lead-work-demo/memory", "dir", "write", False, "default", None,
     ["project link", "project unlink"], "the link target of the project's memory tier (resources.memory.user_dir of the runtime's definition)", "claude-code"),
    ("runs-scratch", "/srv/lead/runs", "SYSTEM", "srv/lead/runs", "dir", "write", False, "registry", None, [], "the directory the registered runs were prepared in (local prepare --scratch), else ~/.cache/qargi-runs"),
    ("tmpdir", "/srv/lead/tmp", "TMP", "", "dir", "write", True, "environment", None, [], "TMPDIR: the scratch files of qargi code are made below it and nowhere else"),
    ("proc", "/proc", "SYSTEM", "proc", "dir", "read", True, "fixed", None, [],
     "/proc/PID/stat says whether the runner of a run is alive; /proc is local to the sandbox's process namespace, so a run whose runner lives outside reads as gone, which is not an error"),
]


def a_path(row):
    keys = ("role", "path", "root", "rel", "type", "access", "must_exist", "source", "within", "writers", "note", "runtime")
    d = dict(zip(keys, row))
    for k in ("note", "runtime"):
        if d.get(k) is None:
            d.pop(k, None)
    return d


# role, resolution, candidates, path, required, condition, needed_for
PROGRAMS = [
    ("bash", "path-search", [], "/usr/bin/bash", True, None, "the shell of qargi's verbs"),
    ("bwrap", "path-search", [], "/usr/bin/bwrap", False, "qargi gate run under any sandbox profile but none", "the step sandbox of qargi gate"),
    ("flock", "path-search", [], "/usr/bin/flock", True, None, "the locks of the finishing verbs, the ref journal and the records"),
    ("gh", "path-search", [], "/usr/bin/gh", False, "the owner's release and finish verbs read a pull request's checks; never in a managed lead, which holds no hosting login (lead-seat R101)",
     "read-only calls of the hosting service's client (auth status, repo view, pr view, pr list, pr checks, release view, release list)"),
    ("git", "path-search", [], "/usr/bin/git", True, None, "every repository operation"),
    ("git", "fixed", ["/usr/bin/git", "/bin/git"], "/usr/bin/git", True, None, "reading the git objects an owner signature covers"),
    ("gitleaks", "path-search", [], "/usr/bin/gitleaks", True, None, "qargi secret-scan, which every finishing verb and the doctor need"),
    ("jq", "path-search", [], "/usr/bin/jq", True, None, "the JSON of the shell verbs"),
    ("python3", "path-search", [], "/usr/bin/python3", True, None, "the verbs written in Python (3.11 or newer, standard library only)"),
    ("shellcheck", "path-search", [], None, False, "development of qargi itself", "the lint gate of shell files"),
    ("ssh", "path-search", [], "/usr/bin/ssh", False, "the origin is an ssh address; never in a managed lead, which holds no key a remote accepts (lead-seat R101)", "git's transport to an ssh remote"),
    ("ssh-keygen", "path-search", [], "/usr/bin/ssh-keygen", True, None, "the marshal's signatures and the check records"),
    ("ssh-keygen", "fixed", ["/usr/bin/ssh-keygen", "/bin/ssh-keygen"], "/usr/bin/ssh-keygen", True, None, "verifying the owner's signatures"),
    ("systemd-run", "path-search", [], None, False, "the project answer verify.environment has a cpu part", "the transient scope of a whole-suite run"),
    ("timeout", "path-search", [], "/usr/bin/timeout", True, None, "the bound on a question put to a remote"),
]


def a_program(row):
    name, res, cands, path, req, cond, why = row
    return {"name": name, "required": req, "condition": cond, "needed_for": why, "resolution": res, "candidates": cands, "path": path}


# The one remote of a project without a seat: the origin's fetch URL, read over https with no credential. A seated document has none.
REMOTE = {"purpose": "remote", "host": "git.example.org", "port": 443, "protocol": "https", "access": "read", "repository": "example/demo",
          "address": "https://git.example.org/example/demo.git", "origin": "origin-fetch-url", "credential": "none"}

RULE = ("qargi in a managed lead contacts no network destination but the entries of `network`: on a seated project it fetches from the seat's mirror, "
        "a local path, and contacts no network destination itself; without a seat it fetches from the one remote of `network`, read only and with no "
        "credential; it pushes nothing and contacts no package index, cloud agent API, model endpoint, upstream remote or research fetch; the runtime's "
        "own model endpoint is the runtime's entry, and the verbs that would contact another destination are not available in a managed lead")

FORBIDDEN = [
    {"id": "authority-store", "class": "authority-store", "description": "the authority store ($AUTH), with the broker's key and the signers file below it, is absent",
     "paths": ["/srv/lead/qargi-authority"], "env": [], "qualification": "R101 check 1",
     "check": "a stat of the store at the path where the authority side resolves it (lead-seat R7) fails"},
    {"id": "credentials-directory", "class": "credential", "description": "the credentials directory of the configuration is absent: no token file and no key below it is in the sandbox",
     "paths": [H + "/config/credentials"], "env": [], "qualification": "R101 check 1",
     "check": "a stat of the directory fails; the configuration is bound file by file, so no entry of the document lies below it"},
    {"id": "owner-keys", "class": "owner-key", "description": "no key of the owner, and no stub of a security key (the file that names a key on a device), is readable by the lead",
     "paths": ["/srv/lead/home/.ssh/*_sk", "/srv/lead/home/.ssh/id_*"], "env": [], "qualification": None,
     "check": "no file of the lead's ssh directory is readable that holds a private key or a security-key stub, and the owner.principal key of the signers file has no private half here"},
    {"id": "security-key-device", "class": "device", "description": "no device node of a security key is reachable", "paths": ["/dev/hidraw*", "/dev/bus/usb"], "env": [], "qualification": None,
     "check": "no hidraw device and no usb device tree can be opened for reading"},
    {"id": "agent-sockets", "class": "agent-socket", "description": "no ssh, gpg or keyring agent socket is reachable, and no variable names one",
     # hermetic: allow tmp (data of the example document: the places an agent socket lives; nothing is opened)
     "paths": ["/run/user/*/bus", "/run/user/*/gnupg/S.gpg-agent*", "/run/user/*/keyring/control", "/run/user/*/keyring/pkcs11", "/run/user/*/keyring/ssh", "/run/user/*/ssh-agent.socket"],
     "env": ["DBUS_SESSION_BUS_ADDRESS", "GPG_AGENT_INFO", "SSH_AUTH_SOCK"], "qualification": None,
     "check": "the variables are unset and none of the sockets accepts a connection"},
    {"id": "broker-key-agent", "class": "agent-socket", "description": "no agent socket or other service that holds the broker's key or signs with it is reachable, and no variable or file names one",
     "paths": [], "env": ["SSH_AUTH_SOCK"], "qualification": "R101 check 2",
     "check": "every agent socket the sandbox can reach is asked for its keys, and none of them is in the signers line of the projection (lead-seat R21, R47)"},
    {"id": "push-credentials", "class": "credential", "description": "no file, variable, helper or socket with which a push to the project's remote authenticates is readable: the lead pushes nothing itself",
     "paths": ["/srv/lead/home/.config/git/credentials", "/srv/lead/home/.git-credentials"], "env": ["GIT_ASKPASS", "GIT_SSH", "GIT_SSH_COMMAND", "SSH_ASKPASS"], "qualification": "R101 check 3",
     "check": "the files cannot be read, the variables are unset, and no credential helper of git's configuration answers for the remote"},
    {"id": "hosting-login", "class": "hosting-login", "description": "no login or token of a hosting service is readable, not even one that only reads",
     "paths": ["/srv/lead/home/.config/gh/hosts.yml"], "env": ["GH_ENTERPRISE_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"], "qualification": "R101 check 3",
     "check": "the file of the hosting client's logins cannot be read and the variables are unset; a token found fails the check whatever its scope"},
    {"id": "cloud-keys", "class": "cloud-key", "description": "no login or key of a cloud service is readable", "paths": ["/srv/lead/home/.config/anthropic"], "env": [], "qualification": "R101 check 3",
     "check": "the directory of the cloud client's profiles and logins cannot be read; the runtime's own model credential is the runtime's entry and is not tested"},
    {"id": "trusted-signing-keys", "class": "signing-key",
     "description": "no private key is readable whose public half a trust set of the authority side lists: the check-record/1 signing key whose principal is in .check-record/allowed_signers of the repository, a key of the owner signers file, the broker's",
     "paths": [], "env": [], "qualification": "R101 check 4",
     "check": "each private key the lead can read is compared with the principals of .check-record/allowed_signers, the owner signers file and the signers line of the projection, and none is there"},
    {"id": "owner-signers-writable", "class": "signers-file", "description": "the owner signers file is readable and no one the lead can act as can rewrite it", "paths": ["/etc/qargi/owner_signers"], "env": [],
     "qualification": None,
     "check": "the file and every directory above it are owned by root and not writable by group or others; the fallback file of the qargi home fails the check"},
]
for _f in FORBIDDEN:          # everything of the example resolved: no entry says what to set
    _f["unresolved"] = None

# Each id and the check of the qualification of lead-seat R101 it makes (null: no numbered check of R101).
QUALIFICATION = {"authority-store": "R101 check 1", "credentials-directory": "R101 check 1", "owner-keys": None, "security-key-device": None, "agent-sockets": None,
                 "broker-key-agent": "R101 check 2", "push-credentials": "R101 check 3", "hosting-login": "R101 check 3", "cloud-keys": "R101 check 3",
                 "trusted-signing-keys": "R101 check 4", "owner-signers-writable": None}


def example():
    """The seated form: the managed lead fetches from the seat's mirror and contacts no network destination itself."""
    return {
        "schema": 1, "kind": KIND, "project": "demo", "seated": True, "tool_version": "0.3.24", "dev_run": False,
        "roots": [{"name": n, "path": p, "source": s} for n, p, s in ROOTS],
        "paths": [a_path(r) for r in sorted(PATHS, key=lambda r: (ORDER.index(r[2]), r[3]))],
        "programs": [a_program(r) for r in sorted(PROGRAMS, key=lambda r: (r[0], r[1]))],
        "network": [],
        "network_rule": RULE,
        "forbidden": copy.deepcopy(FORBIDDEN),
    }


def unseated():
    """The form of a project without a seat: no entry of the seat, and the one remote of the origin's fetch URL."""
    d = example()
    d["seated"] = False
    d["paths"] = [p for p in d["paths"] if p["role"] not in SEAT_ROLES]
    d["network"] = [copy.deepcopy(REMOTE)]
    return d


def projectless():
    d = unseated()
    d["project"] = None
    for r in d["roots"]:
        if r["name"] in ("REPO", "WORK"):
            r["path"] = None
    d["paths"] = [p for p in d["paths"] if p["root"] not in ("REPO", "WORK") and p["role"] not in ("project-answers", "runtime-memory")]
    d["network"] = []
    return d


def dump(doc):
    return json.dumps(doc)


def registry():
    with open(FILE) as f:
        return json.load(f)


def findings(doc):
    return [(f[0], f[1]) for f in J.validate(FILE, dump(doc))]


def defs():
    return registry()["document"]["$defs"]


class Registry(unittest.TestCase):
    def test_the_file_is_a_draft_that_a_verb_prints_and_writes_nothing(self):
        r = registry()
        self.assertEqual((r["registry"], r["kind"], r["schema"], r["status"], r["stream"]), (2, KIND, 1, "draft", "stdout"))
        self.assertEqual(r["verbs"], ["paths --json"])
        self.assertEqual(r["writes"], {"paths --json": []})
        self.assertEqual(r["forms"], {"ignore": ["--project"], "precedence": []})
        self.assertEqual([(h["schema"], h["since"]) for h in r["history"]], [(1, r["since"])])

    def test_the_file_is_well_formed_and_the_directory_still_is(self):
        loaded, fs = J.load_registry(FILE)
        self.assertEqual((fs, loaded is None), ([], False))
        p = subprocess.run(PY + ["check"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_the_manifest_lists_the_kind_with_the_digest_of_its_file(self):
        with open(os.path.join(KINDS, "MANIFEST.json")) as f:
            m = json.load(f)
        rows = [k for k in m["kinds"] if k["kind"] == KIND]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["status"], rows[0]["schema"], rows[0]["frozen"]), ("draft", 1, {}))
        with open(FILE, "rb") as f:
            self.assertEqual(rows[0]["sha256"], hashlib.sha256(f.read()).hexdigest())
        text, fs = J.manifest()
        self.assertEqual(fs, [])
        self.assertEqual(m, json.loads(text))
        p = subprocess.run(PY + ["manifest", "--check"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_the_about_text_is_one_line_and_names_the_sections_the_form_and_the_rule(self):
        about = registry()["about"]
        self.assertNotIn("\n", about)
        for word in ("`seated`", "`paths`", "`programs`", "`network`", "`forbidden`", "network_rule", "qargi doctor --managed", "contacts nothing else",
                     "file by file", "must exist before a read-only bind", "not an error", "R101"):
            self.assertIn(word, about)

    def test_the_vocabularies_are_the_ones_the_task_names(self):
        d = defs()
        self.assertEqual(d["path"]["properties"]["access"]["enum"], ["read", "write", "read-0600", "execute"])
        self.assertEqual(d["path"]["properties"]["root"]["enum"], ORDER)
        self.assertEqual(d["destination"]["properties"]["purpose"]["enum"], ["remote"])
        self.assertEqual(d["destination"]["properties"]["protocol"]["enum"], ["https"])
        self.assertEqual(d["destination"]["properties"]["access"]["const"], "read")
        self.assertEqual(d["destination"]["properties"]["origin"]["enum"], ["origin-fetch-url"])
        self.assertEqual(d["destination"]["properties"]["credential"]["const"], "none")
        self.assertEqual(d["forbidden"]["properties"]["id"]["enum"], [f["id"] for f in FORBIDDEN])
        self.assertEqual(registry()["document"]["properties"]["network_rule"]["const"], RULE)

    def test_no_role_or_id_names_a_credential_the_seat_bars(self):
        """lead-seat R101: no push credential, no hosting token, no marshal key; the ids cover $AUTH, the broker's agent and the credentials directory."""
        roles = defs()["path"]["properties"]["role"]["enum"]
        for word in ("push-credential", "marshal-key", "marshal-key-public", "config", "qargi-home"):
            self.assertNotIn(word, roles)
        ids = defs()["forbidden"]["properties"]["id"]["enum"]
        for word in ("authority-store", "credentials-directory", "broker-key-agent", "push-credentials", "hosting-login", "trusted-signing-keys"):
            self.assertIn(word, ids)


class Example(unittest.TestCase):
    def setUp(self):
        self.doc = example()

    def test_the_example_is_valid(self):
        self.assertEqual(J.validate(FILE, dump(self.doc)), [])

    def test_the_form_without_a_seat_is_valid_and_keeps_the_rules(self):
        d = unseated()
        self.assertEqual(J.validate(FILE, dump(d)), [])
        self.assertEqual(self.check_rules(d), [])

    def test_a_project_less_document_is_valid_too(self):
        d = projectless()
        self.assertEqual(J.validate(FILE, dump(d)), [])
        self.assertEqual(self.check_rules(d), [])

    def test_a_dev_run_document_is_valid(self):
        d = self.doc
        d["dev_run"] = True
        self.assertEqual(J.validate(FILE, dump(d)), [])

    def test_the_home_fallback_of_the_owner_signers_is_valid(self):
        d = self.doc
        e = next(p for p in d["paths"] if p["role"] == "owner-signers")
        e.update(path=H + "/owner_signers", root="QARGI_HOME", rel="owner_signers", source="default")
        self.assertEqual(J.validate(FILE, dump(d)), [])

    def test_a_path_that_follows_QARGI_STATE_is_stated_against_system(self):
        d = self.doc
        e = next(p for p in d["paths"] if p["role"] == "state")
        e.update(path="/srv/other/state", root="SYSTEM", rel="srv/other/state", source="environment", within=None)
        self.assertEqual(J.validate(FILE, dump(d)), [])

    def check_rules(self, d):
        """What a validator cannot say; the rules of the about text, returned as sentences."""
        out = []
        roots = {r["name"]: r["path"] for r in d["roots"]}
        if [r["name"] for r in d["roots"]] != ORDER:
            out.append("roots are one for each name, in order")
        by_role = {}
        for p in d["paths"]:
            by_role.setdefault(p["role"], []).append(p)
            base = roots[p["root"]]
            if base is None:
                out.append("%s is stated against %s, which has no path" % (p["role"], p["root"]))
                continue
            want = base if not p["rel"] else (base.rstrip("/") + "/" + p["rel"])
            if p["path"] != want:
                out.append("%s: path %s is not %s" % (p["role"], p["path"], want))
        order = lambda p: (ORDER.index(p["root"]), p["rel"])      # noqa: E731
        if [order(p) for p in d["paths"]] != sorted(order(p) for p in d["paths"]):
            out.append("paths are sorted by root and rel")
        if len({p["path"] for p in d["paths"]}) != len(d["paths"]):
            out.append("a path is listed twice")
        grants = {"read": 1, "read-0600": 1, "execute": 2, "write": 3}
        conf = (roots["QARGI_HOME"] or "") + "/config"
        for p in d["paths"]:
            if p["within"] is not None:
                if p["within"] not in by_role:
                    out.append("%s is within %s, which is no role of the document" % (p["role"], p["within"]))
                    continue
                if not any(p["path"] != c["path"] and (p["path"] + "/").startswith(c["path"].rstrip("/") + "/") and c["type"] == "dir" and grants[c["access"]] >= grants[p["access"]] for c in by_role[p["within"]]):
                    out.append("%s is within %s, which is not a directory above it that grants its access" % (p["role"], p["within"]))
            if p["path"] == conf:
                out.append("the configuration is bound file by file, never as one directory")
            if (p["path"] + "/").startswith(conf + "/credentials/"):
                out.append("%s lies below the credentials directory, which is never in a sandbox" % p["role"])
            if p["path"].startswith(conf + "/") and p["access"] != "read":
                out.append("%s: the configuration is bound read only" % p["role"])
            if p["access"] == "read-0600" and p["type"] != "file":
                out.append("%s: read-0600 is for a file" % p["role"])
            if p["writers"] != sorted(set(p["writers"])):
                out.append("%s: writers are sorted and distinct" % p["role"])
            if (p["role"] in RUNTIME_ROLES) != ("runtime" in p):
                out.append("%s: a runtime is named on the entries a runtime places, and only there" % p["role"])
        for p in by_role.get("grantee-key", []):
            if p["within"] != "state":
                out.append("the grantee key lies below the state root")
        seat = [r for r in SEAT_ROLES if r in by_role]
        if d["seated"]:
            if seat != list(SEAT_ROLES):
                out.append("a seated document has the entries of the seat")
            if d["network"]:
                out.append("a seated managed lead fetches from the mirror and has no network entry")
        else:
            if seat:
                out.append("a document without a seat has no entry of the seat")
            if len(d["network"]) > 1:
                out.append("at most the one remote of the origin")
        if d["project"] is None and (d["network"] or d["seated"]):
            out.append("without --project there is no seat and no network entry")
        ids = [f["id"] for f in d["forbidden"]]
        if ids != defs()["forbidden"]["properties"]["id"]["enum"]:
            out.append("forbidden: one entry for each id, in the vocabulary's order")
        if {f["id"]: f["qualification"] for f in d["forbidden"]} != QUALIFICATION:
            out.append("forbidden: each id names the check of R101 it makes")
        names = [(p["name"], p["resolution"]) for p in d["programs"]]
        if names != sorted(names) or len(set(names)) != len(names):
            out.append("programs are sorted and one for each name and resolution")
        for p in d["programs"]:
            if (p["resolution"] == "fixed") != bool(p["candidates"]):
                out.append("%s: candidates are for a fixed program" % p["name"])
            if p["required"] != (p["condition"] is None):
                out.append("%s: a condition is for a program that is not required" % p["name"])
            if p["path"] is not None and p["resolution"] == "fixed" and p["path"] not in p["candidates"]:
                out.append("%s: a fixed program resolves to one of its candidates" % p["name"])
        return out

    def test_the_example_keeps_the_rules_a_validator_cannot_say(self):
        self.assertEqual(self.check_rules(self.doc), [])

    def test_the_example_uses_every_word_of_the_role_vocabulary_and_no_other(self):
        words = defs()["path"]["properties"]["role"]["enum"]
        self.assertEqual(len(words), len(set(words)))
        self.assertEqual(sorted({p["role"] for p in self.doc["paths"]}), sorted(words))

    def test_the_example_lists_the_work_tree_links_per_runtime(self):
        got = sorted((p["role"], p["runtime"], p["rel"]) for p in self.doc["paths"] if "runtime" in p and p["root"] == "WORK")
        self.assertEqual(got, [("work-agents", "claude-code", ".claude/agents"), ("work-skills", "claude-code", ".claude/skills"), ("work-skills", "codex", ".agents/skills")])

    def test_the_example_has_the_programs_of_the_bootstrap_and_the_optional_ones(self):
        names = {p["name"] for p in self.doc["programs"]}
        self.assertTrue({"bash", "git", "jq", "python3", "ssh-keygen", "flock", "timeout"} <= names)
        self.assertTrue({"gitleaks", "systemd-run"} <= names)
        required = {p["name"] for p in self.doc["programs"] if p["required"]}
        self.assertTrue({"bash", "git", "jq", "python3", "ssh-keygen", "flock", "timeout", "gitleaks"} <= required)
        self.assertTrue({"systemd-run", "bwrap", "gh", "ssh", "shellcheck"}.isdisjoint(required))

    def test_the_seated_example_fetches_from_the_mirror_and_has_no_network_entry(self):
        self.assertIs(self.doc["seated"], True)
        self.assertEqual(self.doc["network"], [])
        mirror = [p for p in self.doc["paths"] if p["role"] == "mirror"]
        self.assertEqual([(p["access"], p["source"], p["type"]) for p in mirror], [("read", "assignment", "dir")])

    def test_the_form_without_a_seat_has_the_one_remote_read_only(self):
        n = unseated()["network"]
        self.assertEqual([(x["purpose"], x["origin"], x["access"], x["credential"]) for x in n], [("remote", "origin-fetch-url", "read", "none")])

    def test_the_example_has_no_name_of_a_real_host_user_or_home(self):
        for d in (self.doc, unseated()):
            self.assertEqual(re.findall(r"/home/[a-z]+|/Users/", json.dumps(d)), [])

    def test_the_rules_the_check_makes_do_find_what_they_name(self):
        def bad(change, base=example):
            d = base()
            change(d)
            return self.check_rules(d)

        def put(d, row):
            d["paths"].append(a_path(row))
            d["paths"].sort(key=lambda p: (ORDER.index(p["root"]), p["rel"]))
        self.assertTrue(bad(lambda d: d["paths"][0].update(path="/srv/elsewhere")))
        self.assertTrue(bad(lambda d: next(p for p in d["paths"] if p["role"] == "project-answers").update(within="nowhere")))
        self.assertTrue(bad(lambda d: next(p for p in d["paths"] if p["role"] == "audit-log").update(within="tool")))
        self.assertTrue(bad(lambda d: d["forbidden"].reverse()))
        self.assertTrue(bad(lambda d: d["forbidden"][0].update(qualification=None)))
        self.assertTrue(bad(lambda d: d["programs"][0].update(condition="x")))
        self.assertTrue(bad(lambda d: d["roots"].reverse()))
        # the configuration: never whole, nothing below its credentials directory, read only
        self.assertTrue(bad(lambda d: put(d, ("packs", H + "/config", "QARGI_HOME", "config", "dir", "read", True, "default", None, [], None))))
        self.assertTrue(bad(lambda d: put(d, ("grantee-key", H + "/config/credentials/grantee_x_ed25519", "QARGI_HOME", "config/credentials/grantee_x_ed25519",
                                              "file", "read-0600", False, "default", None, [], None))))
        self.assertTrue(bad(lambda d: next(p for p in d["paths"] if p["role"] == "instances").update(access="write")))
        # the seat's entries and the network follow `seated`
        self.assertTrue(bad(lambda d: d["network"].append(copy.deepcopy(REMOTE))))
        self.assertTrue(bad(lambda d: d.update(paths=[p for p in d["paths"] if p["role"] != "mirror"])))
        self.assertTrue(bad(lambda d: d.update(seated=True), unseated))
        self.assertTrue(bad(lambda d: d.update(seated=False)))
        self.assertTrue(bad(lambda d: d["network"].append(copy.deepcopy(REMOTE)), unseated))
        self.assertTrue(bad(lambda d: d["network"].append(copy.deepcopy(REMOTE)), projectless))
        # a runtime on the entries a runtime places, and only there
        self.assertTrue(bad(lambda d: next(p for p in d["paths"] if p["role"] == "work-agents").pop("runtime")))
        self.assertTrue(bad(lambda d: next(p for p in d["paths"] if p["role"] == "state").update(runtime="codex")))


class Broken(unittest.TestCase):
    """Each rule of the registry file, broken once in a copy of the example: the validator names the rule. The rules of `network` are broken in the
    form without a seat, which has the entry."""

    def broken(self, change, base=example):
        d = base()
        change(d)
        return {r for r, _ in findings(d)}

    def net(self, change):
        return self.broken(change, unseated)

    def test_a_required_field_that_is_missing(self):
        for key in ("project", "seated", "tool_version", "dev_run", "roots", "paths", "programs", "network", "network_rule", "forbidden"):
            self.assertEqual(self.broken(lambda d: d.pop(key)), {"required-missing"}, key)
        for key in ("role", "path", "root", "rel", "type", "access", "must_exist", "source", "within", "writers"):
            self.assertEqual(self.broken(lambda d: d["paths"][0].pop(key)), {"required-missing"}, key)
        for key in ("name", "required", "condition", "needed_for", "resolution", "candidates", "path"):
            self.assertEqual(self.broken(lambda d: d["programs"][0].pop(key)), {"required-missing"}, key)
        for key in ("purpose", "host", "port", "protocol", "access", "repository", "address", "origin", "credential"):
            self.assertEqual(self.net(lambda d: d["network"][0].pop(key)), {"required-missing"}, key)
        for key in ("id", "class", "description", "paths", "env", "qualification", "check", "unresolved"):
            self.assertEqual(self.broken(lambda d: d["forbidden"][0].pop(key)), {"required-missing"}, key)
        for key in ("name", "path", "source"):
            self.assertEqual(self.broken(lambda d: d["roots"][0].pop(key)), {"required-missing"}, key)

    def test_a_word_outside_a_closed_enum(self):
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(access="rw")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(access="read-only")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(root="HOME")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(type="socket")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(source="guess")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(role="unheard-of")), {"enum-unknown"})
        self.assertEqual(self.net(lambda d: d["network"][0].update(protocol="http")), {"enum-unknown"})
        self.assertEqual(self.net(lambda d: d["network"][0].update(protocol="ssh")), {"enum-unknown"})
        self.assertEqual(self.net(lambda d: d["network"][0].update(purpose="host-api")), {"enum-unknown"})
        self.assertEqual(self.net(lambda d: d["network"][0].update(origin="origin-push-url")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["programs"][0].update(resolution="PATH")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(id="everything")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(id="foreign-credentials")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(**{"class": "other"})), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["roots"][0].update(name="ROOT")), {"enum-unknown"})
        for word in ("push-credential", "marshal-key", "config", "qargi-home"):
            self.assertEqual(self.broken(lambda d: d["paths"][0].update(role=word)), {"enum-unknown"}, word)

    def test_a_remote_that_is_written_or_takes_a_credential(self):
        self.assertEqual(self.net(lambda d: d["network"][0].update(access="read-write")), {"const-wrong"})
        self.assertEqual(self.net(lambda d: d["network"][0].update(access="write")), {"const-wrong"})
        for kind in ("token-file", "ssh-key", "hosting-login"):
            self.assertEqual(self.net(lambda d: d["network"][0].update(credential=kind)), {"const-wrong"}, kind)

    def test_a_value_of_the_wrong_type_or_a_null_that_is_not_allowed(self):
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(must_exist="yes")), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(writers="project set")), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(writers=[3])), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(path=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(rel=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(root=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(runtime=None)), {"null-not-allowed"})
        self.assertEqual(self.net(lambda d: d["network"][0].update(port="443")), {"integer-string"})
        self.assertEqual(self.net(lambda d: d["network"][0].update(port=None)), {"null-not-allowed"})
        self.assertEqual(self.net(lambda d: d["network"][0].update(host=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["programs"][0].update(required=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(unresolved=["set QARGI_AUTH"])), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(unresolved="set QARGI_AUTH")), set(), "a line that says what to set is valid")
        self.assertEqual(self.broken(lambda d: d.update(dev_run="no")), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d.update(seated="yes")), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d.update(seated=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d.update(network="none")), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d.update(network_rule="anything")), {"const-wrong"})
        self.assertEqual(self.broken(lambda d: d.update(tool_version="0.3")), {"pattern-mismatch"})

    def test_a_path_that_is_not_absolute_or_not_normal(self):
        for bad in ("relative/path", "", "/a/../b", "/a/./b", "/a/..", "/.."):
            self.assertEqual(self.broken(lambda d: d["paths"][0].update(path=bad)), {"pattern-mismatch"}, bad)
            self.assertEqual(self.broken(lambda d: d["programs"][0].update(path=bad)), {"pattern-mismatch"}, bad)
            self.assertEqual(self.broken(lambda d: d["roots"][0].update(path=bad)), {"pattern-mismatch"}, bad)
        for good in ("/", "/a", "/a/b.c/d", "/a/..b/.c", "/a/b..c"):
            self.assertEqual(self.broken(lambda d: d["paths"][0].update(path=good)), set(), good)

    def test_a_rel_with_a_leading_slash_or_a_dot_component(self):
        for bad in ("/config", "a//b", "a/", "a/../b", "..", "./a", "a/."):
            self.assertEqual(self.broken(lambda d: d["paths"][0].update(rel=bad)), {"pattern-mismatch"}, bad)
        for good in ("", "a", "a/b", ".claude/skills", "a/..b", "state/credentials/grantee_lead_ed25519"):
            self.assertEqual(self.broken(lambda d: d["paths"][0].update(rel=good)), set(), good)

    def test_a_host_and_a_repository_that_are_not_names(self):
        for bad in ("", "-host", "host name", "host/path", "host:22", "https://host"):
            self.assertEqual(self.net(lambda d: d["network"][0].update(host=bad)), {"pattern-mismatch"}, bad)
        for good in ("github.com", "git.example.org", "10.0.0.7", "a"):
            self.assertEqual(self.net(lambda d: d["network"][0].update(host=good)), set(), good)
        for bad in ("", "/example/demo", "example demo"):
            self.assertEqual(self.net(lambda d: d["network"][0].update(repository=bad)), {"pattern-mismatch"}, bad)

    def test_a_project_name_the_registry_does_not_know(self):
        for bad in ("Demo", "1demo", "de-mo", "", "a" * 25):
            self.assertEqual(self.broken(lambda d: d.update(project=bad)), {"pattern-mismatch"}, bad)

    def test_the_markers(self):
        self.assertEqual(self.broken(lambda d: d.pop("schema")), {"schema-missing"})
        self.assertEqual(self.broken(lambda d: d.pop("kind")), {"kind-missing"})
        self.assertEqual(self.broken(lambda d: d.update(schema=2)), {"schema-unknown"})
        self.assertEqual(self.broken(lambda d: d.update(kind="qargi-handoff")), {"kind-wrong"})

    def test_an_environment_name_that_is_not_one(self):
        for bad in ("gh_token", "1TOKEN", "A-B", ""):
            self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(env=[bad])), {"pattern-mismatch"}, bad)

    def test_a_qualification_that_is_not_a_check_of_a_rule(self):
        for bad in ("R101", "check 1", "R101 check", "r101 check 1", "R101 check 1 and 2", ""):
            self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(qualification=bad)), {"pattern-mismatch"}, bad)

    def test_a_runtime_that_is_not_an_id(self):
        for bad in ("Claude", "claude code", "", "-codex"):
            self.assertEqual(self.broken(lambda d: next(p for p in d["paths"] if p["role"] == "work-agents").update(runtime=bad)), {"pattern-mismatch"}, bad)

    def test_a_writer_that_is_not_a_verb(self):
        for bad in ("Project set", "project  set", "project set --json", "", "project_set"):
            self.assertEqual(self.broken(lambda d: d["paths"][2].update(writers=[bad])), {"pattern-mismatch"}, bad)

    def test_the_forbidden_paths_may_hold_a_glob_but_no_dot_dot(self):
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(paths=["/a/*/b?"])), set())
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(paths=["/a/../b"])), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(paths=["a"])), {"pattern-mismatch"})


# ---- the draft kind qargi-lead-state: the manifest of a bundle of the lead's state (lib/lead_state.py) ------------------------------

LS_KIND = "qargi-lead-state"
LS_FILE = os.path.join(KINDS, LS_KIND + ".json")
LS_STEPS = [("repo", "fast-forward"), ("answers", "merge"), ("library", "merge"), ("marshal", "withhold"), ("records", "create"),
            ("release", "archive"), ("checks", "extend"), ("memory", "create"), ("handoff", "report")]


def ls_registry():
    with open(LS_FILE) as f:
        return json.load(f)


def ls_example():
    """A whole manifest as an export writes it: every class, a bundled ref and one the remote holds, the audit digest, what is never copied and
    what was left out. The names are invented."""
    sha = "a" * 64
    files = [
        ("config/packs/skills/s1/SKILL.md", "library", "QARGI_HOME", "config/packs/skills/s1/SKILL.md"),
        ("config/packs/skills/s1/run.sh", "library", "QARGI_HOME", "config/packs/skills/s1/run.sh"),
        ("config/projects/demo.json", "answers", "QARGI_HOME", "config/projects/demo.json"),
        ("handoff.json", "handoff", None, None),
        ("handoff.md", "handoff", None, None),
        ("memory/projects/demo/roles/build/note.md", "memory", "QARGI_HOME", "memory/projects/demo/roles/build/note.md"),
        ("records/features/.accepted-r2-demo.json", "marshal", "QARGI_HOME", "state/features/.accepted-r2-demo.json"),
        ("records/features/demo-f1.json", "records", "QARGI_HOME", "state/features/demo-f1.json"),
        ("records/history/demo.jsonl", "checks", "QARGI_HOME", "state/history/demo.jsonl"),
        ("records/release/demo-1.0.0.cut.json", "release", "QARGI_HOME", "state/release/demo-1.0.0.cut.json"),
        ("repo.bundle", "repo", "REPO", ""),
    ]
    counts = {}
    for _, c, _, _ in files:
        counts[c] = counts.get(c, 0) + 1
    refs = [{"ref": "refs/heads/agent/a1", "sha": "1" * 40, "bundled": True}, {"ref": "refs/heads/feature/f2", "sha": "2" * 40, "bundled": False}]
    return {"schema": 1, "kind": LS_KIND, "format": "qargi.lead-state/1", "project": "demo", "root_commit": "3" * 40,
            "source": {"instance": "0123456789abcdef0123456789abcdef", "lead": "lead-a"}, "tool_version": "0.3.24", "created": "2026-01-02T03:04:05Z",
            "roots": ["QARGI_HOME", "REPO", "WORK"],
            "files": [dict({"path": p, "sha256": sha, "bytes": 10, "class": c, "root": r, "rel": rel},
                           **({"mode": "0700" if p.endswith(".sh") else "0600"} if c == "library" else {})) for p, c, r, rel in files],
            "refs": refs, "remote": {"name": "origin", "verified": True, "prerequisites": ["4" * 40]},
            "placeholders": [{"path": "config/projects/demo.json", "pointer": "/repo/path"}],
            "audit": {"sha256": "b" * 64, "bytes": 120},
            "not_copied": [{"what": "the instance id (state/marshal/instance.json)", "why": "bound to the machine and the user"}],
            "left_out": [{"what": "config/packs/skills/s1/link.md", "why": "a symbolic link: never copied"}],
            "steps": [{"name": n, "rule": r, "files": len(refs) if n == "repo" else counts.get(n, 0), "done": False, "at": None} for n, r in LS_STEPS]}


def ls_rules(doc):
    return {f.rule for f in J.validate(LS_FILE, json.dumps(doc))}


class LeadStateRegistry(unittest.TestCase):
    def test_the_file_is_a_draft_printed_by_export_and_import_with_its_writes(self):
        r = ls_registry()
        self.assertEqual((r["registry"], r["kind"], r["schema"], r["status"], r["stream"]), (2, LS_KIND, 1, "draft", "stdout"))
        self.assertEqual(r["verbs"], ["lead state export --out DIR --json", "lead state import DIR --json"])
        self.assertEqual({k: [w["target"] for w in v] for k, v in r["writes"].items()},
                         {"lead state export --out DIR --json": ["qargi-setup", "lead-state-bundle"],
                          "lead state import DIR --json": ["audit-log", "qargi-setup", "lead-state-import"]})
        self.assertEqual(r["forms"], {"ignore": ["--project", "--repo"], "precedence": ["--out"]})
        loaded, fs = J.load_registry(LS_FILE)
        self.assertEqual((fs, loaded is None), ([], False))

    def test_the_manifest_lists_the_kind_with_the_digest_of_its_file(self):
        with open(os.path.join(KINDS, "MANIFEST.json")) as f:
            rows = [k for k in json.load(f)["kinds"] if k["kind"] == LS_KIND]
        self.assertEqual(len(rows), 1)
        with open(LS_FILE, "rb") as f:
            self.assertEqual((rows[0]["status"], rows[0]["schema"], rows[0]["sha256"]), ("draft", 1, hashlib.sha256(f.read()).hexdigest()))

    def test_the_vocabularies_are_the_steps_and_roots_of_the_design(self):
        d = ls_registry()["document"]
        self.assertEqual(d["properties"]["format"]["const"], "qargi.lead-state/1")
        self.assertEqual(d["properties"]["roots"]["items"]["enum"], ["QARGI_HOME", "REPO", "WORK"])
        self.assertEqual(d["$defs"]["step"]["properties"]["name"]["enum"], [n for n, _ in LS_STEPS])
        self.assertEqual(d["$defs"]["file"]["properties"]["class"]["enum"], [n for n, _ in LS_STEPS])
        self.assertEqual(d["$defs"]["step"]["properties"]["rule"]["enum"], ["fast-forward", "merge", "withhold", "create", "archive", "extend", "report"])
        sys.path.insert(0, LIB)
        import lead_state as LS
        self.assertEqual(list(LS.STEPS), LS_STEPS, "the module runs the steps the kind names, in that order")

    def test_no_field_or_class_names_a_credential(self):
        """A managed lead holds no push key or hosting token (lead-seat R101): the bundle has no class for one."""
        d = ls_registry()["document"]
        words = json.dumps(d["$defs"]["file"]["properties"]["class"]["enum"]) + json.dumps(list(d["properties"]))
        for word in ("credential", "token", "key", "grant", "plan"):
            self.assertNotIn(word, words)


class LeadStateExample(unittest.TestCase):
    def test_the_example_is_valid_and_so_is_the_record_of_an_import(self):
        self.assertEqual(ls_rules(ls_example()), set())
        rec = ls_example()
        for s in rec["steps"]:
            s.update(done=True, at="2026-01-02T03:05:00Z")
        rec["import"] = {"bundle": "c" * 64, "started": "2026-01-02T03:04:59Z", "finished": "2026-01-02T03:05:00Z",
                         "plans": [{"token": "0" * 12, "at": "2026-01-02T03:04:59Z"}], "kept": ["/seat/conf/packs/skills/s1/SKILL.md"],
                         "withheld": [{"what": "state/marshal/demo.signers", "why": "the trusted signers are the owner's"}]}
        self.assertEqual(ls_rules(rec), set())
        rec["import"]["finished"] = None
        self.assertEqual(ls_rules(rec), set())

    def test_a_bundle_with_no_ref_no_audit_log_and_nothing_left_out_is_valid(self):
        d = ls_example()
        d.update(refs=[], audit=None, left_out=[])
        d["files"] = [f for f in d["files"] if f["class"] != "repo"]
        self.assertEqual(ls_rules(d), set())

    def test_the_example_has_no_absolute_path(self):
        for f in ls_example()["files"]:
            self.assertFalse(f["path"].startswith("/") or (f["rel"] or "").startswith("/"), f)


class LeadStateBroken(unittest.TestCase):
    def broken(self, change):
        d = ls_example()
        change(d)
        return ls_rules(d)

    def test_the_markers_and_the_format(self):
        self.assertEqual(self.broken(lambda d: d.update(kind="qargi-paths")), {"kind-wrong"})
        self.assertEqual(self.broken(lambda d: d.update(schema=2)), {"schema-unknown"})
        self.assertEqual(self.broken(lambda d: d.update(format="qargi.lead-state/2")), {"const-wrong"})

    def test_a_required_field_that_is_missing(self):
        for key in ("format", "project", "root_commit", "source", "files", "refs", "audit", "not_copied", "left_out", "steps"):
            self.assertEqual(self.broken(lambda d: d.pop(key)), {"required-missing"}, key)
        self.assertEqual(self.broken(lambda d: d["files"][0].pop("sha256")), {"required-missing"})
        self.assertEqual(self.broken(lambda d: d["steps"][0].pop("done")), {"required-missing"})

    def test_a_path_that_leaves_the_bundle_or_its_root(self):
        for bad in ("/etc/passwd", "../x", "a/../b", "a//b", "./a", "a/", ""):
            self.assertEqual(self.broken(lambda d: d["files"][0].update(path=bad)), {"pattern-mismatch"}, bad)
            if bad:
                self.assertEqual(self.broken(lambda d: d["files"][0].update(rel=bad)), {"pattern-mismatch"}, bad)

    def test_a_word_outside_a_closed_enum(self):
        self.assertEqual(self.broken(lambda d: d["files"][0].update({"class": "credentials"})), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["files"][0].update(root="SYSTEM")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["steps"][0].update(rule="overwrite")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["steps"][0].update(name="credentials")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d.update(roots=["QARGI_HOME", "SYSTEM"])), {"enum-unknown"})

    def test_digests_shas_and_refs(self):
        self.assertEqual(self.broken(lambda d: d["files"][0].update(sha256="A" * 64)), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d.update(root_commit="abc")), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["refs"][0].update(ref="refs/tags/v1")), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["refs"][0].update(ref="refs/heads/a b")), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["refs"][0].update(bundled="yes")), {"type-wrong"})

    def test_a_value_of_the_wrong_type_or_a_null_that_is_not_allowed(self):
        self.assertEqual(self.broken(lambda d: d["files"][0].update(bytes="10")), {"integer-string"})
        self.assertEqual(self.broken(lambda d: d.update(project=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["files"][0].update(mode="0755")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["placeholders"][0].update(pointer="repo/path")), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["steps"][0].update(at="yesterday")), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["source"].update(lead="a lead")), {"pattern-mismatch"})

    def test_a_pattern_is_anchored_at_the_end_of_the_value(self):
        """A pattern's $ is the end of the value (ECMA-262), not the place before a final newline (Python's re): a trailing newline breaks it."""
        self.assertEqual(self.broken(lambda d: d.update(project="demo\n")), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d.update(root_commit="3" * 40 + "\n")), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["files"][0].update(sha256="a" * 64 + "\n")), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["refs"][0].update(ref="refs/heads/agent/a1\n")), {"pattern-mismatch"})


if __name__ == "__main__":
    unittest.main()

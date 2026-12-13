#!/usr/bin/env python3
"""The draft kind `qargi-paths` (lib/kinds/qargi-paths.json): the document of `qargi paths --json [--project P]`, which says what qargi reads, writes
and executes for one project and which network destinations it contacts, so that a sandbox profile is built from data. The verb is not built yet
(managed lead, task M1a); this file holds the full example document of the kind and checks

  1. the registry file is well formed, registered in lib/kinds/MANIFEST.json with its own digest, and a draft of the verb `paths --json` that writes nothing;
  2. the example (a whole document for a project with every role, both network entries and every forbidden id) validates against the registry file;
  3. the example keeps the rules a validator cannot say (path = root path + rel, every entry stated against a root that has a path, `within` names a
     role that grants at least the access, writers only on a path a gated verb writes, one host-api entry for one remote, the ids of `forbidden` in
     the vocabulary's order), and uses every word of the `role` vocabulary, so the list and the example cannot drift apart;
  4. each field's rule breaks on its own: a document with a rule broken once is refused by the rule that says so.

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

# The roots of the example. Every path below is invented: a lead called `lead`, its qargi home, a tool installed under /opt, a repository `demo`.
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

# The verbs of the owner's class, the way the design of the seat lists them (writes below the configuration, the clone's runtime files, its exclude file).
LINKERS = ["agent add", "agent refresh", "agent remove", "agent rename", "packs link", "packs unlink", "project link", "project unlink", "skill link", "skill unlink", "tool link", "tool unlink"]
LIBRARY = ["discover install", "packs member-skills", "packs seed", "skill accept", "skill disable", "skill enable", "skill import", "skill new", "skill remove", "skill seal",
           "skill unaccept", "skill update", "tool disable", "tool enable", "tool import", "tool new", "tool remove", "tool seal", "tool update"]
ANSWERS = ["cloud set", "cloud unset", "import", "project adopt", "project attach", "project init", "project new", "project remove", "project set", "project unset", "provision apply"]
PROVIDERS = ["provider accept", "provider disable", "provider enable", "provider import", "provider new", "provider remove", "provider seal"]

#      role, path, root, rel, type, access, must_exist, source, within, writers, note
PATHS = [
    ("qargi-home", H, "QARGI_HOME", "", "dir", "read", True, "environment", None, [], "the owner signers file's fallback and the memory tiers are below it"),
    ("config", H + "/config", "QARGI_HOME", "config", "dir", "read", True, "default", "qargi-home", [], "qargi's setup makes it, and the files below that it needs, when they are missing: provide them"),
    ("install-record", H + "/config/install.json", "QARGI_HOME", "config/install.json", "file", "read", False, "default", "config", ["upgrade"], None),
    ("install-manifests", H + "/config/install.d", "QARGI_HOME", "config/install.d", "dir", "read", False, "default", "config", ["upgrade"], None),
    ("install-manifests", H + "/config/install.lock", "QARGI_HOME", "config/install.lock", "file", "read", False, "default", "config", ["upgrade"], None),
    ("instances", H + "/config/instances.json", "QARGI_HOME", "config/instances.json", "file", "read", True, "default", "config",
     ["instances budget", "instances init", "instances normalize", "instances refresh-prompt", "instances remove", "provision apply"], None),
    ("members", H + "/config/agents.json", "QARGI_HOME", "config/agents.json", "file", "read", True, "default", "config", ["agent add", "agent refresh", "agent remove", "agent rename"], None),
    ("member-copies", H + "/config/agents", "QARGI_HOME", "config/agents", "dir", "read", False, "default", "config", ["agent add", "agent refresh", "agent remove", "agent rename"], None),
    ("projects", H + "/config/projects", "QARGI_HOME", "config/projects", "dir", "read", True, "default", "config", ANSWERS, None),
    ("project-answers", H + "/config/projects/demo.json", "QARGI_HOME", "config/projects/demo.json", "file", "read", True, "default", "config", ANSWERS, None),
    ("profiles", H + "/config/profiles", "QARGI_HOME", "config/profiles", "dir", "read", False, "default", "config", ["project profile"], None),
    ("packs", H + "/config/packs", "QARGI_HOME", "config/packs", "dir", "read", False, "default", "config", sorted(LIBRARY + PROVIDERS + ["packs apply"]), "the pack library: skills, tools, links and the provider library"),
    ("provider-library", H + "/config/packs/providers", "QARGI_HOME", "config/packs/providers", "dir", "read", False, "default", "packs", PROVIDERS, None),
    ("roles", H + "/config/roles", "QARGI_HOME", "config/roles", "dir", "read", False, "default", "config", [], "the owner's own role definitions, made by hand"),
    ("methodologies", H + "/config/methodologies", "QARGI_HOME", "config/methodologies", "dir", "read", False, "default", "config", [], "the owner's own methodologies, made by hand"),
    ("secret-scan-allowlists", H + "/config/secret-scan", "QARGI_HOME", "config/secret-scan", "dir", "read", False, "default", "config", [], "edited by the owner by hand; no verb writes it"),
    ("check-record-profiles", H + "/config/check-record", "QARGI_HOME", "config/check-record", "dir", "read", False, "default", "config", [], "the sandbox profiles of qargi gate, edited by hand"),
    ("marshal-key", H + "/config/credentials/marshal_ed25519", "QARGI_HOME", "config/credentials/marshal_ed25519", "file", "read-0600", False, "default", None, ["marshal key init"],
     "the lead's own signing key; bound on its own, the credentials directory is never bound whole; without it marshal records stay unsigned"),
    ("marshal-key-public", H + "/config/credentials/marshal_ed25519.pub", "QARGI_HOME", "config/credentials/marshal_ed25519.pub", "file", "read", False, "default", None, ["marshal key init"], None),
    ("grantee-key", H + "/config/credentials/grantee_lead_ed25519", "QARGI_HOME", "config/credentials/grantee_lead_ed25519", "file", "read-0600", False, "default", None, ["grant key init"],
     "the key of a grant held by this lead, one entry for each file credentials/grantee_LABEL_ed25519"),
    ("push-credential", H + "/config/credentials/demo-push", "QARGI_HOME", "config/credentials/demo-push", "file", "read-0600", False, "answers", None, ["credential setup"],
     "the file of the answer repo.credential_file, the one token of an https remote; an ssh remote has none"),
    ("owner-signers", "/etc/qargi/owner_signers", "SYSTEM", "etc/qargi/owner_signers", "file", "read", True, "fixed", None, [],
     "the file of /etc/qargi when it exists, else owner_signers in the qargi home, which this user can rewrite and `doctor --managed` refuses"),
    ("state", H + "/state", "QARGI_HOME", "state", "dir", "write", True, "default", None, [], "everything below is written by the lead's own verbs; the entries below it say what is there"),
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
    ("sessions", H + "/state/sessions.json", "QARGI_HOME", "state/sessions.json", "file", "write", True, "default", "state", [], None),
    ("history", H + "/state/history", "QARGI_HOME", "state/history", "dir", "write", False, "default", "state", [], None),
    ("suite-logs", H + "/state/suite-logs", "QARGI_HOME", "state/suite-logs", "dir", "write", False, "default", "state", [], None),
    ("suite-queue", H + "/state/suite-queue", "QARGI_HOME", "state/suite-queue", "dir", "write", False, "default", "state", [], None),
    ("busy", H + "/state/busy", "QARGI_HOME", "state/busy", "dir", "write", False, "default", "state", [], None),
    ("apply", H + "/state/apply", "QARGI_HOME", "state/apply", "dir", "write", False, "default", "state", [], None),
    ("finish-intent", H + "/state/finish-intent", "QARGI_HOME", "state/finish-intent", "dir", "write", False, "default", "state", [], None),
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
    ("tool", "/opt/qargi", "TOOL", "", "dir", "execute", True, "fixed", None, [], "the real path of the running tool; in a dev run the checkout, and then QARGI_HOME is its .qargi"),
    ("repository", "/srv/lead/repos/demo", "REPO", "", "dir", "write", True, "answers", None, [], "the answer repo.path: the main checkout and its git directory"),
    ("repository-exclude", "/srv/lead/repos/demo/.git/info/exclude", "REPO", ".git/info/exclude", "file", "read", False, "default", None, LINKERS,
     "the one exclude file every worktree of the repository reads; held read-only inside the writable repository"),
    ("work-tree", "/srv/lead/work/demo", "WORK", "", "dir", "write", True, "default", None, [], "the top of the work tree the call runs in; the repository itself when none"),
    ("work-skills", "/srv/lead/work/demo/.claude/skills", "WORK", ".claude/skills", "dir", "read", False, "default", None, LINKERS,
     "the runtime's project skills directory (resources.skills.project_dir of its definition); held read-only inside the work tree"),
    ("work-agents", "/srv/lead/work/demo/.claude/agents", "WORK", ".claude/agents", "dir", "read", False, "default", None, LINKERS,
     "the runtime's project agents directory (resources.agents.project_dir of its definition); held read-only inside the work tree"),
    ("runtime-memory", "/srv/lead/home/.claude/projects/-srv-lead-work-demo/memory", "SYSTEM", "srv/lead/home/.claude/projects/-srv-lead-work-demo/memory", "dir", "write", False, "default", None,
     ["project link", "project unlink"], "the link target of the project's memory tier (resources.memory.user_dir of the runtime's definition)"),
    ("runs-scratch", "/srv/lead/runs", "SYSTEM", "srv/lead/runs", "dir", "write", False, "registry", None, [], "the directory the registered runs were prepared in (local prepare --scratch), else ~/.cache/qargi-runs"),
    ("tmpdir", "/srv/lead/tmp", "TMP", "", "dir", "write", True, "environment", None, [], "TMPDIR: the scratch files of qargi code are made below it and nowhere else"),
    ("proc", "/proc", "SYSTEM", "proc", "dir", "read", True, "fixed", None, [], "/proc/PID/stat says whether the runner of a run is alive"),
]


def a_path(row):
    keys = ("role", "path", "root", "rel", "type", "access", "must_exist", "source", "within", "writers", "note")
    d = dict(zip(keys, row))
    if d["note"] is None:
        del d["note"]
    return d


# role, resolution, candidates, path, required, condition, needed_for
PROGRAMS = [
    ("bash", "path-search", [], "/usr/bin/bash", True, None, "the shell of qargi's verbs"),
    ("bwrap", "path-search", [], "/usr/bin/bwrap", False, "qargi gate run under any sandbox profile but none", "the step sandbox of qargi gate"),
    ("flock", "path-search", [], "/usr/bin/flock", True, None, "the locks of the finishing verbs, the ref journal and the records"),
    ("gh", "path-search", [], "/usr/bin/gh", False, "release and feature finish read the pull request's checks of a project on a hosting service", "read-only calls of the hosting service's client (auth status, repo view, pr view, pr list, pr checks, release view, release list)"),
    ("git", "path-search", [], "/usr/bin/git", True, None, "every repository operation"),
    ("git", "fixed", ["/usr/bin/git", "/bin/git"], "/usr/bin/git", True, None, "reading the git objects an owner signature covers"),
    ("gitleaks", "path-search", [], "/usr/bin/gitleaks", True, None, "qargi secret-scan, which every finishing verb and the doctor need"),
    ("jq", "path-search", [], "/usr/bin/jq", True, None, "the JSON of the shell verbs"),
    ("python3", "path-search", [], "/usr/bin/python3", True, None, "the verbs written in Python (3.11 or newer, standard library only)"),
    ("shellcheck", "path-search", [], None, False, "development of qargi itself", "the lint gate of shell files"),
    ("ssh", "path-search", [], "/usr/bin/ssh", False, "the origin is an ssh address", "git's transport to an ssh remote"),
    ("ssh-keygen", "path-search", [], "/usr/bin/ssh-keygen", True, None, "the marshal's signatures and the check records"),
    ("ssh-keygen", "fixed", ["/usr/bin/ssh-keygen", "/bin/ssh-keygen"], "/usr/bin/ssh-keygen", True, None, "verifying the owner's signatures"),
    ("systemd-run", "path-search", [], None, False, "the project answer verify.environment has a cpu part", "the transient scope of a whole-suite run"),
    ("timeout", "path-search", [], "/usr/bin/timeout", True, None, "the bound on a question put to a remote"),
]


def a_program(row):
    name, res, cands, path, req, cond, why = row
    return {"name": name, "required": req, "condition": cond, "needed_for": why, "resolution": res, "candidates": cands, "path": path}


NETWORK = [
    {"purpose": "remote", "host": "github.com", "port": 22, "protocol": "ssh", "access": "read-write", "repository": "example/demo", "address": "git@github.com:example/demo.git",
     "origin": "origin-push-url", "credential": {"kind": "ssh-key", "path": None}},
    {"purpose": "host-api", "host": "api.github.com", "port": 443, "protocol": "https", "access": "read", "repository": "example/demo", "address": "https://api.github.com/repos/example/demo",
     "origin": "api-from-origin", "credential": {"kind": "hosting-login", "path": None}},
]

RULE = ("qargi contacts no destination of a managed lead but the entries of `network`: no package index, no cloud agent API, no model endpoint, no upstream remote and no research fetch; "
        "the runtime's own model endpoint is the runtime's entry, and the verbs that would contact another destination are not available in a managed lead")

FORBIDDEN = [
    {"id": "owner-keys", "class": "owner-key", "description": "no key of the owner, and no stub of a security key (the file that names a key on a device), is readable by the lead",
     "paths": ["/srv/lead/home/.ssh/*_sk", "/srv/lead/home/.ssh/id_*"], "env": [],
     "check": "no file of the lead's ssh directory is readable that holds a private key or a security-key stub, and the owner.principal key of the signers file has no private half here"},
    {"id": "security-key-device", "class": "device", "description": "no device node of a security key is reachable", "paths": ["/dev/hidraw*", "/dev/bus/usb"], "env": [],
     "check": "no hidraw device and no usb device tree can be opened for reading"},
    {"id": "agent-sockets", "class": "agent-socket", "description": "no ssh, gpg or keyring agent socket is reachable, and no variable names one",
     # hermetic: allow tmp (data of the example document: the places an agent socket lives; nothing is opened)
     "paths": ["/run/user/*/gnupg/S.gpg-agent*", "/run/user/*/keyring/ssh", "/run/user/*/ssh-agent.socket"], "env": ["GPG_AGENT_INFO", "SSH_AUTH_SOCK"],
     "check": "the variables are unset and none of the sockets accepts a connection"},
    {"id": "hosting-write-login", "class": "hosting-login", "description": "no login or token of the hosting service's client can write: only a token limited to the one repository with read permissions is allowed",
     "paths": ["/srv/lead/home/.config/gh/hosts.yml"], "env": ["GH_ENTERPRISE_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"],
     "check": "a token found is asked what it can do (its scopes and repositories) and fails the check when it can write or reaches more than the one repository"},
    {"id": "cloud-keys", "class": "cloud-key", "description": "no login or key of a cloud service qargi does not use in a managed lead is readable", "paths": ["/srv/lead/home/.config/anthropic"], "env": [],
     "check": "the directory of the cloud client's profiles and logins cannot be read; the runtime's own model credential is the runtime's entry and is not tested"},
    {"id": "foreign-credentials", "class": "credential", "description": "no credential file but the lead's own keys and the project's one push credential is readable",
     "paths": [H + "/config/credentials"], "env": [],
     "check": "the credentials directory itself cannot be listed, and the files that have an entry of role marshal-key, marshal-key-public, grantee-key and push-credential are the only ones readable"},
    {"id": "owner-signers-writable", "class": "signers-file", "description": "the owner signers file is readable and no one the lead can act as can rewrite it", "paths": ["/etc/qargi/owner_signers"], "env": [],
     "check": "the file and every directory above it are owned by root and not writable by group or others; the fallback file of the qargi home fails the check"},
]


def example():
    return {
        "schema": 1, "kind": KIND, "project": "demo", "tool_version": "0.3.24", "dev_run": False,
        "roots": [{"name": n, "path": p, "source": s} for n, p, s in ROOTS],
        "paths": [a_path(r) for r in sorted(PATHS, key=lambda r: (ORDER.index(r[2]), r[3]))],
        "programs": [a_program(r) for r in sorted(PROGRAMS, key=lambda r: (r[0], r[1]))],
        "network": copy.deepcopy(NETWORK),
        "network_rule": RULE,
        "forbidden": copy.deepcopy(FORBIDDEN),
    }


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

    def test_the_about_text_is_one_line_and_names_the_four_sections_and_the_rule(self):
        about = registry()["about"]
        self.assertNotIn("\n", about)
        for word in ("`paths`", "`programs`", "`network`", "`forbidden`", "network_rule", "qargi doctor --managed", "contacts nothing else"):
            self.assertIn(word, about)

    def test_the_vocabularies_are_the_ones_the_task_names(self):
        d = defs()
        self.assertEqual(d["path"]["properties"]["access"]["enum"], ["read", "write", "read-0600", "execute"])
        self.assertEqual(d["path"]["properties"]["root"]["enum"], ORDER)
        self.assertEqual(d["destination"]["properties"]["purpose"]["enum"], ["remote", "host-api"])
        self.assertEqual(d["destination"]["properties"]["protocol"]["enum"], ["ssh", "https"])
        self.assertEqual(d["destination"]["properties"]["access"]["enum"], ["read", "read-write"])
        self.assertEqual(d["destination"]["properties"]["origin"]["enum"], ["origin-push-url", "origin-fetch-url", "api-from-origin"])
        self.assertEqual(d["forbidden"]["properties"]["id"]["enum"], [f["id"] for f in FORBIDDEN])
        self.assertEqual(registry()["document"]["properties"]["network_rule"]["const"], RULE)


class Example(unittest.TestCase):
    def setUp(self):
        self.doc = example()

    def test_the_example_is_valid(self):
        self.assertEqual(J.validate(FILE, dump(self.doc)), [])

    def test_a_project_less_document_is_valid_too(self):
        d = self.doc
        d["project"] = None
        for r in d["roots"]:
            if r["name"] in ("REPO", "WORK"):
                r["path"] = None
        d["paths"] = [p for p in d["paths"] if p["root"] not in ("REPO", "WORK") and p["role"] not in ("project-answers", "push-credential", "runtime-memory")]
        d["network"] = []
        self.assertEqual(J.validate(FILE, dump(d)), [])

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
        for p in d["paths"]:
            if p["within"] is not None:
                if p["within"] not in by_role:
                    out.append("%s is within %s, which is no role of the document" % (p["role"], p["within"]))
                    continue
                if not any(p["path"] != c["path"] and (p["path"] + "/").startswith(c["path"].rstrip("/") + "/") and c["type"] == "dir" and grants[c["access"]] >= grants[p["access"]] for c in by_role[p["within"]]):
                    out.append("%s is within %s, which is not a directory above it that grants its access" % (p["role"], p["within"]))
            if p["access"] == "read-0600" and p["type"] != "file":
                out.append("%s: read-0600 is for a file" % p["role"])
            if p["writers"] != sorted(set(p["writers"])):
                out.append("%s: writers are sorted and distinct" % p["role"])
        for n in d["network"]:
            if n["purpose"] == "host-api" and (n["access"] != "read" or n["protocol"] != "https" or n["origin"] != "api-from-origin"):
                out.append("host-api is read-only over https and comes from the origin")
            if n["purpose"] == "remote" and n["origin"] == "api-from-origin":
                out.append("a remote does not come from the API host")
            if n["credential"]["kind"] == "token-file" and (n["protocol"] != "https" or n["credential"]["path"] is None):
                out.append("a token file is for an https destination and names its path")
            if n["credential"]["kind"] != "token-file" and n["credential"]["path"] is not None:
                out.append("only a token file has a path")
            if n["purpose"] == "remote" and n["origin"] == "origin-fetch-url" and n["access"] != "read":
                out.append("a fetch-only address is read")
        ids = [f["id"] for f in d["forbidden"]]
        if ids != defs()["forbidden"]["properties"]["id"]["enum"]:
            out.append("forbidden: one entry for each id, in the vocabulary's order")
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

    def test_the_example_has_the_programs_of_the_bootstrap_and_the_optional_ones(self):
        names = {p["name"] for p in self.doc["programs"]}
        self.assertTrue({"bash", "git", "jq", "python3", "ssh-keygen", "flock", "timeout"} <= names)
        self.assertTrue({"gitleaks", "systemd-run"} <= names)
        required = {p["name"] for p in self.doc["programs"] if p["required"]}
        self.assertTrue({"bash", "git", "jq", "python3", "ssh-keygen", "flock", "timeout", "gitleaks"} <= required)
        self.assertTrue({"systemd-run", "bwrap", "gh", "ssh", "shellcheck"}.isdisjoint(required))

    def test_the_example_has_one_remote_and_the_host_api_of_that_repository(self):
        n = self.doc["network"]
        self.assertEqual([x["purpose"] for x in n], ["remote", "host-api"])
        self.assertEqual({x["repository"] for x in n}, {"example/demo"})

    def test_the_example_has_no_name_of_a_real_host_user_or_home(self):
        text = json.dumps(self.doc)
        self.assertEqual(re.findall(r"/home/[a-z]+|/Users/", text), [])

    def test_the_rules_the_check_makes_do_find_what_they_name(self):
        def bad(change):
            d = example()
            change(d)
            return self.check_rules(d)
        self.assertTrue(bad(lambda d: d["paths"][0].update(path="/srv/elsewhere")))
        self.assertTrue(bad(lambda d: next(p for p in d["paths"] if p["role"] == "config").update(within="nowhere")))
        self.assertTrue(bad(lambda d: next(p for p in d["paths"] if p["role"] == "audit-log").update(within="tool")))
        self.assertTrue(bad(lambda d: d["network"][1].update(access="read-write")))
        self.assertTrue(bad(lambda d: d["network"][0]["credential"].update(kind="token-file")))
        self.assertTrue(bad(lambda d: d["forbidden"].reverse()))
        self.assertTrue(bad(lambda d: d["programs"][0].update(condition="x")))
        self.assertTrue(bad(lambda d: d["roots"].reverse()))


class Broken(unittest.TestCase):
    """Each rule of the registry file, broken once in a copy of the example: the validator names the rule."""

    def broken(self, change):
        d = example()
        change(d)
        return {r for r, _ in findings(d)}

    def test_a_required_field_that_is_missing(self):
        for key in ("project", "tool_version", "dev_run", "roots", "paths", "programs", "network", "network_rule", "forbidden"):
            self.assertEqual(self.broken(lambda d: d.pop(key)), {"required-missing"}, key)
        for key in ("role", "path", "root", "rel", "type", "access", "must_exist", "source", "within", "writers"):
            self.assertEqual(self.broken(lambda d: d["paths"][0].pop(key)), {"required-missing"}, key)
        for key in ("name", "required", "condition", "needed_for", "resolution", "candidates", "path"):
            self.assertEqual(self.broken(lambda d: d["programs"][0].pop(key)), {"required-missing"}, key)
        for key in ("purpose", "host", "port", "protocol", "access", "repository", "address", "origin", "credential"):
            self.assertEqual(self.broken(lambda d: d["network"][0].pop(key)), {"required-missing"}, key)
        for key in ("id", "class", "description", "paths", "env", "check"):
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
        self.assertEqual(self.broken(lambda d: d["network"][0].update(protocol="http")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["network"][0].update(protocol="git")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["network"][0].update(purpose="api")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["network"][0].update(access="write")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["network"][0].update(origin="origin-url")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["network"][0]["credential"].update(kind="password")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["programs"][0].update(resolution="PATH")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(id="everything")), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(**{"class": "other"})), {"enum-unknown"})
        self.assertEqual(self.broken(lambda d: d["roots"][0].update(name="ROOT")), {"enum-unknown"})

    def test_a_value_of_the_wrong_type_or_a_null_that_is_not_allowed(self):
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(must_exist="yes")), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(writers="project set")), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(writers=[3])), {"type-wrong"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(path=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(rel=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["paths"][0].update(root=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["network"][0].update(port="22")), {"integer-string"})
        self.assertEqual(self.broken(lambda d: d["network"][0].update(port=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["network"][0].update(host=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["network"][0].update(credential=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d["programs"][0].update(required=None)), {"null-not-allowed"})
        self.assertEqual(self.broken(lambda d: d.update(dev_run="no")), {"type-wrong"})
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
        for good in ("", "a", "a/b", ".claude/skills", "a/..b", "config/credentials/marshal_ed25519.pub"):
            self.assertEqual(self.broken(lambda d: d["paths"][0].update(rel=good)), set(), good)

    def test_a_host_and_a_repository_that_are_not_names(self):
        for bad in ("", "-host", "host name", "host/path", "host:22", "https://host"):
            self.assertEqual(self.broken(lambda d: d["network"][0].update(host=bad)), {"pattern-mismatch"}, bad)
        for good in ("github.com", "git.example.org", "10.0.0.7", "a"):
            self.assertEqual(self.broken(lambda d: d["network"][0].update(host=good)), set(), good)
        for bad in ("", "/example/demo", "example demo"):
            self.assertEqual(self.broken(lambda d: d["network"][0].update(repository=bad)), {"pattern-mismatch"}, bad)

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

    def test_a_writer_that_is_not_a_verb(self):
        for bad in ("Project set", "project  set", "project set --json", "", "project_set"):
            self.assertEqual(self.broken(lambda d: d["paths"][2].update(writers=[bad])), {"pattern-mismatch"}, bad)

    def test_the_forbidden_paths_may_hold_a_glob_but_no_dot_dot(self):
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(paths=["/a/*/b?"])), set())
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(paths=["/a/../b"])), {"pattern-mismatch"})
        self.assertEqual(self.broken(lambda d: d["forbidden"][0].update(paths=["a"])), {"pattern-mismatch"})


if __name__ == "__main__":
    unittest.main()

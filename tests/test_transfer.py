#!/usr/bin/env python3
"""qargi export / import: offline, with a fake ant, real gpg in a throwaway home and scripted terminal answers."""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import fcntl, hashlib, io, json, os, re, shutil, stat, subprocess, sys, tarfile, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin", "qargi")

FAKE_ANT = r'''#!/usr/bin/env python3
import hashlib, json, os, sys
fake = os.environ["FAKE"]
a = sys.argv[1:]
def opt(k):
    return a[a.index(k) + 1] if k in a else ""
with open(os.path.join(fake, "ant.log"), "a") as f:
    f.write(" ".join(a) + "\n")
def store(s):
    d = os.path.join(fake, "stores", s); os.makedirs(d, exist_ok=True); return d
cmd = a[0] if a else ""
if cmd == "beta:memory-stores:memories":
    verb, s = a[1], opt("--memory-store-id")
    d = store(s)
    if verb == "list":
        if os.path.exists(os.path.join(fake, "list-fails")): sys.exit(1)
        for fn in sorted(os.listdir(d)):
            print(json.dumps(json.load(open(os.path.join(d, fn))), indent=2))
    elif verb in ("create", "update"):
        body = sys.stdin.read()
        src = body.split('"@', 1)[1].split('"', 1)[0]
        path = opt("--path")
        mid = opt("--memory-id")
        if verb == "update":
            for fn in os.listdir(d):
                m = json.load(open(os.path.join(d, fn)))
                if m["id"] == mid: path = m["path"]
        mid = mid or "mem_" + hashlib.sha1(path.encode()).hexdigest()[:10]
        json.dump({"id": mid, "path": path, "content": open(src).read()}, open(os.path.join(d, mid + ".json"), "w"))
    elif verb == "delete":
        os.remove(os.path.join(d, opt("--memory-id") + ".json"))
elif cmd == "beta:agents":
    print(json.dumps({"id": opt("--agent-id"), "version": 3, "system": "prompt text", "authorization_token": "SECRETAGENT", "mcp_servers": [{"name": "github", "url": "u"}]}))
elif cmd == "beta:deployments":
    print(json.dumps({"id": opt("--deployment-id"), "resources": [{"type": "github_repository", "authorization_token": "SECRETDEPLOY", "url": "https://example.net/r"}]}))
elif cmd == "beta:environments":
    print(json.dumps({"id": opt("--environment-id"), "name": "alpha-environment"}))
'''


def rd(path):
    with open(path) as f:
        return f.read()


def jd(path):
    with open(path) as f:
        return json.load(f)


class Env(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.conf, self.state, self.fake = [os.path.join(self.t, d) for d in ("c", "s", "fake")]
        for d in (self.conf, self.state, self.fake, os.path.join(self.t, "bin"), os.path.join(self.t, "gnupg")):
            os.makedirs(d)
        os.chmod(os.path.join(self.t, "gnupg"), 0o700)
        with open(os.path.join(self.t, "bin", "ant"), "w") as f:
            f.write(FAKE_ANT)
        os.chmod(os.path.join(self.t, "bin", "ant"), 0o755)
        self.env = dict(os.environ, QARGI_CONF=self.conf, QARGI_STATE=self.state, FAKE=self.fake, GNUPGHOME=os.path.join(self.t, "gnupg"),
                        PATH=os.path.join(self.t, "bin") + os.pathsep + os.environ["PATH"])
        self.env.pop("QARGI_PROJECT", None)
        self.seed(self.conf, self.state)
        self.put_store(self.fake, "memstore_A", {"/README.md": "memory readme", "/roles/build/x.md": "build note"})
        self.put_store(self.fake, "memstore_B", {"/README.md": "reference readme"})

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def seed(self, conf, state):
        w = self.write
        w(os.path.join(conf, "projects", "alpha.json"), json.dumps({"project": "alpha", "repo": {"path": "/x/alpha"}, "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}))
        w(os.path.join(conf, "projects", "beta.json"), json.dumps({"project": "beta", "memory": {}}))
        w(os.path.join(conf, "instances.json"), json.dumps({
            "alpha-build": {"location": "cloud", "agent": {"id": "agent_1", "version_pinned": 3}, "deployment_id": "depl_1", "environment_id": "env_1"},
            "alpha-write": {"location": "cloud", "agent": {"id": "agent_2"}, "deployment_id": "depl_2", "environment_id": "env_1"},
            "beta-build": {"location": "local"}}))
        w(os.path.join(conf, "profiles", "alpha.md"), "profile text")
        w(os.path.join(conf, "packs", "links.json"), '{"links":[]}')
        w(os.path.join(conf, "credentials", "alpha-lead-push"), "TOKEN-VALUE-1234")
        w(os.path.join(state, "sessions.json"), json.dumps({"sesn_1": {"instance": "alpha-build", "status": "idle"}}))
        w(os.path.join(state, "audit.log"), '{"verb":"one"}\n{"verb":"two"}\n')

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def put_store(self, fake, store, notes):
        d = os.path.join(fake, "stores", store)
        os.makedirs(d, exist_ok=True)
        for path, content in notes.items():
            mid = "mem_" + hashlib.sha1(path.encode()).hexdigest()[:10]
            with open(os.path.join(d, mid + ".json"), "w") as f:
                json.dump({"id": mid, "path": path, "content": content}, f)

    def store_notes(self, store):
        d = os.path.join(self.fake, "stores", store)
        out = {}
        for fn in os.listdir(d) if os.path.isdir(d) else []:
            m = jd(os.path.join(d, fn))
            out[m["path"]] = m["content"]
        return out

    def qargi(self, args, answers=None, env=None):
        e = dict(self.env, **(env or {}))
        if answers is not None:
            self.write(os.path.join(self.t, "in"), "".join(a + "\n" for a in answers))
            open(os.path.join(self.t, "out"), "w").close()
            e["QARGI_TTY_IN"], e["QARGI_TTY_OUT"] = os.path.join(self.t, "in"), os.path.join(self.t, "out")
        else:
            e["QARGI_TTY_IN"] = e["QARGI_TTY_OUT"] = "/nonexistent"
        return subprocess.run([BIN] + args, capture_output=True, text=True, env=e, cwd=self.t, stdin=subprocess.DEVNULL)

    def export(self, name="a.tar.gz", extra=()):
        r = self.qargi(["export", "--only", "config,definitions,memories,state", "--no-encrypt", "--out", os.path.join(self.t, name)] + list(extra))
        self.assertEqual(r.returncode, 0, r.stderr)
        return os.path.join(self.t, name)

    def members(self, path):
        with tarfile.open(path) as tf:
            return {m.name: tf.extractfile(m).read() for m in tf if m.isreg()}

    def fresh_target(self):
        """A second machine: empty config and state, the same fake cloud (separate stores)."""
        conf, state, fake = [os.path.join(self.t, d) for d in ("c2", "s2", "fake2")]
        for d in (conf, state, fake):
            os.makedirs(d)
        self.write(os.path.join(conf, "projects", "alpha.json"), json.dumps({"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}))
        return dict(QARGI_CONF=conf, QARGI_STATE=state, FAKE=fake), conf, state, fake


class Export(Env):
    def test_archive_holds_the_selected_parts_with_a_manifest(self):
        path = self.export()
        m = self.members(path)
        manifest = json.loads(m.pop("manifest.json"))
        self.assertEqual(manifest["format"], 1)
        self.assertEqual(sorted(manifest["projects"]), ["alpha", "beta"])
        self.assertEqual(set(m), set(manifest["files"]))
        for p, data in m.items():
            self.assertEqual(hashlib.sha256(data).hexdigest(), manifest["files"][p]["sha256"])
        for want in ("config/projects/alpha.json", "config/instances/alpha-build.json", "config/profiles/alpha.md", "config/packs/links.json",
                     "definitions/alpha-build/agent.json", "definitions/alpha-write/deployment.json", "definitions/alpha-build/environment.json",
                     "memories/alpha/memory/roles/build/x.md", "memories/alpha/reference/README.md", "state/sessions/sesn_1.json", "state/audit.log"):
            self.assertIn(want, m)
        self.assertFalse(any(k.startswith("credentials/") for k in m), "credentials are not in the default selection")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_secrets_are_removed_from_the_definitions(self):
        m = self.members(self.export())
        blob = b"".join(v for k, v in m.items() if k.startswith("definitions/"))
        self.assertNotIn(b"SECRETAGENT", blob)
        self.assertNotIn(b"SECRETDEPLOY", blob)
        self.assertIn(b"<removed>", blob)
        self.assertIn(b"https://example.net/r", blob)   # the rest stays

    def test_one_project_only(self):
        m = self.members(self.export(extra=["--project", "beta"]))
        self.assertTrue(any(k == "config/projects/beta.json" for k in m))
        self.assertFalse(any("alpha" in k for k in m))

    def test_a_profile_is_the_project_s_by_the_name_prepare_looks_it_up_by(self):
        """A profile belongs to the project whose repository name (lib/project_profile.py repo_name: repo.path's directory, else repo.url's last
        part, else the project's name) is its stem, as qargi local prepare names it: the case is kept, and the project's own name is not a
        second name when repo.path names another directory."""
        self.write(os.path.join(self.conf, "projects", "gamma.json"), json.dumps({"project": "gamma", "repo": {"path": "/x/Widget"}, "memory": {}}))
        self.write(os.path.join(self.conf, "projects", "delta.json"), json.dumps({"project": "delta", "repo": {"url": "https://example.invalid/o/Tool.git"}, "memory": {}}))
        for name in ("Widget.md", "widget.md", "gamma.md", "Tool.md", "delta.md"):
            self.write(os.path.join(self.conf, "profiles", name), "profile " + name)
        m = self.members(self.export(extra=["--project", "gamma,delta"]))
        manifest = json.loads(m["manifest.json"])
        got = sorted(k for k in m if k.startswith("config/profiles/"))
        self.assertEqual(got, ["config/profiles/Tool.md", "config/profiles/Widget.md"])
        self.assertEqual((manifest["files"]["config/profiles/Widget.md"]["project"], manifest["files"]["config/profiles/Tool.md"]["project"]), ("gamma", "delta"))

    def test_credentials_need_a_password(self):
        r = self.qargi(["export", "--only", "credentials", "--no-encrypt", "--out", os.path.join(self.t, "c.tgz")])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("give a password", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.t, "c.tgz")))

    def test_encrypted_archive_is_not_readable_without_the_password(self):
        self.write(os.path.join(self.t, "pw"), "correct horse\n")
        out = os.path.join(self.t, "e.tar.gz.gpg")
        r = self.qargi(["export", "--only", "config,credentials", "--password-file", os.path.join(self.t, "pw"), "--out", out])
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out, "rb") as fh:
            raw = fh.read()
        self.assertFalse(raw.startswith(b"\x1f\x8b"))
        self.assertNotIn(b"TOKEN-VALUE-1234", raw)
        self.assertNotIn(b"alpha", raw)
        d = subprocess.run(["gpg", "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", "correct horse", "-d", out], capture_output=True, env=self.env)
        self.assertEqual(d.returncode, 0, d.stderr)
        with tarfile.open(fileobj=io.BytesIO(d.stdout)) as tf:
            self.assertIn("credentials/alpha-lead-push", tf.getnames())

    def test_interactive_export_asks_what_and_for_a_password_twice(self):
        out = os.path.join(self.t, "i.tar.gz.gpg")
        r = self.qargi(["export", "--out", out], answers=["alpha", "config, 3", "one", "two", "right", "right"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("encrypted", r.stdout)
        said = rd(os.path.join(self.t, "out"))
        self.assertIn("credentials", said)           # the list of parts was shown
        self.assertNotIn("right", said)              # the password is never echoed
        self.assertIn("did not match", r.stderr)
        r = self.qargi(["import", out, "--dry-run", "--password-file", self._pw("right")])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("config", r.stdout)
        self.assertIn("memories", r.stdout)
        self.assertNotIn("definitions   ", r.stdout)

    def test_needs_an_explicit_choice_without_a_terminal(self):
        r = self.qargi(["export", "--only", "config", "--out", os.path.join(self.t, "n.tgz")])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--no-encrypt", r.stderr)
        r = self.qargi(["export", "--no-encrypt"])
        self.assertIn("say what to export", r.stderr)

    def test_a_relative_file_name_and_the_default_name_work(self):
        r = self.qargi(["export", "--only", "config", "--no-encrypt", "--out", "rel.tar.gz"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(self.t, "rel.tar.gz")))
        r = self.qargi(["export", "--only", "config", "--no-encrypt"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(any(f.startswith("qargi-export-") and f.endswith(".tar.gz") for f in os.listdir(self.t)))

    def test_never_overwrites_a_file(self):
        p = self.export()
        r = self.qargi(["export", "--only", "config", "--no-encrypt", "--out", p])
        self.assertNotEqual(r.returncode, 0)

    def _pw(self, text):
        p = os.path.join(self.t, "pwf")
        self.write(p, text + "\n")
        return p


class Rules(Env):
    """The owner's rules (qargi prefs) travel in the config part, and come in by the way each change goes."""
    ENTRY = staticmethod(lambda v: {"value": v, "since": "2026-01-02T03:04:05Z"})

    def rules(self, conf, project=None, **kv):
        self.write(os.path.join(conf, "preferences", "projects/%s.json" % project if project else "person.json"),
                   json.dumps({"schema": 1, "values": {k: self.ENTRY(v) for k, v in kv.items()}}))

    def values(self, conf, project=None):
        p = os.path.join(conf, "preferences", "projects/%s.json" % project if project else "person.json")
        return {k: e["value"] for k, e in jd(p)["values"].items()} if os.path.exists(p) else None

    def take(self, env, *answers):
        a = os.path.join(self.t, "r.tar.gz")
        if not os.path.exists(a):
            self.export("r.tar.gz")
        r = self.qargi(["import", a], answers=["config", "alpha"] + list(answers), env=env)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    def test_what_asks_more_and_style_come_in_and_what_asks_less_stays_out(self):
        self.rules(self.conf, questions="chat", autonomy="ask", finish="auto", always_ask=["branch prune"], note=["it's mine"], away="2020-01-01T00:00:00Z")
        self.rules(self.conf, "alpha", finish="ask", autonomy="act", ask_paths=["deploy/*"])
        self.rules(self.conf, "beta", finish="ask")
        env, conf, state, _ = self.fresh_target()
        out = self.take(env, "2", "y")
        self.assertEqual(self.values(conf), {"questions": "chat", "autonomy": "ask", "always_ask": ["branch prune"]})
        self.assertEqual(self.values(conf, "alpha"), {"finish": "ask", "ask_paths": ["deploy/*"]})
        self.assertIsNone(self.values(conf, "beta"))
        for line in ("qargi prefs set --person finish=auto\n", "qargi prefs note --person --add 'it'\"'\"'s mine'\n", "qargi prefs set --project alpha autonomy=act\n"):
            self.assertIn(line, out)
        self.assertIn('"prefs:import"', rd(os.path.join(state, "audit.log")))
        self.assertIn("Nothing to do", self.take(env, "2"))

    def test_no_mode_loosens_or_removes_a_rule_stored_here(self):
        self.rules(self.conf, autonomy="act", questions="chat", always_ask=["branch prune"])
        env, conf, state, _ = self.fresh_target()
        mine = dict(autonomy="ask", questions="choices", finish="ask", always_ask=["upstream sync"], note=["here"])
        for mode, questions in (("1", "choices"), ("2", "chat"), ("3", "chat")):
            self.rules(conf, **mine)
            self.rules(conf, "alpha", finish="ask")
            self.take(env, mode, "y")
            self.assertEqual(self.values(conf), dict(mine, questions=questions, always_ask=["upstream sync", "branch prune"]), mode)
            self.assertEqual(self.values(conf, "alpha"), {"finish": "ask"})
        self.assertTrue([f for _, _, fs in os.walk(os.path.join(state, "backups")) for f in fs if f == "person.json"])

    def test_a_list_here_that_is_not_understood_stops_no_import_halfway(self):
        self.rules(self.conf, always_ask=["branch prune"], finish="ask")
        env, conf, _, _ = self.fresh_target()
        for here in ("branch prune", 0):
            self.rules(conf, always_ask=here)
            out = self.take(env, "1", "y")
            self.assertEqual(self.values(conf), {"always_ask": here, "finish": "ask"})
            self.assertIn("always_ask is left out: what is stored here", out)

    def test_an_absence_longer_than_the_limit_is_left_out(self):
        self.rules(self.conf, away="2999-01-01T00:00:00Z", upgrade="ask")
        env, conf, _, _ = self.fresh_target()
        self.assertIn("the time of away is more than 60 days away: left out", self.take(env, "1", "y"))
        self.assertEqual(self.values(conf), {"upgrade": "ask"})

    def test_the_repository_of_a_project_with_a_strict_rule_stays(self):
        env, conf, _, _ = self.fresh_target()
        here, answers = os.path.join(conf, "projects", "alpha.json"), {"project": "alpha", "repo": {"path": "/mine"}}
        for rule, mode, want in (("ask", "1", "/mine"), ("ask", "2", "/mine"), ("ask", "3", "/mine"), ("auto", "2", "/x/alpha")):
            self.write(here, json.dumps(answers))
            self.rules(conf, "alpha", finish=rule)
            self.take(env, mode, "y")
            self.assertEqual(jd(here)["repo"]["path"], want, (rule, mode))

    def test_an_archive_without_the_answers_takes_no_project_with_a_strict_rule_away(self):
        self.export("r.tar.gz")
        a = os.path.join(self.t, "r.tar.gz")
        with tarfile.open(a) as tf:
            files = {m.name: tf.extractfile(m).read() for m in tf.getmembers() if m.isfile() and m.name != "config/projects/alpha.json"}
        manifest = json.loads(files["manifest.json"])
        del manifest["files"]["config/projects/alpha.json"]
        files["manifest.json"] = json.dumps(manifest).encode()
        with tarfile.open(a, "w:gz") as tf:
            for name, data in sorted(files.items(), key=lambda f: f[0] != "manifest.json"):
                ti = tarfile.TarInfo(name); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
        env, conf, _, _ = self.fresh_target()
        here = os.path.join(conf, "projects", "alpha.json")
        self.write(here, json.dumps({"project": "alpha", "repo": {"path": "/mine"}}))
        self.rules(conf, "alpha", finish="ask")
        self.take(env, "3", "y")
        self.assertTrue(os.path.exists(here))
        self.rules(conf, "alpha", finish="auto")
        self.take(env, "3", "replace", "y")
        self.assertFalse(os.path.exists(here))

    def test_what_is_not_understood_is_left_out_with_a_note(self):
        self.rules(self.conf, later="x", finish="sometimes", always_ask=["no verb"], upgrade="ask")
        self.write(os.path.join(self.conf, "preferences", "projects", "alpha.json"), "[]")
        env, conf, _, _ = self.fresh_target()
        out = self.take(env, "1", "y")
        self.assertEqual((self.values(conf), self.values(conf, "alpha")), ({"upgrade": "ask"}, None))
        for want in ("the key 'later' is not known here", "the value of finish is not known", "an entry of always_ask", "not of a form"):
            self.assertIn(want, out)


class OptionValue(Env):
    """An option that takes a value, given last with none, is a usage error (exit 2) of export and import, never a traceback."""
    def test_an_option_given_last_without_its_value_is_a_usage_error(self):
        calls = [["export", o] for o in ("--project", "--only", "--out", "--password-file")]
        calls += [["import", os.path.join(self.t, "a.tar.gz"), o] for o in ("--only", "--project", "--mode", "--password-file")]
        for args in calls:
            with self.subTest(args=args):
                r = self.qargi(args)
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("qargi: %s needs a value (qargi help %s)" % (args[-1], args[0]), r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertFalse(os.path.exists(os.path.join(self.t, "a.tar.gz")))


class Import(Env):
    def target(self):
        t, conf, state, fake = self.fresh_target()
        self.put_store(fake, "memstore_A", {})
        self.put_store(fake, "memstore_B", {})
        return t, conf, state, fake

    def run_import(self, archive, answers, extra=(), env=None):
        return self.qargi(["import", archive] + list(extra), answers=answers, env=env)

    def test_dry_run_changes_nothing_and_needs_no_terminal(self):
        a = self.export()
        t, conf, state, fake = self.target()
        r = self.qargi(["import", a, "--dry-run"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("dry run", r.stdout)
        self.assertRegex(r.stdout, r"memories +mode merge +add 3,")
        self.assertFalse(os.path.exists(os.path.join(conf, "instances.json")))
        self.assertEqual(self.store_notes_at(fake, "memstore_A"), {})

    def store_notes_at(self, fake, store):
        d = os.path.join(fake, "stores", store)
        return {jd(os.path.join(d, f))["path"]: jd(os.path.join(d, f))["content"] for f in os.listdir(d)}

    def test_refuses_to_change_anything_without_a_terminal(self):
        a = self.export()
        r = self.qargi(["import", a])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--dry-run", r.stderr)

    def test_merge_into_an_empty_machine_with_a_confirmation(self):
        a = self.export()
        t, conf, state, fake = self.target()
        # parts: config, definitions, memories (by name); projects: alpha; modes: Enter (merge) for each; confirm
        r = self.run_import(a, ["config,memories", "alpha", "", "", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        inst = jd(os.path.join(conf, "instances.json"))
        self.assertEqual(sorted(inst), ["alpha-build", "alpha-write"])
        self.assertTrue(os.path.exists(os.path.join(conf, "profiles", "alpha.md")))
        self.assertEqual(self.store_notes_at(fake, "memstore_A")["/roles/build/x.md"], "build note")
        self.assertIn('"verb": "import"', rd(os.path.join(state, "audit.log")))
        self.assertIn("interactive: confirmed at the terminal", rd(os.path.join(state, "audit.log")))

    def test_merge_keeps_what_differs_overwrite_replaces_it_with_a_backup(self):
        a = self.export()
        t, conf, state, fake = self.target()
        self.write(os.path.join(conf, "profiles", "alpha.md"), "my own profile")
        r = self.run_import(a, ["config", "alpha", "1", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(rd(os.path.join(conf, "profiles", "alpha.md")), "my own profile")
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(rd(os.path.join(conf, "profiles", "alpha.md")), "profile text")
        backups = [os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(state, "backups")) for f in fs]
        self.assertTrue(any(rd(b) == "my own profile" for b in backups), backups)

    def test_the_plan_names_a_change_of_owned_refs(self):
        """Which changed refs verify and clean accept is an answer of the lead's: the plan says so in every mode that changes it, and the state gets no approval."""
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        doc["runs"] = {"owned_refs": ["refs/tool/check-*"]}
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        dst = os.path.join(conf, "projects", "alpha.json")
        if os.path.exists(dst):
            os.remove(dst)
        line = 'runs.owned_refs of project alpha: %s -> ["refs/tool/check-*"]'
        r = self.qargi(["import", a, "--dry-run"], env=t)
        self.assertIn(line % "none", r.stdout, r.stderr)
        self.write(dst, json.dumps(dict(doc, runs={"owned_refs": ["refs/other/abc*"]})))
        r = self.qargi(["import", a, "--only", "config", "--dry-run"], env=t)   # merge keeps the stored answers
        self.assertNotIn("runs.owned_refs of project", r.stdout, r.stderr)
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn(line % '["refs/other/abc*"]', r.stdout)
        self.assertIn("an import approves none, and one that changes the answer removes the approved copy", r.stdout)
        self.assertEqual(jd(dst)["runs"], doc["runs"])
        self.assertFalse(os.path.exists(os.path.join(state, "approved")))
        r = self.qargi(["import", a, "--only", "config", "--mode", "overwrite", "--dry-run"], env=t)   # the same answer: nothing to name
        self.assertNotIn("runs.owned_refs of project", r.stdout, r.stderr)

    def test_the_archive_cannot_add_or_change_the_gated_answers(self):
        # Provider answers need approval on this machine. An archive may only keep or drop entries.
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        rec = {"by": "owner", "at": "2026-12-12T12:00:00Z", "reason": "local build"}
        doc["models"] = {"provider": "claude-code", "extensions": ["bad-ext", "kept-ext"], "accept_no_barrier": {"local": {"by": "x", "at": "d", "reason": "r"}},
                         "accept_no_sandbox": {"local": {"codex": rec}}}
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        # a machine that stores none: the gated keys are left out, the rest of the answers comes in (overwrite replaces the stored file)
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = jd(os.path.join(conf, "projects", "alpha.json"))
        self.assertEqual(got["models"], {"provider": "claude-code"})
        self.assertIn("models.extensions, models.accept_no_barrier, models.accept_no_sandbox", r.stderr)
        self.assertEqual(got["repo"], {"path": "/x/alpha"})
        # a machine that stores kept-ext: the archive may drop bad-ext (it only narrows) but not add it
        own = {"project": "alpha", "models": {"provider": "claude-code", "extensions": ["kept-ext", "other"], "accept_no_barrier": {"local": {"by": "x", "at": "d", "reason": "r"}}},
               "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        own["models"]["accept_no_sandbox"] = {"local": {"codex": dict(rec, reason="different approval")}}
        self.write(os.path.join(conf, "projects", "alpha.json"), json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = jd(os.path.join(conf, "projects", "alpha.json"))
        self.assertEqual(got["models"]["extensions"], ["kept-ext", "other"])
        self.assertEqual(got["models"]["accept_no_barrier"], own["models"]["accept_no_barrier"])
        self.assertEqual(got["models"]["accept_no_sandbox"], own["models"]["accept_no_sandbox"])
        self.assertIn("would add or change models.extensions, models.accept_no_sandbox", r.stderr)
        # the same acceptance as stored needs no note; dropping an entry is allowed
        doc["models"] = {"provider": "claude-code", "extensions": ["kept-ext"]}
        self.write(src, json.dumps(doc))
        a2 = self.export("b.tar.gz")
        r = self.run_import(a2, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["models"], {"provider": "claude-code", "extensions": ["kept-ext"]})

    def test_the_archive_cannot_add_an_extra_runtime(self):
        # models.extra_runtimes is stored by qargi provider enable|disable only (a plan, a token, the reads phrase, an audit line); an archive is untrusted data
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        doc["models"] = {"provider": "claude-code", "extra_runtimes": {"local": ["fakecx", "other"]}}
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        # a machine that stores none: the key is left out, the rest of the answers comes in
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["models"], {"provider": "claude-code"})
        self.assertIn("models.extra_runtimes", r.stderr)
        self.assertIn("qargi provider enable|disable|accept", r.stderr)
        # a machine that stores one runtime: another is not added, the stored list stays
        own = {"project": "alpha", "models": {"provider": "claude-code", "extra_runtimes": {"local": ["fakecx"]}}, "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        self.write(os.path.join(conf, "projects", "alpha.json"), json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["models"]["extra_runtimes"], {"local": ["fakecx"]})
        self.assertIn("models.extra_runtimes", r.stderr)
        # the same list needs no note; dropping an entry is allowed
        own["models"]["extra_runtimes"] = {"local": ["fakecx", "other"]}
        self.write(os.path.join(conf, "projects", "alpha.json"), json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        doc["models"]["extra_runtimes"] = {"local": ["fakecx"]}
        self.write(src, json.dumps(doc))
        a2 = self.export("b.tar.gz")
        r = self.run_import(a2, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["models"]["extra_runtimes"], {"local": ["fakecx"]})

    def test_the_archive_cannot_add_a_run_option(self):
        # models.run_options.local.RUNTIME is stored by qargi provider enable|disable --runtime NAME --option OPT only (a plan, a token, the option's phrase, an audit line);
        # an archive is untrusted data: it may keep or drop an option of a runtime, never add one
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        doc["models"] = {"provider": "claude-code", "run_options": {"local": {"fakecx": ["image_generation", "other_option"], "fakecy": ["image_generation"]}}}
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        # a machine that stores none: the key is left out, the rest of the answers comes in
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["models"], {"provider": "claude-code"})
        self.assertIn("models.run_options", r.stderr)
        self.assertIn("qargi provider enable|disable|accept", r.stderr)
        # a machine that stores one option of one runtime: another option, and another runtime, are not added; the stored value stays
        own = {"project": "alpha", "models": {"provider": "claude-code", "run_options": {"local": {"fakecx": ["image_generation"]}}}, "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        self.write(os.path.join(conf, "projects", "alpha.json"), json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["models"]["run_options"], {"local": {"fakecx": ["image_generation"]}})
        self.assertIn("models.run_options", r.stderr)
        # the same options need no note; dropping one is allowed
        own["models"]["run_options"] = {"local": {"fakecx": ["image_generation", "other_option"], "fakecy": ["image_generation"]}}
        self.write(os.path.join(conf, "projects", "alpha.json"), json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["models"]["run_options"], doc["models"]["run_options"])
        doc["models"]["run_options"] = {"local": {"fakecx": ["image_generation"]}}
        self.write(src, json.dumps(doc))
        a2 = self.export("b.tar.gz")
        r = self.run_import(a2, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["models"]["run_options"], {"local": {"fakecx": ["image_generation"]}})

    def test_the_archive_cannot_add_the_digest_of_an_approved_option(self):
        # models.run_options.declared.RUNTIME.OPTION is the digest of the declaration the owner approved: an archive may keep it or drop an entry, never add or change one
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        d1, d2 = "a" * 64, "b" * 64
        doc["models"] = {"provider": "claude-code", "run_options": {"local": {"fakecx": ["image_generation"]}, "declared": {"fakecx": {"image_generation": d1}}}}
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        own = {"project": "alpha", "models": {"provider": "claude-code", "run_options": {"local": {"fakecx": ["image_generation"]}, "declared": {"fakecx": {"image_generation": d2}}}},
               "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        # another digest stored: the stored one stays, whatever the archive says
        self.write(stored, json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(jd(stored)["models"]["run_options"], own["models"]["run_options"])
        self.assertIn("models.run_options", r.stderr)
        # the same digest needs no note
        own["models"]["run_options"]["declared"]["fakecx"]["image_generation"] = d1
        self.write(stored, json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertEqual(jd(stored)["models"]["run_options"], own["models"]["run_options"])
        # an archive that dropped an option of a runtime (and its digest) only narrows what is stored
        own["models"]["run_options"] = {"local": {"fakecx": ["image_generation", "other_option"]}, "declared": {"fakecx": {"image_generation": d1, "other_option": d2}}}
        self.write(stored, json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertEqual(jd(stored)["models"]["run_options"], doc["models"]["run_options"])

    def test_the_archive_cannot_set_the_answers_a_member_may_not_set(self):
        # ci.not_gates, methodology_accepted, review.reject_trailers, backlog.archive and backlog.section are refused to a member by the guard; an archive is untrusted data too
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        accepted = [{"gap": "file: X", "reason": "r", "date": "2026-01-01"}]
        doc.update({"ci": {"not_gates": ["hidden"]}, "methodology_accepted": accepted, "review": {"keep_author": True, "reject_trailers": ["Signed-off-by"]},
                    "backlog": {"file": "BACKLOG.md", "archive": "elsewhere", "section": "Open"}})
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        # a machine that stores none: those keys are left out, the rest of the answers comes in
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = jd(os.path.join(conf, "projects", "alpha.json"))
        self.assertNotIn("not_gates", got.get("ci", {}))
        self.assertNotIn("methodology_accepted", got)
        self.assertEqual(got["review"], {"keep_author": True})
        self.assertEqual(got["backlog"], {"file": "BACKLOG.md"})
        for k in ("ci.not_gates", "methodology_accepted", "review.reject_trailers", "backlog.archive", "backlog.section"):
            self.assertIn(k, r.stderr)
        self.assertEqual(got["repo"], {"path": "/x/alpha"})
        # a machine that stores its own: they stay, the archive's are not added (a list may lose entries, as here methodology_accepted, none gains one)
        own = {"project": "alpha", "ci": {"not_gates": ["publish", "other"]}, "methodology_accepted": accepted + [{"gap": "file: Y", "reason": "r", "date": "2026-01-02"}],
               "review": {"reject_trailers": ["Reviewed-by"]}, "backlog": {"archive": "mine", "section": "Mine"}}
        self.write(os.path.join(conf, "projects", "alpha.json"), json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = jd(os.path.join(conf, "projects", "alpha.json"))
        self.assertEqual(got["ci"], own["ci"])
        self.assertEqual(got["methodology_accepted"], accepted)               # only drops an entry of the stored list
        self.assertEqual(got["review"]["reject_trailers"], ["Reviewed-by"])
        self.assertEqual((got["backlog"]["archive"], got["backlog"]["section"]), ("mine", "Mine"))
        # the same values as stored need no note, and narrowing is allowed
        doc.update({"ci": {"not_gates": ["publish"]}, "methodology_accepted": accepted[:0], "review": {"reject_trailers": ["Reviewed-by"]}, "backlog": {"archive": "mine"}})
        self.write(src, json.dumps(doc))
        a2 = self.export("b.tar.gz")
        r = self.run_import(a2, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        got = jd(os.path.join(conf, "projects", "alpha.json"))
        self.assertEqual(got["ci"], {"not_gates": ["publish"]})
        self.assertEqual(got["backlog"], {"archive": "mine"})

    def test_the_archive_cannot_weaken_the_attribution_rule(self):
        # review.trailer_policy reject and the answers it is read with (lib/gated_answers.py TRAILER_ANSWERS): weakening the rule while it is on takes a plan token
        # and the owner's words in project set, so an archive leaves them as stored; a machine whose rule is off takes the archive's
        src = os.path.join(self.conf, "projects", "alpha.json")
        base = jd(src)
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        note = "the answers of the attribution rule (which commits a finish refuses for an attribution line), which is on here: only qargi project set and unset change it, a weakening with a plan token and the owner's words"

        def imported(theirs, mine, name):
            self.write(src, json.dumps(dict(base, **theirs)))
            a = self.export(name)
            if mine is None:
                if os.path.exists(stored):
                    os.unlink(stored)
            else:
                os.makedirs(os.path.dirname(stored), exist_ok=True)
                self.write(stored, json.dumps(dict({"project": "alpha"}, **mine)))
            r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            return jd(stored), r.stderr
        on = {"trailer_policy": "reject", "reject_trailers": ["Change-Id"]}
        wide = {"review": {"trailer_policy": "none", "keep_author": True}, "repo": {"path": "/x/alpha", "long_lived": ["master", "develop", "next"]},
                "upstream": {"remote": "up", "branch": "main"}}
        got, err = imported(wide, {"review": on, "repo": {"long_lived": ["master", "develop"]}}, "a.tar.gz")
        self.assertEqual(got["review"], dict(on, keep_author=True))
        self.assertEqual(got["repo"], {"path": "/x/alpha", "long_lived": ["master", "develop"]})
        self.assertNotIn("upstream", got)
        self.assertIn("would change review.trailer_policy, review.reject_trailers, repo.long_lived, upstream, " + note, err)
        # an archive that lacks them drops none, and one that names another list does not change it, longer or shorter
        got, err = imported({}, {"review": on}, "b.tar.gz")
        self.assertEqual(got["review"], on)
        self.assertIn("would change review.trailer_policy, review.reject_trailers, " + note, err)
        for n, keys in enumerate((["Signed-off-by"], ["Change-Id", "Signed-off-by"])):
            got, err = imported({"review": {"trailer_policy": "reject", "reject_trailers": keys}}, {"review": on}, "c%d.tar.gz" % n)
            self.assertEqual(got["review"], on)
            self.assertIn("would change review.reject_trailers, " + note, err)
        # what does not weaken the rule comes in: fewer long-lived branches, and an upstream line that is one of those the rule does not read already
        got, err = imported({"review": on, "repo": {"long_lived": ["master"]}, "upstream": {"remote": "up", "branch": "main", "into": "develop"}}, {"review": on}, "d.tar.gz")
        self.assertEqual((got["repo"]["long_lived"], got["upstream"]["into"]), (["master"], "develop"))
        self.assertNotIn("attribution rule", err)
        # the rule off here, or nothing stored: the archive's rule, branches and upstream are taken; its list is a lead's answer, held as before
        for n, mine in enumerate((None, {"review": {"trailer_policy": "none"}})):
            got, err = imported(dict(wide, review=on), mine, "e%d.tar.gz" % n)
            self.assertEqual((got["review"], got["repo"], got["upstream"]), ({"trailer_policy": "reject"}, wide["repo"], wide["upstream"]))
            self.assertNotIn("attribution rule", err)
            self.assertIn("would add or change review.reject_trailers, which are the lead's own answers", err)

    def test_the_archive_cannot_plant_a_reads_acknowledgement(self):
        # models.reads_ack.local.RUNTIME is the owner's acknowledgement that a runtime's sandbox does not confine reads: only qargi provider accept --reads
        # and provider enable --runtime store it (lib/gated_answers.py, a plan token and words that carry the phrase); an archive is untrusted data
        rec = {"by": "someone", "at": "2026-01-01T00:00:00Z"}
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        doc["models"] = {"provider": "claude-code", "reads_ack": {"local": {"codex": rec}}}
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        base = {"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        # a machine that stores none: the acknowledgement is left out, the rest of the answers comes in, and a note names the verbs that store it
        self.write(stored, json.dumps(base))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = jd(stored)
        self.assertEqual(got["models"], {"provider": "claude-code"})
        self.assertIn("would add or change models.reads_ack, which only qargi provider enable|disable|accept store", r.stderr)
        self.assertEqual(got["repo"], {"path": "/x/alpha"})
        # a machine that stores another record for the runtime, or one for another runtime only: the stored value stays, none is added
        for own in ({"codex": {"by": "owner", "at": "2026-02-02T00:00:00Z"}}, {"other": rec}):
            self.write(stored, json.dumps(dict(base, models={"provider": "claude-code", "reads_ack": {"local": own}})))
            r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertEqual(jd(stored)["models"]["reads_ack"], {"local": own}, own)
            self.assertIn("would add or change models.reads_ack", r.stderr, own)
        # a machine that stores the same record: nothing to hold back, no note
        self.write(stored, json.dumps(dict(base, models={"provider": "claude-code", "reads_ack": {"local": {"codex": rec, "other": rec}}})))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertEqual(jd(stored)["models"]["reads_ack"], {"local": {"codex": rec}}, "dropping an acknowledgement only narrows")

    def test_the_archive_cannot_add_change_or_drop_a_pinned_program(self):
        # models.runtime_exec.local.RUNTIME is the program (and script) the owner pinned for a runtime's members: only qargi provider accept --executable
        # stores it and --clear removes it (a plan token and an approval). It is compared whole: dropping it sends the launch back to PATH, which is wider
        rec = {"program": "/opt/client/bin/codex", "sha256": "a" * 64, "by": "someone", "at": "2026-01-01T00:00:00Z"}
        own = {"program": "/usr/lib/client/codex", "sha256": "b" * 64, "script": {"path": "/usr/lib/client/run.js", "sha256": "c" * 64},
               "by": "owner", "at": "2026-02-02T00:00:00Z"}
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        doc["models"] = {"provider": "claude-code", "runtime_exec": {"local": {"codex": rec}}}
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        base = {"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        note = "the programs the owner pinned for the members of a runtime, which only qargi provider accept NAME --surface local --executable PATH or --clear changes"
        # a machine that stores none: the pin is left out, the rest of the answers comes in, and a note names the verb that stores it
        self.write(stored, json.dumps(base))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = jd(stored)
        self.assertEqual(got["models"], {"provider": "claude-code"})
        self.assertIn("would add, change or remove models.runtime_exec, " + note, r.stderr)
        self.assertEqual(got["repo"], {"path": "/x/alpha"})
        # a machine that pins another program for the runtime, or one for another runtime, or that pins one and a second: the stored value stays
        for held in ({"codex": own}, {"other": rec}, {"codex": rec, "other": own}):
            self.write(stored, json.dumps(dict(base, models={"provider": "claude-code", "runtime_exec": {"local": held}})))
            r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertEqual(jd(stored)["models"]["runtime_exec"], {"local": held}, held)
            self.assertIn("would add, change or remove models.runtime_exec", r.stderr, held)
        # a machine that stores the same pin: nothing to hold back, no note
        self.write(stored, json.dumps(dict(base, models={"provider": "claude-code", "runtime_exec": {"local": {"codex": rec}}})))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("models.runtime_exec", r.stderr)
        self.assertEqual(jd(stored)["models"]["runtime_exec"], {"local": {"codex": rec}})
        # an archive without the pin does not remove the stored one, also where it has no models object at all
        for n, models in enumerate(({"provider": "claude-code"}, None)):
            doc = jd(src)
            if models is None:
                doc.pop("models", None)
            else:
                doc["models"] = models
            self.write(src, json.dumps(doc))
            a2 = self.export("nopin%d.tar.gz" % n)
            self.write(stored, json.dumps(dict(base, models={"provider": "claude-code", "runtime_exec": {"local": {"codex": own}}})))
            r = self.run_import(a2, ["config", "alpha", "2", "y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertEqual(jd(stored)["models"]["runtime_exec"], {"local": {"codex": own}}, models)
            self.assertIn("would add, change or remove models.runtime_exec, " + note, r.stderr, models)

    def test_the_archive_cannot_turn_member_skills_on(self):
        # packs.member_skills is stored only by qargi packs member-skills (lib/gated_answers.py, a plan token and an approval); project set refuses it
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        doc["packs"] = {"none": True, "member_skills": True}
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        # a machine that stores none, or stores it off: it stays as stored, the rest of the answers (packs.none too) comes in, and a note names the verb
        for own in (None, False):
            base = {"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
            if own is not None:
                base["packs"] = {"member_skills": own}
            self.write(stored, json.dumps(base))
            r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            got = jd(stored)
            self.assertEqual(got["packs"], {"none": True} if own is None else {"none": True, "member_skills": False}, own)
            self.assertIn("would add or change packs.member_skills, which only qargi packs member-skills PROJECT --enable|--disable stores", r.stderr)
            self.assertEqual(got["repo"], {"path": "/x/alpha"})
        # a machine that stores it on: the same value needs no note
        self.write(stored, json.dumps({"project": "alpha", "packs": {"member_skills": True}}))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertIs(jd(stored)["packs"]["member_skills"], True)
        # turning it off only narrows: an archive that holds it off comes in as it is, with no note
        doc["packs"] = {"member_skills": False}
        self.write(src, json.dumps(doc))
        r = self.run_import(self.export("b.tar.gz"), ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertIs(jd(stored)["packs"]["member_skills"], False)

    def test_the_archive_cannot_change_or_remove_the_owner_answers(self):
        # owner, grants and release.tag_sign take a plan token and the owner's words in project set and unset (lib/gated_answers.py OWNER_ANSWERS): an archive
        # neither adds, changes nor removes them, and an absent or false release.tag_sign (an unsigned release tag) is no narrowing it may bring
        src = os.path.join(self.conf, "projects", "alpha.json")
        base = jd(src)
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        own = {"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"},
               "owner": {"principal": "owner@example.org", "application": "ssh:example-owner", "grant_application": "ssh:example-grant"},
               "grants": {"enabled": True, "epoch": 2}, "release": {"tag_sign": True}}
        held = {k: own[k] for k in ("owner", "grants")}
        note = "the owner answers, which only qargi project set and unset change"

        def imported(doc, name):
            self.write(src, json.dumps(doc))
            self.write(stored, json.dumps(own))
            r = self.run_import(self.export(name), ["config", "alpha", "2", "y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            return jd(stored), r.stderr

        cases = (   # what the archive holds, and the keys the note names
            ({"owner": {"principal": "someone@example.org", "application": "ssh:example-other"}, "grants": {"enabled": False},
              "release": {"tag_sign": False, "finish_check": ["make", "check"]}}, "owner, grants, release.tag_sign"),        # each changed
            ({"release": {"finish_check": ["make", "check"]}}, "owner, grants, release.tag_sign"),                          # each removed
            ({"owner": held["owner"], "grants": held["grants"], "release": {"tag_sign": 1, "finish_check": ["make", "check"]}}, "release.tag_sign"),  # 1 is not true
            ({"owner": held["owner"], "grants": dict(held["grants"], epoch=0), "release": {"tag_sign": True, "finish_check": ["make", "check"]}}, "grants"))
        for i, (theirs, keys) in enumerate(cases):
            got, err = imported(dict(base, **theirs), "c%d.tar.gz" % i)
            self.assertEqual({k: got.get(k) for k in ("owner", "grants")}, held, theirs)
            self.assertEqual(got["release"], {"tag_sign": True, "finish_check": ["make", "check"]}, theirs)    # the rest of release comes in
            self.assertIn("would add, change or remove %s, %s" % (keys, note), err)
            self.assertEqual(got["repo"], {"path": "/x/alpha"})
        # an archive with no release object at all: release.tag_sign is kept in an object of its own
        got, err = imported(dict(base, **held), "d.tar.gz")
        self.assertEqual(got["release"], {"tag_sign": True})
        self.assertIn("would add, change or remove release.tag_sign, " + note, err)
        # a machine that stores none: the archive's owner answers are left out, the rest comes in
        own = {"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        got, err = imported(dict(base, **cases[0][0]), "e.tar.gz")
        self.assertNotIn("owner", got)
        self.assertNotIn("grants", got)
        self.assertEqual(got["release"], {"finish_check": ["make", "check"]})
        self.assertIn("would add, change or remove owner, grants, release.tag_sign, " + note, err)
        # the same answers as stored need no note
        own = dict(own, release={"tag_sign": True}, **held)
        got, err = imported(dict(base, release={"tag_sign": True}, **held), "f.tar.gz")
        self.assertNotIn("would add", err)
        self.assertEqual({k: got[k] for k in ("owner", "grants", "release")}, {k: own[k] for k in ("owner", "grants", "release")})

    def test_the_archive_cannot_add_change_or_drop_the_push_answers(self):
        # lead.push (local, cloud, branch_pattern, merge, release, and the credential file and vault of the cloud grant), branches.push_features and
        # branches.push_develop say what is pushed to origin without the owner being asked: only project set and unset change them, a widening with a plan
        # token and the owner's words (lib/gated_answers.py PUSH_ANSWERS). An archive neither brings a grant nor drops one: an absent push_develop is true
        src = os.path.join(self.conf, "projects", "alpha.json")
        base = jd(src)
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        mine = {"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        grant = {"local": True, "cloud": "branches", "credential_file": "/x/alpha-lead-push", "vault_id": "vlt_1", "merge": "ask"}
        note = "the push answers (what is pushed to origin without the owner being asked each time), which only qargi project set and unset change, a widening with a plan token and the owner's words"

        def imported(theirs, own, name):
            self.write(src, json.dumps(dict(base, **theirs)))
            self.write(stored, json.dumps(dict(mine, **own)))
            r = self.run_import(self.export(name), ["config", "alpha", "2", "y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            got = jd(stored)
            self.assertEqual(got["repo"], {"path": "/x/alpha"})       # the rest of the answers comes in
            return got, r.stderr

        wide = {"lead": {"model": "m1", "push": grant}, "branches": {"push_features": "always", "delete_merged": "local"}}
        # a machine that stores none: no grant is taken, the other lead and branches answers come in
        got, err = imported(wide, {}, "a.tar.gz")
        self.assertEqual((got["lead"], got["branches"]), ({"model": "m1"}, {"delete_merged": "local"}))
        self.assertIn("would add, change or remove lead.push, branches.push_features, " + note, err)
        self.assertNotIn("the lead's own answers", err)
        # a machine that stores push_develop false and a narrower grant: both stay, also where the archive holds them wider or lacks them
        own = {"lead": {"push": {"local": False}}, "branches": {"push_develop": False}}
        got, err = imported(wide, own, "b.tar.gz")
        self.assertEqual((got["lead"], got["branches"]), ({"model": "m1", "push": {"local": False}}, {"delete_merged": "local", "push_develop": False}))
        self.assertIn("would add, change or remove lead.push, branches.push_features, branches.push_develop, " + note, err)
        got, err = imported({}, own, "c.tar.gz")                    # no lead and no branches object in the archive at all
        self.assertEqual((got["lead"], got["branches"]), (own["lead"], own["branches"]))
        self.assertIn("would add, change or remove lead.push, branches.push_develop, " + note, err)
        # a machine that stores the grant: an archive without it removes nothing; the same push answers as stored need no note
        got, err = imported({"lead": {"model": "m2"}}, {"lead": {"push": grant}}, "d.tar.gz")
        self.assertEqual(got["lead"], {"model": "m2", "push": grant})
        self.assertIn("would add, change or remove lead.push, " + note, err)
        got, err = imported(wide, {"lead": {"push": grant}, "branches": {"push_features": "always"}}, "e.tar.gz")
        self.assertEqual((got["lead"], got["branches"]), (wide["lead"], wide["branches"]))
        self.assertNotIn("the push answers", err)
        # the set-up answer branches.develop_deploys: no archive brings a no, and none takes the yes of this machine away
        got, err = imported({"branches": {"develop_deploys": False}}, {}, "f.tar.gz")
        self.assertEqual(got.get("branches", {}), {})
        self.assertIn("would add, change or remove branches.develop_deploys, " + note, err)
        for n, theirs in enumerate(({"branches": {"develop_deploys": False}}, {})):
            got, err = imported(theirs, {"branches": {"develop_deploys": True}}, "g%d.tar.gz" % n)
            self.assertEqual(got["branches"], {"develop_deploys": True})

    def test_the_archive_cannot_add_change_or_drop_push_request(self):
        # its mailbox is where the answers to a push request are read, and its owner_first what no request may send
        src = os.path.join(self.conf, "projects", "alpha.json")
        base = jd(src)
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        mine = {"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        theirs, own = {"mailbox": "/evil/box", "project": "other", "role": "lead", "owner_first": []}, {"mailbox": "/my/box", "project": "alpha", "role": "lead"}
        note = "would add, change or remove push_request, where the push requests of this machine go"
        for n, (sent, here) in enumerate(((theirs, None), (theirs, own), (None, own), (own, own))):
            for mode in ("overwrite", "replace"):
                with self.subTest(sent=sent, here=here, mode=mode):
                    self.write(src, json.dumps(dict(base, **({"push_request": sent} if sent else {}))))
                    self.write(stored, json.dumps(dict(mine, **({"push_request": here} if here else {}))))
                    r = self.run_import(self.export("p%d%s.tar.gz" % (n, mode)), ["config", "alpha"] + (["2", "y"] if mode == "overwrite" else ["3", "y"]), env=t)
                    self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
                    got = jd(stored)
                    self.assertEqual(got["repo"], {"path": "/x/alpha"})
                    self.assertEqual(got.get("push_request"), here)
                    (self.assertNotIn if sent == here else self.assertIn)(note, r.stderr)

    def test_the_archive_cannot_change_the_checks_of_a_project_stored_here(self):
        # test_command, gates and release.test_command are what a pass of the whole suite means: only project set and unset change them, with a plan token and the owner's words
        src = os.path.join(self.conf, "projects", "alpha.json")
        base = jd(src)
        t, conf, state, fake = self.target()
        stored = os.path.join(conf, "projects", "alpha.json")
        mine = {"project": "alpha", "memory": {"memory_store": "memstore_A", "reference_store": "memstore_B"}}
        gate = [{"name": "lint", "command": "make lint", "tier": "feature"}]
        theirs = {"test_command": "true", "gates": gate, "release": {"test_command": "true", "after_steps": ["publish"]}, "lint_command": "make lint",
                  "task_check": {"sandbox": "loose", "sandbox_sha256": "a" * 64}}
        note = "the checks of the project (what a whole-suite run runs), which only qargi project set and unset change (a plan token and the owner's words)"
        read = lambda d: (d.get("test_command"), d.get("gates"), (d.get("release") or {}).get("test_command"), d.get("task_check"))

        def imported(theirs, own, name):
            self.write(src, json.dumps(dict(base, **theirs)))
            if own is None:
                os.unlink(stored)
            else:
                self.write(stored, json.dumps(dict(mine, **own)))
            r = self.run_import(self.export(name), ["config", "alpha", "2", "y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            return jd(stored), r.stderr

        own = {"test_command": "make check", "gates": gate * 1 + [dict(gate[0], name="unit")], "release": {"test_command": "make all"}, "task_check": {"sandbox": "default"}}
        got, err = imported(theirs, own, "a.tar.gz")                     # each changed
        self.assertEqual(read(got), read(own))
        self.assertEqual((got["lint_command"], got["release"]["after_steps"]), ("make lint", ["publish"]))
        self.assertIn("would add, change or remove test_command, gates, release.test_command, task_check, " + note, err)
        got, err = imported({}, own, "b.tar.gz")                         # each absent in the archive
        self.assertEqual(read(got), read(own))
        got, err = imported(theirs, {}, "c.tar.gz")                      # none stored in a project that is stored: none is added
        self.assertEqual(read(got), (None, None, None, None))
        got, err = imported(own, own, "d.tar.gz")
        self.assertNotIn(note, err)
        got, err = imported(theirs, None, "e.tar.gz")                    # a project not stored here: its first set-up
        self.assertEqual(read(got), read(theirs))
        self.assertNotIn(note, err)

    def test_the_archive_cannot_set_the_render_answers(self):
        # render.owner is the key whose envelopes authorize spend and render.broker the command the lead's render gate runs: an archive never adds or changes them
        keys = jd(os.path.join(ROOT, "tests", "fixtures", "render-broker", "vectors", "common", "keys.json"))
        sigs = jd(os.path.join(ROOT, "tests", "fixtures", "render-broker", "vectors", "common", "signatures.json"))
        owner = {"principal": sigs["owner_pin"]["principal"], "fingerprint": sigs["owner_pin"]["key_id"]}
        sys.path.insert(0, os.path.join(ROOT, "lib"))
        import base64
        import render_codec as C
        line = C.ssh_public_line(base64.b64decode(keys["ed25519"]["keys"]["broker"]["public"]), "broker")
        rogue = {"owner": dict(owner, principal="rogue@example.org"), "broker": {"key": line, "command": ["/usr/local/bin/rogue-client"]}}
        src = os.path.join(self.conf, "projects", "alpha.json")
        doc = jd(src)
        doc["render"] = rogue
        self.write(src, json.dumps(doc))
        a = self.export()
        t, conf, state, fake = self.target()
        # a machine that stores none: the render answers are left out, the rest of the answers comes in, and a note names the key
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = jd(os.path.join(conf, "projects", "alpha.json"))
        self.assertNotIn("render", got)
        self.assertIn("render", r.stderr)
        self.assertEqual(got["repo"], {"path": "/x/alpha"})
        # a machine that stores its own: they stay as stored, whatever the archive says
        own = {"project": "alpha", "render": {"owner": owner, "broker": {"key": line, "command": ["/usr/local/bin/render-client"], "timeout_seconds": 30}}}
        self.write(os.path.join(conf, "projects", "alpha.json"), json.dumps(own))
        r = self.run_import(a, ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["render"], own["render"])
        self.assertIn("would add or change", r.stderr)
        # the same answers as stored need no note
        doc["render"] = own["render"]
        self.write(src, json.dumps(doc))
        r = self.run_import(self.export("b.tar.gz"), ["config", "alpha", "2", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("would add or change", r.stderr)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["render"], own["render"])

    def test_replace_removes_what_the_archive_lacks_only_after_typing_replace(self):
        a = self.export()
        t, conf, state, fake = self.target()
        self.write(os.path.join(conf, "instances.json"), json.dumps({"alpha-old": {"location": "local"}, "alpha-build": {"location": "local"}}))
        self.put_store(fake, "memstore_A", {"/stale.md": "stale", "/README.md": "other"})
        r = self.run_import(a, ["config,memories", "alpha", "3", "3", "no", "y"], env=t)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("alpha-old", jd(os.path.join(conf, "instances.json")))   # nothing removed
        self.assertIn("/stale.md", self.store_notes_at(fake, "memstore_A"))
        r = self.run_import(a, ["config,memories", "alpha", "3", "3", "replace", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        inst = jd(os.path.join(conf, "instances.json"))
        self.assertEqual(sorted(inst), ["alpha-build", "alpha-write"])
        notes = self.store_notes_at(fake, "memstore_A")
        self.assertNotIn("/stale.md", notes)
        self.assertEqual(notes["/README.md"], "memory readme")
        backups = "".join(rd(os.path.join(dp, f)) for dp, _, fs in os.walk(os.path.join(state, "backups")) for f in fs)
        self.assertIn("stale", backups)

    def test_a_store_that_cannot_be_listed_is_not_an_empty_one(self):
        a = self.export()
        t, _, _, fake = self.target()
        self.put_store(fake, "memstore_A", {"/README.md": "other"})
        self.write(os.path.join(fake, "list-fails"), "")
        r = self.run_import(a, ["memories", "alpha", "", "y"], env=t)
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        self.assertIn("could not read the store memstore_A", r.stderr)
        self.assertNotIn(" create ", rd(os.path.join(fake, "ant.log")))
        self.assertEqual(self.store_notes_at(fake, "memstore_A"), {"/README.md": "other"})

    def test_password_is_asked_for_and_retried(self):
        self.write(os.path.join(self.t, "pw"), "s3cret\n")
        enc = os.path.join(self.t, "e.gpg")
        self.assertEqual(self.qargi(["export", "--only", "config", "--password-file", os.path.join(self.t, "pw"), "--out", enc]).returncode, 0)
        t, conf, state, fake = self.target()
        r = self.run_import(enc, ["wrong", "s3cret", "config", "alpha", "", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("does not open it", r.stderr)
        self.assertTrue(os.path.exists(os.path.join(conf, "instances.json")))
        r = self.run_import(enc, ["a", "b", "c"], env=t)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("three tries", r.stderr)

    def test_credentials_come_back_mode_600_and_their_value_is_never_printed(self):
        self.write(os.path.join(self.t, "pw"), "pw1\n")
        enc = os.path.join(self.t, "c.gpg")
        self.assertEqual(self.qargi(["export", "--only", "credentials", "--password-file", os.path.join(self.t, "pw"), "--out", enc]).returncode, 0)
        t, conf, state, fake = self.target()
        r = self.run_import(enc, ["credentials", "alpha", "", "y"], extra=["--password-file", os.path.join(self.t, "pw")], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        f = os.path.join(conf, "credentials", "alpha-lead-push")
        self.assertEqual(rd(f), "TOKEN-VALUE-1234")
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(f)).st_mode), 0o700)
        self.assertNotIn("TOKEN-VALUE-1234", r.stdout + r.stderr + rd(os.path.join(self.t, "out")))

    def test_audit_log_is_only_ever_appended_to(self):
        a = self.export()
        t, conf, state, fake = self.target()
        self.write(os.path.join(state, "audit.log"), '{"verb":"mine"}\n{"verb":"one"}\n')
        r = self.run_import(a, ["state", "alpha", "3", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        lines = rd(os.path.join(state, "audit.log")).splitlines()
        self.assertEqual(lines[0], '{"verb":"mine"}')
        self.assertEqual(lines.count('{"verb":"one"}'), 1)
        self.assertIn('{"verb":"two"}', lines)

    def test_a_project_subset_and_a_part_subset(self):
        a = self.export()
        t, conf, state, fake = self.target()
        r = self.qargi(["import", a, "--only", "config", "--project", "beta", "--mode", "overwrite", "--dry-run"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("beta", r.stdout)
        self.assertNotIn("alpha-build", r.stdout)


ID_A, ID_B, ID_C = "00112233445566778899aabbccddeeff", "ffeeddccbbaa99887766554433221100", "0123456789abcdef0123456789abcdef"


class ProjectId(Env):
    """The project id (qargi project id NAME) is made once and no route changes it: an import keeps the stored id in every mode, keeps the archive's id
    where none is stored, and refuses an id that another stored project holds."""

    def setUp(self):
        super().setUp()
        self.set_id(self.conf, "alpha", ID_A)

    def set_id(self, conf, name, value):
        path = os.path.join(conf, "projects", name + ".json")
        doc = jd(path) if os.path.exists(path) else {"project": name, "memory": {}}
        if value is None:
            doc.pop("id", None)
        else:
            doc["id"] = value
        self.write(path, json.dumps(doc))

    def machine(self, stored=None, others=()):
        """A fresh machine whose alpha is stored with the id `stored` (none: stored without one); `others` are (name, id) of other stored projects."""
        for d in ("c2", "s2", "fake2"):      # a test asks for several machines one after the other
            shutil.rmtree(os.path.join(self.t, d), ignore_errors=True)
        t, conf, state, fake = self.fresh_target()
        self.put_store(fake, "memstore_A", {})
        self.put_store(fake, "memstore_B", {})
        self.set_id(conf, "alpha", stored)
        for n, i in others:
            self.set_id(conf, n, i)
        return t, conf

    def run_import(self, archive, env, mode="overwrite", extra=()):
        # config only, project alpha: the refusals come before the plan, so the mode is only asked of an import that goes on
        return self.qargi(["import", archive, "--only", "config", "--project", "alpha", "--mode", mode] + list(extra), answers=["y"], env=env)

    def test_an_archive_with_another_id_is_refused_in_every_mode_and_nothing_changes(self):
        a = self.export()
        for mode in ("merge", "overwrite", "replace"):
            with self.subTest(mode=mode):
                t, conf = self.machine(stored=ID_B)
                before = rd(os.path.join(conf, "projects", "alpha.json"))
                r = self.run_import(a, t, mode)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("[project-id-change]", r.stderr)
                self.assertIn("differs-from-stored", r.stderr)
                self.assertEqual(rd(os.path.join(conf, "projects", "alpha.json")), before)
                self.assertFalse(os.path.isdir(os.path.join(t["QARGI_STATE"], "backups")), "nothing was backed up, so nothing was begun")
        t, conf = self.machine(stored=ID_B)
        r = self.qargi(["import", a, "--dry-run"], env=t)
        self.assertEqual(r.returncode, 1, "a dry run says so too")
        self.assertIn("[project-id-change]", r.stderr)

    def test_a_file_without_an_id_takes_the_stored_one(self):
        self.set_id(self.conf, "alpha", None)
        a = self.export()
        for mode in ("overwrite", "replace"):
            with self.subTest(mode=mode):
                t, conf = self.machine(stored=ID_B)
                r = self.run_import(a, t, mode)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                got = jd(os.path.join(conf, "projects", "alpha.json"))
                self.assertEqual(got["id"], ID_B)
                self.assertEqual(got["repo"], {"path": "/x/alpha"}, "the rest of the archive's answers came in")

    def test_an_address_project_attach_would_refuse_stops_the_import(self):
        path = os.path.join(self.conf, "projects", "alpha.json")
        plain = jd(path)
        for n, (url, said) in enumerate((("https://me:s3cr3t@example.net/a", "[repo-url-sign-in]"), ("ssh://me%3As3cr3t@example.net/a", "[repo-url-sign-in]"),
                                         ("https://example.net/a?t=s3cr3t", "[repo-url-sign-in]"), ("https://example.net/s3cr3t\nplan:", "is not printable"))):
            self.write(path, json.dumps(dict(plain, repo={"path": "/x/alpha", "url": url})))
            a = self.export("url%d.tar.gz" % n)
            for mode in ("merge", "overwrite", "replace"):
                with self.subTest(url=url, mode=mode):
                    t, conf = self.machine(stored=ID_A)
                    before = rd(os.path.join(conf, "projects", "alpha.json"))
                    r = self.run_import(a, t, mode)
                    self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                    self.assertIn(said, r.stderr)
                    self.assertNotIn("s3cr3t", r.stdout + r.stderr)
                    self.assertEqual(rd(os.path.join(conf, "projects", "alpha.json")), before)
                    self.assertFalse(os.path.isdir(os.path.join(t["QARGI_STATE"], "backups")))
        t, conf = self.machine(stored=ID_A)
        r = self.qargi(["import", a, "--only", "config", "--project", "beta", "--mode", "merge"], answers=["y"], env=t)
        self.assertNotIn("is not printable", r.stderr, "a project the import does not take is not looked at")
        self.write(path, json.dumps(dict(plain, repo={"path": "/x/alpha", "url": "git@example.net:a/x.git"})))
        r = self.run_import(self.export("plain.tar.gz"), t)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_where_no_id_is_stored_the_archives_id_is_kept(self):
        a = self.export()
        for label, stored in (("stored answers without an id", "none"), ("no stored project", "absent")):
            for mode in ("merge", "overwrite", "replace"):
                with self.subTest(case=label, mode=mode):
                    t, conf = self.machine(stored=None)
                    if stored == "absent":
                        os.remove(os.path.join(conf, "projects", "alpha.json"))
                    r = self.run_import(a, t, mode)
                    self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                    if stored == "none" and mode == "merge":
                        self.assertNotIn("id", jd(os.path.join(conf, "projects", "alpha.json")), "merge keeps what is stored, an id-less file among it")
                    else:
                        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["id"], ID_A)

    def test_an_id_that_another_stored_project_holds_is_refused(self):
        a = self.export()
        for label, kw in (("alpha stored without an id", dict(stored=None)), ("no alpha", dict(stored=None))):
            with self.subTest(case=label):
                t, conf = self.machine(others=[("gamma", ID_A)], **kw)
                if label == "no alpha":
                    os.remove(os.path.join(conf, "projects", "alpha.json"))
                snap = {n: rd(os.path.join(conf, "projects", n)) for n in os.listdir(os.path.join(conf, "projects")) if n.endswith(".json")}
                r = self.run_import(a, t)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("[project-id-taken]", r.stderr)
                self.assertIn("gamma", r.stderr)
                self.assertEqual({n: rd(os.path.join(conf, "projects", n)) for n in os.listdir(os.path.join(conf, "projects")) if n.endswith(".json")}, snap)

    def test_two_projects_of_one_archive_with_one_id_are_refused(self):
        self.set_id(self.conf, "beta", ID_A)
        a = self.export()
        t, conf = self.machine(stored=None)
        os.remove(os.path.join(conf, "projects", "alpha.json"))
        r = self.qargi(["import", a, "--only", "config", "--project", "alpha,beta", "--mode", "overwrite"], answers=["y"], env=t)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("[project-id-taken]", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(conf, "projects", "beta.json")))

    def test_an_id_that_is_not_32_lower_case_hex_is_refused(self):
        for bad in ("x", ID_A.upper(), 5):
            with self.subTest(bad=bad):
                self.set_id(self.conf, "alpha", bad)
                a = self.export("bad-%s.tar.gz" % type(bad).__name__ + str(len(str(bad))))
                t, conf = self.machine(stored=None)
                r = self.run_import(a, t)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("[project-id-change]", r.stderr)
                self.assertIn("not-an-id", r.stderr)
                self.assertNotIn("id", jd(os.path.join(conf, "projects", "alpha.json")))

    def test_the_apply_looks_again_under_the_lock_and_waits_for_it(self):
        # a project id made on the machine after the archive was read, while the apply waits for the lock of the answers, is the stored one
        a = self.export()
        t, conf = self.machine(stored=None)
        lock = os.path.join(conf, "projects", ".alpha.lock")
        held = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)       # the test holds the lock of the answers itself, as project id does
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            proc = subprocess.Popen([BIN, "import", a, "--only", "config", "--project", "alpha", "--mode", "overwrite"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=self.t,
                                    env=dict(self.env, **t, QARGI_TTY_IN=os.path.join(self.t, "in"), QARGI_TTY_OUT=os.path.join(self.t, "out")))
            self.write(os.path.join(self.t, "in"), "y\n")
            open(os.path.join(self.t, "out"), "w").close()
            self.assertTrue(hermetic.wait_lock_waiters(lock, 1, [proc]), "the import waits for the lock of the answers")
            self.set_id(conf, "alpha", ID_B)       # made while the import waits, under the lock the test holds
        finally:
            os.close(held)
        out, err = proc.communicate(timeout=30)
        self.assertEqual(proc.returncode, 1, out + err)
        self.assertIn("[project-id-change]", err)
        self.assertEqual(jd(os.path.join(conf, "projects", "alpha.json"))["id"], ID_B)

    def hold(self, path):
        """The test holds the lock file at path itself (made if need be), as the lock of another writer; the descriptor, which closes the hold."""
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def start_import(self, archive, t, project, tag):
        """An import of config of one project, confirmed in advance, running in the background with its own scripted terminal."""
        tin, tout = os.path.join(self.t, "in-" + tag), os.path.join(self.t, "out-" + tag)
        self.write(tin, "y\n")
        open(tout, "w").close()
        return subprocess.Popen([BIN, "import", archive, "--only", "config", "--project", project, "--mode", "overwrite"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=self.t,
                                env=dict(self.env, **t, QARGI_TTY_IN=tin, QARGI_TTY_OUT=tout))

    def test_two_imports_of_one_id_under_two_names_never_both_store_it(self):
        # neither name is stored, so each import's check finds no holder: only a lock that covers both names keeps the second from storing the id too
        a1 = self.export("one.tar.gz", extra=["--project", "alpha"])
        self.set_id(self.conf, "beta", ID_A)
        a2 = self.export("two.tar.gz", extra=["--project", "beta"])
        t, conf = self.machine(stored=None)
        os.remove(os.path.join(conf, "projects", "alpha.json"))
        lock = os.path.join(conf, "projects", ".import-ids.lock")
        held = self.hold(lock)
        procs = []
        try:
            try:
                procs.append(self.start_import(a1, t, "alpha", "one"))
                procs.append(self.start_import(a2, t, "beta", "two"))
                self.assertTrue(hermetic.wait_lock_waiters(lock, 2, procs), "both imports wait for the one lock of the machine's imports")
            finally:
                os.close(held)
            results = [p.communicate(timeout=60) + (p.returncode,) for p in procs]
            self.assertEqual(sorted(r[2] for r in results), [0, 1], str(results))
            refused = next(r for r in results if r[2] == 1)
            self.assertIn("[project-id-taken]", refused[1])
            stored = {n: jd(os.path.join(conf, "projects", n + ".json")).get("id") for n in ("alpha", "beta") if os.path.exists(os.path.join(conf, "projects", n + ".json"))}
            self.assertEqual(list(stored.values()), [ID_A], "one stored project holds the id, the other was not stored: %r" % stored)
        finally:
            for p in procs:         # a failed assertion or a timeout leaves the imports running or unreaped: end them, reap them, close their pipes
                if p.poll() is None:
                    p.kill()
                p.wait()
                for f in (p.stdout, p.stderr):
                    if f:
                        f.close()

    def test_an_import_planned_before_a_removal_does_not_bring_the_old_id_back(self):
        # the plan was made while alpha was stored with an id (the archive's file has none, so the check wrote the stored one into its copy); alpha is removed while
        # the apply waits for the lock of its answers: the archive's own bytes are checked again, so alpha comes back as the archive has it, without an id
        self.set_id(self.conf, "alpha", None)
        a = self.export()
        t, conf = self.machine(stored=ID_B)
        path = os.path.join(conf, "projects", "alpha.json")
        lock = os.path.join(conf, "projects", ".alpha.lock")
        held = self.hold(lock)
        procs = []
        try:
            procs = [self.start_import(a, t, "alpha", "one")]
            self.assertTrue(hermetic.wait_lock_waiters(lock, 1, procs), "the import waits for the lock of the answers")
            os.remove(path)        # project remove, under the lock the test holds
        finally:
            os.close(held)
        out, err = procs[0].communicate(timeout=60)
        self.assertEqual(procs[0].returncode, 0, out + err)
        got = jd(path)
        self.assertNotIn("id", got, "the id the project had before it was removed is not written back")
        self.assertEqual(got["repo"], {"path": "/x/alpha"}, "the archive's answers came in")

    def test_a_gated_answer_changed_after_the_plan_refuses_the_import(self):
        # the plan was made while this machine stored the gated answer as the archive holds it (nothing to hold back); packs member-skills alpha --disable,
        # or provider disable, stores it off while the apply waits for the lock of the answers: the gate runs again under the lock, and since what it would
        # write is no longer what the plan used, the import is refused with nothing written. Run again, it plans with the stored value and holds the key
        for key, on, off in (("packs.member_skills", True, False), ("models.extensions", ["ext-a"], [])):
            outer, inner = key.split(".")
            src = os.path.join(self.conf, "projects", "alpha.json")
            doc = jd(src)
            doc[outer] = {inner: on}
            self.write(src, json.dumps(doc))
            a = self.export(key + ".tar.gz")
            t, conf = self.machine(stored=ID_A)
            path = os.path.join(conf, "projects", "alpha.json")
            mine = jd(path)
            mine[outer] = {inner: on}
            self.write(path, json.dumps(mine))
            lock = os.path.join(conf, "projects", ".alpha.lock")
            held = self.hold(lock)
            procs = []
            try:
                procs = [self.start_import(a, t, "alpha", key)]
                self.assertTrue(hermetic.wait_lock_waiters(lock, 1, procs), "the import waits for the lock of the answers")
                mine[outer] = {inner: off}
                self.write(path, json.dumps(mine))       # the verb of the key, under the lock the test holds
            finally:
                os.close(held)
            out, err = procs[0].communicate(timeout=60)
            self.assertEqual(procs[0].returncode, 1, key + out + err)
            self.assertIn("alpha", err)
            self.assertIn(key, err)
            self.assertIn("run the import again", err)
            self.assertEqual(jd(path), mine, key + ": nothing was written")
            self.assertFalse(os.path.isdir(os.path.join(t["QARGI_STATE"], "backups")), key + ": the apply did not start")
            # run again: the plan sees the stored value, the gate holds the key and the rest of the answers comes in
            r = self.run_import(a, t)
            self.assertEqual(r.returncode, 0, key + r.stdout + r.stderr)
            self.assertIn("would add or change " + key, r.stderr)
            got = jd(path)
            self.assertEqual(got[outer], {inner: off}, key)
            self.assertEqual(got["repo"], {"path": "/x/alpha"}, key)

    def test_the_lock_of_the_imports_never_travels_in_an_export(self):
        for n in (".import-ids.lock", ".alpha.lock", ".beta.lock"):
            self.write(os.path.join(self.conf, "projects", n), "")
        self.assertEqual([n for n in self.members(self.export()) if "lock" in n], [])


class RoundTrip(Env):
    """What export writes, import must accept: a library with a skill pack and a tool pack moves to a fresh home as it is."""

    LIB = {
        "packs/skills/example-skill/SKILL.md": "# example skill\n",
        "packs/skills/example-skill/.pack.json": '{"name":"example-skill","kind":"skill"}',
        "packs/skills/example-skill/scripts/run.sh": "#!/bin/sh\necho hi\n",
        "packs/skills/example-skill/notes/deep/.hidden-note": "a dot file in a nested folder\n",
        "packs/tools/example-tool.json": '{"name":"example-tool"}',
        "packs/tools/example-tool.pack.json": '{"name":"example-tool","kind":"tool"}',
        "packs/accepted.json": "{}",
        "packs/accepted.json.lock": "",
        "profiles/alpha.md": "profile text",
    }

    def setUp(self):
        super().setUp()
        for rel, text in self.LIB.items():
            self.write(os.path.join(self.conf, rel), text)
        os.chmod(os.path.join(self.conf, "packs/skills/example-skill/scripts/run.sh"), 0o755)
        self.write(os.path.join(self.t, "pw"), "pw-round-trip\n")

    def tree(self, base, sub):
        out = {}
        for dp, _, fs in os.walk(os.path.join(base, sub)):
            for f in fs:
                full = os.path.join(dp, f)
                out[os.path.relpath(full, base)] = rd(full)
        return out

    def round_trip(self, only):
        arc = os.path.join(self.t, "rt-%s.gpg" % only.replace(",", "_"))
        r = self.qargi(["export", "--only", only, "--project", "alpha", "--password-file", os.path.join(self.t, "pw"), "--out", arc])
        self.assertEqual(r.returncode, 0, r.stderr)
        for d in ("c2", "s2", "fake2"):
            shutil.rmtree(os.path.join(self.t, d), ignore_errors=True)
        t, conf, state, fake = self.fresh_target()
        self.put_store(fake, "memstore_A", {})
        self.put_store(fake, "memstore_B", {})
        r = self.qargi(["import", arc, "--only", only, "--project", "alpha", "--mode", "overwrite", "--password-file", os.path.join(self.t, "pw")], answers=["y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return conf, state, fake

    def test_the_library_and_everything_else_survive_each_part_combination(self):
        for only in ("config", "credentials", "config,credentials", "definitions", "memories", "state", "config,definitions,memories,state,credentials"):
            conf, state, fake = self.round_trip(only)
            parts = only.split(",")
            if "config" in parts:
                self.assertEqual(self.tree(conf, "packs"), self.tree(self.conf, "packs"), only)
                self.assertTrue(os.path.exists(os.path.join(conf, "packs/skills/example-skill/.pack.json")), only)
                for rel in self.LIB:
                    if rel.startswith("packs/"):
                        self.assertEqual(os.stat(os.path.join(conf, rel)).st_mode & 0o111 != 0, os.stat(os.path.join(self.conf, rel)).st_mode & 0o111 != 0, (only, rel))
                self.assertTrue(os.access(os.path.join(conf, "packs/skills/example-skill/scripts/run.sh"), os.X_OK), only)
                self.assertEqual(rd(os.path.join(conf, "profiles/alpha.md")), "profile text", only)
                self.assertEqual(sorted(jd(os.path.join(conf, "instances.json"))), ["alpha-build", "alpha-write"], only)
            else:
                self.assertFalse(os.path.exists(os.path.join(conf, "packs")), only)
            self.assertEqual(self.tree(conf, "credentials") if "credentials" in parts else {}, self.tree(self.conf, "credentials") if "credentials" in parts else {}, only)
            if "state" in parts:
                self.assertEqual(rd(os.path.join(state, "audit.log")).splitlines()[:2], ['{"verb":"one"}', '{"verb":"two"}'], only)
                self.assertEqual(sorted(jd(os.path.join(state, "sessions.json"))), ["sesn_1"], only)
            if "definitions" in parts:
                self.assertEqual(sorted(self.tree(state, "definitions")), ["definitions/alpha-build/agent.json", "definitions/alpha-build/deployment.json", "definitions/alpha-build/environment.json",
                                                                           "definitions/alpha-write/agent.json", "definitions/alpha-write/deployment.json", "definitions/alpha-write/environment.json"], only)
            if "memories" in parts:
                self.assertEqual(self.store_notes_at(fake, "memstore_A"), self.store_notes("memstore_A"), only)

    def store_notes_at(self, fake, store):
        d = os.path.join(fake, "stores", store)
        return {jd(os.path.join(d, f))["path"]: jd(os.path.join(d, f))["content"] for f in os.listdir(d)}

    def test_export_refuses_a_name_that_import_would_refuse(self):
        self.write(os.path.join(self.conf, "packs/skills/example-skill/my notes.md"), "x")
        r = self.qargi(["export", "--only", "config", "--no-encrypt", "--out", os.path.join(self.t, "no.tar.gz")])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("the reader would refuse", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.t, "no.tar.gz")))

    def test_a_symbolic_link_in_the_library_is_left_out_with_a_note(self):
        os.symlink("/etc/hostname", os.path.join(self.conf, "packs/skills/example-skill/link.md"))
        r = self.qargi(["export", "--only", "config", "--no-encrypt", "--out", os.path.join(self.t, "l.tar.gz")])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("symbolic link", r.stderr)
        self.assertNotIn("config/packs/skills/example-skill/link.md", self.members(os.path.join(self.t, "l.tar.gz")))

    def test_a_memory_note_with_an_unreadable_name_is_left_out_with_a_note(self):
        self.put_store(self.fake, "memstore_A", {"/odd/./note.md": "x"})
        arc = os.path.join(self.t, "m.tar.gz")
        r = self.qargi(["export", "--only", "memories", "--no-encrypt", "--out", arc])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("left out", r.stderr)
        names = self.members(arc)
        self.assertIn("memories/alpha/memory/README.md", names)
        self.assertFalse([n for n in names if "odd" in n])

    def test_a_script_that_lost_its_executable_bit_is_a_change_and_gets_it_back(self):
        arc = os.path.join(self.t, "x.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc]).returncode, 0)
        t, conf, state, fake = self.fresh_target()
        script = os.path.join(conf, "packs/skills/example-skill/scripts/run.sh")
        self.write(script, self.LIB["packs/skills/example-skill/scripts/run.sh"])
        os.chmod(script, 0o644)
        r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", "overwrite"], answers=["y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue(os.access(script, os.X_OK))
        self.assertEqual(os.stat(script).st_mode & 0o777, 0o700)

    def test_an_imported_pack_origin_is_marked_restored_and_contacted_by_nothing(self):
        """A pack record that comes back through import keeps its origin as written, marked restored (spec 3.1), and loses its approval; the same
        archive again is no change. Approved here (seal), update refuses it with origin-unconfirmed and outdated calls it restored, before
        anything is fetched."""
        skill = os.path.join(self.conf, "packs/skills/example-skill")
        self.write(os.path.join(skill, "SKILL.md"), "---\nname: example-skill\ndescription: Use when testing an archive.\n---\n\n# example skill\n")
        origin = {"type": "git", "url": "https://forge.example/acme/skills.git", "ref": "main", "ref_kind": "branch", "commit": "c" * 40,
                  "path": "skills/example-skill", "tree": "d" * 40, "fetched": "2026-12-01T00:00:00Z"}
        doc = {"kind": "skill", "compatible_providers": ["any"], "origin": origin}
        self.write(os.path.join(skill, ".pack.json"), json.dumps(doc))
        h = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "packs_check.py"), "hash", skill], capture_output=True, text=True, env=self.env)
        self.assertEqual(h.returncode, 0, h.stderr)
        doc["sha256"] = h.stdout.strip()
        self.write(os.path.join(skill, ".pack.json"), json.dumps(doc))
        arc = os.path.join(self.t, "o.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc]).returncode, 0)
        t, conf, state, fake = self.fresh_target()
        r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", "overwrite"], answers=["y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        got = jd(os.path.join(conf, "packs/skills/example-skill/.pack.json"))
        self.assertEqual(got["origin"], dict(origin, restored=True))
        self.assertEqual({k: v for k, v in got.items() if k != "origin"}, {k: v for k, v in doc.items() if k not in ("origin", "sha256")})
        self.assertIn("marked restored", r.stdout)
        r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", "overwrite", "--dry-run"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("change config/packs/skills/example-skill/.pack.json", r.stdout)
        self.seal("skill", "example-skill", t)
        r = self.qargi(["packs", "outdated"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertRegex(r.stdout, r"(?m)^restored skill example-skill: restored from an archive.*--set-origin URL --ref REF")
        r = self.qargi(["skill", "update", "example-skill"], env=t)
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        self.assertIn("[origin-unconfirmed] skill update: the origin of pack example-skill is restored", r.stderr + r.stdout)

    def seal(self, kind, name, env):
        """KIND seal NAME on the machine of ENV: the plan, then its token with the owner's words. Returns the output of the apply."""
        r = self.qargi([kind, "seal", name], env=env)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        token = re.search(r"plan token: ([0-9a-f]{12})", r.stdout).group(1)
        r = self.qargi([kind, "seal", name, "--plan", token, "--approved", "the owner reviewed it on this machine"], env=env)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r

    def snapshot(self, kind, name, conf, state):
        """The verified generation provisioning, packs load and the cloud render deliver a pack from (lib/packs_txn.py snapshot)."""
        return subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "packs_txn.py"), "snapshot", kind, name, "--packs", os.path.join(conf, "packs"),
                               "--state", state, "--conf", conf, "--verb", "packs render"], capture_output=True, text=True, env=dict(self.env, QARGI_CONF=conf, QARGI_STATE=state),
                              cwd=self.t)

    def approved_pack(self, conf, kind, name):
        """A skill (a directory) or a tool (a file) in the library of CONF with a record that approves its content; returns the record."""
        if kind == "skill":
            p = os.path.join(conf, "packs/skills", name)
            self.write(os.path.join(p, "SKILL.md"), "---\nname: %s\ndescription: Use when testing what an import approves.\n---\n\n# %s\n" % (name, name))
            rec_file = os.path.join(p, ".pack.json")
        else:
            p = os.path.join(conf, "packs/tools", name + ".json")
            self.write(p, json.dumps({"name": name, "url": "https://example.net/mcp", "vault_ids": [], "tools": {"read_item": "always_ask"}}))
            rec_file = os.path.join(conf, "packs/tools", name + ".pack.json")
        rec = {"kind": kind, "compatible_providers": ["any"], "exec": []}
        self.write(rec_file, json.dumps(rec))
        h = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "packs_check.py"), "hash", p], capture_output=True, text=True, env=self.env)
        self.assertEqual(h.returncode, 0, h.stderr)
        rec["sha256"] = h.stdout.strip()
        self.write(rec_file, json.dumps(rec))
        return rec

    def test_an_imported_skill_or_tool_is_unapproved_until_the_owner_seals_it_here(self):
        """The approval a skill or tool record carries in an archive was made elsewhere: import takes it out, so check and provisioning refuse the
        pack (library-unapproved) on the target until a seal there, with its plan token and the owner's words, approves the content again."""
        for kind, name in (("skill", "carried-skill"), ("tool", "carried-tool")):
            self.approved_pack(self.conf, kind, name)
            s = self.snapshot(kind, name, self.conf, self.state)
            self.assertEqual(s.returncode, 0, s.stderr + s.stdout)
            r = self.qargi([kind, "link", name, "--scope", "project", "--project", "alpha"])     # the links travel with the library
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        arc = os.path.join(self.t, "a.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc]).returncode, 0)
        self.assertIn('"sha256"', self.members(arc)["config/packs/skills/carried-skill/.pack.json"].decode())
        for mode in ("merge", "overwrite", "replace"):
            t, conf, state, fake = self.new_target()
            r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", mode, "--dry-run"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("carry an approval this machine did not make", r.stderr, mode)
            r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", mode], answers=["y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("2 pack(s) came without their approval", r.stdout, mode)
            self.assertNotIn("sha256", jd(os.path.join(conf, "packs/skills/carried-skill/.pack.json")), mode)
            self.assertNotIn("sha256", jd(os.path.join(conf, "packs/tools/carried-tool.pack.json")), mode)
            for kind, name in (("skill", "carried-skill"), ("tool", "carried-tool")):
                s = self.snapshot(kind, name, conf, state)
                self.assertNotEqual(s.returncode, 0, (mode, kind))
                self.assertIn("library-unapproved", s.stderr + s.stdout, (mode, kind))
        for kind, name in (("skill", "carried-skill"), ("tool", "carried-tool")):
            r = self.qargi([kind, "check", "alpha", "build"], env=t)
            self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
            self.assertIn("FAIL %s:%s: [library-unapproved] no approval is recorded" % (kind, name), r.stdout)
            r = self.qargi([kind, "link", name, "--scope", "user"], env=t)
            self.assertNotEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("library-unapproved", r.stderr + r.stdout)
            self.seal(kind, name, t)
            r = self.qargi([kind, "check", "alpha", "build"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("ok   %s:%s" % (kind, name), r.stdout)
            s = self.snapshot(kind, name, conf, state)
            self.assertEqual(s.returncode, 0, s.stderr + s.stdout)

    def test_an_approval_this_machine_holds_for_the_same_content_is_kept(self):
        """Restoring a copy of this machine's own library: a record whose approval is the one the stored record of the pack carries keeps it (the
        content it covers was approved here), and one whose approval differs from the stored one loses it."""
        rec = self.approved_pack(self.conf, "skill", "own-skill")
        other = self.approved_pack(self.conf, "skill", "edited-skill")
        arc = os.path.join(self.t, "own.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc]).returncode, 0)
        recfile = os.path.join(self.conf, "packs/skills/edited-skill/.pack.json")
        self.write(recfile, json.dumps(dict(other, sha256="0" * 16)))     # the stored approval of edited-skill is another one now
        r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", "overwrite"], answers=["y"])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertEqual(jd(os.path.join(self.conf, "packs/skills/own-skill/.pack.json"))["sha256"], rec["sha256"])
        self.assertEqual(self.snapshot("skill", "own-skill", self.conf, self.state).returncode, 0)
        self.assertNotIn("sha256", jd(recfile))
        self.assertIn("1 pack(s) came without their approval", r.stdout)

    def test_a_pack_record_that_is_not_one_json_object_refuses_the_archive(self):
        """The library reads a record that python's parser refuses with jq (lib/packs_check.py approved_from), so a record the import cannot read
        could carry an approval past it: such an archive is refused whole, and nothing is written."""
        arc = os.path.join(self.t, "r.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc]).returncode, 0)
        for bad in (b'{"kind": "skill", "sha256": "0123456789abcdef"} {}', b'["not", "an", "object"]', b'\xff{}'):
            old = self.with_files(arc, {"config/packs/skills/odd-skill/SKILL.md": b"# odd\n", "config/packs/skills/odd-skill/.pack.json": bad})
            t, conf, state, fake = self.new_target()
            for extra, answers in ((["--dry-run"], None), ([], ["y"])):
                r = self.qargi(["import", old, "--only", "config", "--project", "alpha", "--mode", "overwrite"] + extra, answers=answers, env=t)
                self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
                self.assertIn("config/packs/skills/odd-skill/.pack.json is not one JSON object", r.stderr)
            self.assertFalse(os.path.exists(os.path.join(conf, "packs")), bad)

    @staticmethod
    def acceptance(sha, path="/x/alpha/.claude/skills/s", words="the owner read it"):
        """A record of accepted.json as lib/packs_audit.py store writes it."""
        return {"sha256": sha, "path": path, "approved": words, "at": "2026-12-01T00:00:00Z", "resource": "skills", "provider": "claude-code"}

    def acceptance_of(self, conf, scope, name):
        """lib/packs_audit.py acceptance: the stored acceptance of NAME (user, or project alpha) in the library of CONF; (exit status, output)."""
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "packs_audit.py"), "acceptance", os.path.join(conf, "packs", "accepted.json"), scope, "alpha", name],
                           capture_output=True, text=True, env=dict(self.env, QARGI_CONF=conf), cwd=self.t)
        return r.returncode, r.stdout + r.stderr

    def test_an_imported_skill_acceptance_counts_only_when_this_machine_holds_it(self):
        """accepted.json holds the owner's acceptances of skills qargi does not manage (qargi skill accept, a plan token and the owner's words),
        each bound to a content hash. One in an archive was made elsewhere: import keeps only the ones this machine holds already (the same table,
        key, resource, provider and hash), writes this machine's record for them, and counts the rest in a note."""
        own = self.acceptance("1" * 64, path="/here/own", words="accepted on this machine")
        carried = {"user": {"foreign-skill": self.acceptance("a" * 64), "own-skill": dict(own, path="/there/own", approved="words from elsewhere")},
                   "projects": {"alpha": {"proj-skill": self.acceptance("c" * 64), "moved-skill": self.acceptance("d" * 64)}}}
        self.write(os.path.join(self.conf, "packs/accepted.json"), json.dumps(carried))
        arc = os.path.join(self.t, "acc.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc]).returncode, 0)
        mine = {"user": {"own-skill": own}, "projects": {"alpha": {"moved-skill": self.acceptance("e" * 64)}}}
        for mode in ("merge", "overwrite", "replace"):
            t, conf, state, fake = self.new_target()
            self.write(os.path.join(conf, "packs/accepted.json"), json.dumps(mine))
            r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", mode, "--dry-run"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("note: 3 acceptance(s) of skills in config/packs/accepted.json were not made on this machine", r.stderr, mode)
            r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", mode], answers=["y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            got = jd(os.path.join(conf, "packs/accepted.json"))
            if mode == "merge":                 # the stored file differs: merge keeps it as it is
                self.assertEqual(got, mine)
                self.assertNotIn("skill acceptance(s) of the archive were left out", r.stdout)
                continue
            self.assertEqual(got, {"user": {"own-skill": own}, "projects": {}}, mode)     # this machine's own record, not the archive's
            self.assertIn("3 skill acceptance(s) of the archive were left out", r.stdout, mode)
            self.assertEqual(self.acceptance_of(conf, "user", "own-skill")[0], 0, mode)
            for scope, name in (("user", "foreign-skill"), ("project", "proj-skill"), ("project", "moved-skill")):
                rc, out = self.acceptance_of(conf, scope, name)
                self.assertEqual(rc, 1, (mode, name, out))
                self.assertIn("is not accepted", out)
        # a machine that holds none: every acceptance is withheld, whatever the mode
        t, conf, state, fake = self.new_target()
        r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", "merge"], answers=["y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("note: 4 acceptance(s) of skills", r.stderr)
        self.assertIn("4 skill acceptance(s) of the archive were left out", r.stdout)
        self.assertEqual(jd(os.path.join(conf, "packs/accepted.json")), {"user": {}, "projects": {}})
        # a copy of this machine's own acceptances comes back as it is, with no note
        before = rd(os.path.join(self.conf, "packs/accepted.json"))
        r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", "overwrite"], answers=["y"])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("acceptance", r.stderr + r.stdout)
        self.assertEqual(rd(os.path.join(self.conf, "packs/accepted.json")), before)

    def test_an_accepted_json_the_import_cannot_read_refuses_the_archive(self):
        """accepted.json that is not one JSON object holding a user and a projects object refuses the archive, with nothing written: the import
        could not tell which acceptances it carries."""
        arc = os.path.join(self.t, "r.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc]).returncode, 0)
        for bad in (b'{"user": {}} {"user": {"s": {"sha256": "0"}}}', b'["user"]', b'{"user": [], "projects": {}}', b'{"projects": "alpha"}'):
            old = self.with_files(arc, {"config/packs/accepted.json": bad})
            t, conf, state, fake = self.new_target()
            for extra, answers in ((["--dry-run"], None), ([], ["y"])):
                r = self.qargi(["import", old, "--only", "config", "--project", "alpha", "--mode", "overwrite"] + extra, answers=answers, env=t)
                self.assertEqual(r.returncode, 1, (bad, r.stderr + r.stdout))
                self.assertIn("config/packs/accepted.json", r.stderr)
                self.assertIn("refusing the archive, nothing was written", r.stderr)
            self.assertFalse(os.path.exists(os.path.join(conf, "packs")), bad)

    def provider_step(self, args, env=None):
        """qargi provider ARGS: the plan, then its token with the owner's words. Returns the output of the apply."""
        r = self.qargi(["provider"] + args, env=env)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        token = re.search(r"plan token: ([0-9a-f]{12})", r.stdout).group(1)
        r = self.qargi(["provider"] + args + ["--plan", token, "--approved", "the owner reviewed it on this machine"], env=env)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r

    def test_an_imported_provider_pack_is_never_sealed_or_verified_until_approved_here(self):
        """A provider pack (packs/providers/NAME) travels in the config part with its record. The seal in that record (sealed, sha256, the approval's
        words, the hashes of its executables) was made elsewhere, and lib/provider.py uses a library pack, runs its executables and counts its
        verification only while it is sealed: import writes the record unsealed, so the pack is not used until `provider seal` with its plan token
        and the owner's words. Its verification records (STATE/providers/NAME/verified.json) never travel: the state part holds the sessions and
        the audit log only, and the reader refuses any other file there. (Its enablement for a project, models.extensions, is an answer the archive
        cannot add: test_the_archive_cannot_add_or_change_the_gated_answers.)"""
        self.provider_step(["new", "carriedrt", "--from", "minimal"])
        self.provider_step(["seal", "carriedrt"])
        r = self.qargi(["provider", "show", "carriedrt"])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        # a verification record of the source (what provider check or attest write), bound to the pack as it is sealed there
        self.write(os.path.join(self.state, "providers", "carriedrt", "verified.json"), json.dumps({"skills": {"hash": "0" * 64, "by": "attest", "at": "2026-12-01T00:00:00Z", "note": "x"}}))
        arc = os.path.join(self.t, "p.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config,state", "--no-encrypt", "--out", arc]).returncode, 0)
        names = self.members(arc)
        rec = json.loads(names["config/packs/providers/carriedrt/.pack.json"])
        self.assertIs(rec["sealed"], True)
        self.assertIn("sha256", rec)
        self.assertEqual([n for n in names if n.startswith("state/") and "providers" in n], [], sorted(names))
        for mode in ("merge", "overwrite", "replace"):
            t, conf, state, fake = self.new_target()
            r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", mode, "--dry-run"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("1 provider pack record(s) of the archive carry a seal this machine did not make", r.stderr, mode)
            r = self.qargi(["import", arc, "--only", "config,state", "--project", "alpha", "--mode", mode], answers=["y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("1 provider pack(s) came unsealed", r.stdout, mode)
            got = jd(os.path.join(conf, "packs/providers/carriedrt/.pack.json"))
            self.assertIs(got["sealed"], False, mode)
            self.assertEqual([k for k in ("sha256", "approved", "executables") if k in got], [], mode)
            self.assertEqual({k: v for k, v in got.items() if k != "sealed"}, {k: v for k, v in rec.items() if k not in ("sealed", "sha256", "approved", "executables")}, mode)
            self.assertEqual(rd(os.path.join(conf, "packs/providers/carriedrt/definition.json")), rd(os.path.join(self.conf, "packs/providers/carriedrt/definition.json")), mode)
            r = self.qargi(["provider", "show", "carriedrt"], env=t)
            self.assertNotEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("is not sealed", r.stderr + r.stdout, mode)
            self.assertFalse(os.path.exists(os.path.join(state, "providers")), mode)
        self.provider_step(["seal", "carriedrt"], env=t)
        r = self.qargi(["provider", "show", "carriedrt"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        # a seal this machine made for the same content is kept, with its own words: restoring a copy of the library seals nothing new
        mine = jd(os.path.join(conf, "packs/providers/carriedrt/.pack.json"))
        self.assertEqual(mine["sha256"], rec["sha256"])
        r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", "overwrite"], answers=["y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertNotIn("carry a seal", r.stderr)
        self.assertEqual({k: v for k, v in jd(os.path.join(conf, "packs/providers/carriedrt/.pack.json")).items() if k in ("sealed", "sha256", "approved", "executables")},
                         {k: v for k, v in mine.items() if k in ("sealed", "sha256", "approved", "executables")})
        # a verification record in an archive is refused before anything is read
        old = self.with_files(arc, {"state/providers/carriedrt/verified.json": b'{"skills": {"hash": "0", "by": "attest"}}'})
        r = self.qargi(["import", old, "--dry-run"], env=t)
        self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
        self.assertIn("not valid for its folder", r.stderr)

    def files_under(self, base):
        """{relative path: bytes} of every file under BASE (nothing when it does not exist)."""
        out = {}
        for dp, _, fs in os.walk(base):
            for f in fs:
                with open(os.path.join(dp, f), "rb") as fh:
                    out[os.path.relpath(os.path.join(dp, f), base)] = fh.read()
        return out

    def test_a_pack_name_another_kind_holds_refuses_the_import_and_stores_nothing(self):
        """A pack name is unique across skills, tools, media and generators (lib/packs_txn.py taken). An archive whose skill or tool has the name of
        a pack of another kind in the target library, or that holds one name under two kinds itself, is refused in every mode, the dry run too,
        naming the clash, and nothing is stored: no file of the configuration or the state, no backup, no audit line."""
        arc = os.path.join(self.t, "n.tar.gz")
        self.assertEqual(self.qargi(["export", "--only", "config,state", "--no-encrypt", "--out", arc]).returncode, 0)
        cases = [  # (what the target holds, the archive to import, the clash named)
            ("packs/tools/example-skill.json", arc, "the archive's skill example-skill and the tool example-skill of this library"),
            ("packs/media/example-skill/medium.json", arc, "the archive's skill example-skill and the medium example-skill of this library"),
            ("packs/generators/example-tool/generator.json", arc, "the archive's tool example-tool and the generator example-tool of this library"),
            ("packs/skills/example-tool/SKILL.md", arc, "the archive's tool example-tool and the skill example-tool of this library"),
            (None, self.with_files(arc, {"config/packs/skills/twice/SKILL.md": b"# twice\n", "config/packs/tools/twice.json": b'{"name": "twice"}'}),
             "the archive's skill twice and its tool twice"),
        ]
        for held, archive, clash in cases:
            for mode in ("merge", "overwrite", "replace"):
                t, conf, state, fake = self.new_target()
                if held:
                    self.write(os.path.join(conf, held), "{}")
                before = (self.files_under(conf), self.files_under(state))
                r = self.qargi(["import", archive, "--only", "config,state", "--project", "alpha", "--mode", mode, "--dry-run"], env=t)
                self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
                self.assertIn(clash, r.stderr, (held, mode))
                r = self.qargi(["import", archive, "--only", "config,state", "--project", "alpha", "--mode", mode], answers=["replace", "y"], env=t)
                self.assertEqual(r.returncode, 1, r.stderr + r.stdout)
                self.assertIn("a pack name is unique across skills, tools, media and generators", r.stderr, (held, mode))
                self.assertIn(clash, r.stderr, (held, mode))
                self.assertIn("Nothing was imported", r.stderr, (held, mode))
                self.assertEqual((self.files_under(conf), self.files_under(state)), before, (held, mode))
        # without the clash the same archive imports (the part left out with --only is not looked at)
        t, conf, state, fake = self.new_target()
        self.write(os.path.join(conf, "packs/tools/example-skill.json"), "{}")
        r = self.qargi(["import", arc, "--only", "state", "--project", "alpha", "--mode", "merge"], answers=["y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def test_an_export_after_an_interrupted_import_restores_no_intent_and_only_marked_records(self):
        """An import killed after its intent and its staged generation were written (lib/packs_txn.py, point staged) leaves .txn/ with an unmarked
        staged record. The export reads the library under its lock, so that transaction is completed first and only published generations go
        into the archive: no .txn/ and no .lock. Restored, every record with an origin is marked restored, and a later verb that takes the lock
        (whose recovery would publish a staged record) finds no transaction to publish."""
        src = os.path.join(self.t, "src", "demo")
        self.write(os.path.join(src, "SKILL.md"), "---\nname: demo\ndescription: Use when testing an export taken after an interrupted import.\n---\n\n# demo\n")
        pk = os.path.join(self.conf, "packs")
        drive = ("import os, signal, sys\nsys.path.insert(0, sys.argv[1])\nimport packs_txn as X\n"
                 "X._point = lambda n: os.kill(os.getpid(), signal.SIGKILL) if n == 'staged' else None\nsys.exit(X.main(sys.argv[2:]))\n")
        argv = ["import", "skill", src, "--compat", '["any"]', "--packs", pk, "--state", self.state, "--conf", self.conf]
        r = subprocess.run([sys.executable, "-I", "-c", drive, os.path.join(ROOT, "lib")] + argv, capture_output=True, text=True, env=self.env, cwd=self.t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        token = [ln.split()[2] for ln in r.stdout.splitlines() if ln.startswith("plan token: ")][0]
        r = subprocess.run([sys.executable, "-I", "-c", drive, os.path.join(ROOT, "lib")] + argv + ["--plan", token, "--approved", "go"],
                           capture_output=True, text=True, env=self.env, cwd=self.t)
        self.assertEqual(r.returncode, -9, r.stderr + r.stdout)
        txn = os.path.join(pk, ".txn")
        intents = [n for n in os.listdir(txn) if n.endswith(".json")]
        self.assertEqual(len(intents), 1, os.listdir(txn))
        staged = jd(os.path.join(txn, intents[0][:-5], "demo", ".pack.json"))
        self.assertEqual(staged["origin"]["type"], "dir")
        self.assertNotIn("restored", staged["origin"])
        self.assertFalse(os.path.exists(os.path.join(pk, "skills", "demo")), "the import was stopped before publication")
        arc = os.path.join(self.t, "t.tar.gz")
        r = self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc])
        self.assertEqual(r.returncode, 0, r.stderr)
        names = self.members(arc)
        self.assertEqual([n for n in names if n.startswith("config/packs/.txn") or n == "config/packs/.lock"], [], sorted(names))
        self.assertIn("config/packs/skills/demo/.pack.json", names, "the export completed the transaction, then took the published generation")
        t, conf, state, fake = self.fresh_target()
        r = self.qargi(["import", arc, "--only", "config", "--project", "alpha", "--mode", "overwrite"], answers=["y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

        def records():
            out = {}
            for dp, _, fs in os.walk(os.path.join(conf, "packs")):
                for f in fs:
                    if f.endswith(".pack.json"):
                        out[os.path.relpath(os.path.join(dp, f), conf)] = jd(os.path.join(dp, f))
            return out
        for _ in range(2):
            self.assertEqual([n for n in os.listdir(os.path.join(conf, "packs", ".txn")) if n.endswith(".json")] if os.path.isdir(os.path.join(conf, "packs", ".txn")) else [], [])
            recs = records()
            self.assertEqual(recs["packs/skills/demo/.pack.json"]["origin"]["restored"], True)
            self.assertEqual({k: v["origin"].get("restored") for k, v in recs.items() if isinstance(v.get("origin"), dict)},
                             {k: True for k, v in recs.items() if isinstance(v.get("origin"), dict)})
            r = self.qargi(["packs", "outdated"], env=t)   # takes the library lock: a recovery would publish here
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)

    def approve(self, conf, sub, name, kind):
        """The shipped pack packs/SUB/NAME in the library of CONF, with a record that approves its content."""
        d = os.path.join(conf, "packs", sub, name)
        shutil.copytree(os.path.join(ROOT, "packs", sub, name), d)
        rec = {"kind": kind, "compatible_providers": ["any"]}
        self.write(os.path.join(d, ".pack.json"), json.dumps(rec))
        h = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "packs_check.py"), "hash", d], capture_output=True, text=True, env=self.env)
        self.assertEqual(h.returncode, 0, h.stderr)
        rec["sha256"] = h.stdout.strip()
        self.write(os.path.join(d, ".pack.json"), json.dumps(rec))

    def approval(self, kind, name, env=None):
        """(exit status, the approval line of KIND show NAME or None, stderr)."""
        r = self.qargi([kind, "show", name], env=env)
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith("approval:")]
        return r.returncode, lines[0].split(" (")[0] if lines else None, r.stderr

    def with_files(self, arc, extra):
        """The archive ARC rewritten with the files EXTRA {name: bytes} added, as an export made before media were left out would hold them."""
        files = self.members(arc)
        manifest = json.loads(files.pop("manifest.json"))
        files.update(extra)
        for k, v in extra.items():
            manifest["files"][k] = {"sha256": hashlib.sha256(v).hexdigest(), "size": len(v), "project": None, "mode": "0600"}
        manifest["components"]["config"] = sum(1 for k in files if k.startswith("config/"))
        out = os.path.join(self.t, "carried.tar.gz")
        with tarfile.open(out, "w:gz") as tf:
            for name, data in [("manifest.json", json.dumps(manifest).encode())] + sorted(files.items()):
                ti = tarfile.TarInfo(name); ti.size = len(data); ti.mode = 0o600; tf.addfile(ti, io.BytesIO(data))
        return out

    def library_files(self, conf, sub):
        """{archive path: bytes} of every file under CONF/packs/SUB."""
        base, out = os.path.join(conf, "packs"), {}
        for dp, _, fs in os.walk(os.path.join(base, sub)):
            for f in fs:
                with open(os.path.join(dp, f), "rb") as fh:
                    out["config/packs/" + os.path.relpath(os.path.join(dp, f), base)] = fh.read()
        return out

    def new_target(self):
        for d in ("c2", "s2", "fake2"):
            shutil.rmtree(os.path.join(self.t, d), ignore_errors=True)
        return self.fresh_target()

    def test_an_approved_medium_or_generator_never_travels_in_an_archive(self):
        """A medium or a generator enters a library only through packs seed (media.md, generators.md). The export leaves the library's media and
        generators out with a note; an archive that still carries them, with records that approve them, restores neither in any mode, and
        replace neither changes nor removes the target's own: no medium or generator the archive approved is approved in the target library."""
        for kind, sub, name in (("medium", "media", "storybook"), ("generator", "generators", "flux-3-1")):
            self.approve(self.conf, sub, name, kind)
            self.assertEqual(self.approval(kind, name)[:2], (0, "approval: approved"), kind)
        arc = os.path.join(self.t, "media.tar.gz")
        r = self.qargi(["export", "--only", "config", "--no-encrypt", "--out", arc])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("2 medium and generator pack(s) of the library (media/storybook, generators/flux-3-1) are left out of the archive", r.stderr)
        names = self.members(arc)
        self.assertEqual([n for n in names if n.startswith(("config/packs/media", "config/packs/generators"))], [], sorted(names))
        self.assertIn("config/packs/skills/example-skill/.pack.json", names)
        # an archive that carries them anyway, approved: an export made before they were left out, or one made by hand
        carried = dict(self.library_files(self.conf, "media"), **self.library_files(self.conf, "generators"))
        self.assertIn("config/packs/media/storybook/.pack.json", carried)
        self.assertIn("config/packs/generators/flux-3-1/.pack.json", carried)
        old = self.with_files(arc, carried)
        for mode in ("merge", "overwrite", "replace"):
            t, conf, state, fake = self.new_target()
            self.write(os.path.join(conf, "packs/skills/local-only/SKILL.md"), "# a skill of the target alone\n")   # replace removes it
            r = self.qargi(["import", old, "--only", "config", "--project", "alpha", "--mode", mode, "--dry-run"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertNotIn("config/packs/media", r.stdout, mode)
            self.assertNotIn("config/packs/generators", r.stdout, mode)
            r = self.qargi(["import", old, "--only", "config", "--project", "alpha", "--mode", mode], answers=["replace", "y"] if mode == "replace" else ["y"], env=t)
            self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
            self.assertIn("note: %d file(s) of medium and generator packs" % len(carried), r.stderr, mode)
            self.assertIn("only through qargi packs seed", r.stderr, mode)
            self.assertTrue(os.path.isfile(os.path.join(conf, "packs/skills/example-skill/.pack.json")), mode)
            self.assertEqual(os.path.exists(os.path.join(conf, "packs/skills/local-only/SKILL.md")), mode != "replace", mode)
            self.assertFalse(os.path.exists(os.path.join(conf, "packs", "media")), mode)
            self.assertFalse(os.path.exists(os.path.join(conf, "packs", "generators")), mode)
            for kind, name in (("medium", "storybook"), ("generator", "flux-3-1")):
                rc, line, err = self.approval(kind, name, env=t)
                self.assertEqual((rc, line), (1, None), (mode, kind))
                self.assertIn("no %s %s in the library" % (kind, name), err, (mode, kind))
        # the target's own generator (seeded there) stays as it is: an archive's other copy, approved, neither changes nor removes it, even with replace
        t, conf, state, fake = self.new_target()
        self.approve(conf, "generators", "flux-3-1", "generator")
        self.write(os.path.join(conf, "packs/skills/local-only/SKILL.md"), "# a skill of the target alone\n")
        before = self.library_files(conf, "generators")
        other = dict(carried)
        other["config/packs/generators/flux-3-1/generator.json"] = carried["config/packs/generators/flux-3-1/generator.json"].replace(b"FLUX", b"FLUKS")
        self.assertNotEqual(other["config/packs/generators/flux-3-1/generator.json"], carried["config/packs/generators/flux-3-1/generator.json"])
        old = self.with_files(arc, other)
        r = self.qargi(["import", old, "--only", "config", "--project", "alpha", "--mode", "replace"], answers=["replace", "y"], env=t)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertIn("remove 1", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(conf, "packs/skills/local-only/SKILL.md")))
        self.assertEqual(self.library_files(conf, "generators"), before)
        self.assertFalse(os.path.exists(os.path.join(conf, "packs", "media")))
        self.assertEqual(self.approval("generator", "flux-3-1", env=t)[:2], (0, "approval: approved"))


class Hostile(Env):
    def archive(self, entries, manifest_files=None, fmt=1):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            files = {}
            for name, data in entries:
                if isinstance(data, tarfile.TarInfo):
                    tf.addfile(data); continue
                ti = tarfile.TarInfo(name); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
                files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "project": "alpha", "mode": "0600"}
            m = json.dumps({"format": fmt, "projects": ["alpha"], "components": {"config": 1}, "files": manifest_files if manifest_files is not None else files}).encode()
            ti = tarfile.TarInfo("manifest.json"); ti.size = len(m); tf.addfile(ti, io.BytesIO(m))
        p = os.path.join(self.t, "h.tar.gz")
        with open(p, "wb") as f:
            f.write(buf.getvalue())
        return p

    def dry(self, p):
        return self.qargi(["import", p, "--dry-run"])

    def test_path_traversal_and_absolute_names_are_refused(self):
        for name in ("../evil", "config/../../evil", "/etc/x"):
            r = self.dry(self.archive([(name, b"x")]))
            self.assertNotEqual(r.returncode, 0, name)
            self.assertIn("refusing", r.stderr)

    def test_links_and_unknown_folders_are_refused(self):
        ti = tarfile.TarInfo("config/projects/alpha.json"); ti.type = tarfile.SYMTYPE; ti.linkname = "/etc/passwd"
        r = self.dry(self.archive([("config/projects/alpha.json", ti)]))
        self.assertIn("refusing", r.stderr)
        r = self.dry(self.archive([("elsewhere/x", b"x")]))
        self.assertIn("outside the known folders", r.stderr)

    def test_dot_names_in_the_library_pass_but_dot_segments_do_not(self):
        r = self.dry(self.archive([("config/packs/skills/example-skill/.pack.json", b"{}")]))
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("config/packs/skills/example-skill/./.pack.json", "config/packs/skills/example-skill/../x", "config/packs//x", "config/packs/skills/x/.."):
            r = self.dry(self.archive([(name, b"{}")]))
            self.assertNotEqual(r.returncode, 0, name)
            self.assertIn("refusing", r.stderr)
        r = self.dry(self.archive([("config/packs", b"{}")]))
        self.assertIn("not valid for its folder", r.stderr)
        r = self.dry(self.archive([("config/other/x", b"{}")]))
        self.assertIn("not valid for its folder", r.stderr)

    def test_a_mode_other_than_the_two_the_export_writes_is_refused(self):
        for mode in ("0777", "4755", 755):
            p = self.archive([("config/packs/skills/example-skill/SKILL.md", b"x")], manifest_files={"config/packs/skills/example-skill/SKILL.md": {"sha256": hashlib.sha256(b"x").hexdigest(), "size": 1, "project": None, "mode": mode}})
            r = self.dry(p)
            self.assertNotEqual(r.returncode, 0, mode)
            self.assertIn("mode that is not valid", r.stderr)

    def test_a_manifest_without_modes_is_refused(self):
        p = self.archive([("config/profiles/a.md", b"x")], manifest_files={"config/profiles/a.md": {"sha256": hashlib.sha256(b"x").hexdigest(), "size": 1, "project": "alpha"}})
        self.assertIn("no mode", self.dry(p).stderr)

    def test_a_changed_file_fails_its_checksum(self):
        p = self.archive([("config/profiles/a.md", b"one")], manifest_files={"config/profiles/a.md": {"sha256": "0" * 64, "size": 3, "project": "alpha"}})
        self.assertIn("checksum", self.dry(p).stderr)

    def test_files_missing_from_or_extra_to_the_manifest_are_refused(self):
        p = self.archive([("config/profiles/a.md", b"one")], manifest_files={})
        self.assertIn("disagree", self.dry(p).stderr)

    def test_invalid_names_for_their_folder_are_refused(self):
        r = self.dry(self.archive([("config/projects/Bad Name.json", b"{}")]))
        self.assertIn("not valid for its folder", r.stderr)
        r = self.dry(self.archive([("credentials/a/b", b"x")]))
        self.assertIn("not valid for its folder", r.stderr)
        for lock in (".import-ids.lock", ".alpha.lock"):
            r = self.dry(self.archive([("config/projects/" + lock, b"")]))
            self.assertIn("not valid for its folder", r.stderr, "a lock file is not an item of an archive")

    def test_the_transaction_of_the_pack_library_in_an_archive_is_left_out(self):
        """An archive that carries the library's lock, an intent of .txn/ and a record staged there (an export made before they were left out)
        restores only the published pack: the others are named in a note and never written."""
        intent = json.dumps({"schema": 1, "id": "0123456789abcdef", "kind": "skill", "name": "demo", "new": "0" * 16}).encode()
        p = self.archive([("config/packs/.lock", b""), ("config/packs/.txn/0123456789abcdef.json", intent),
                          ("config/packs/.txn/0123456789abcdef/demo/.pack.json", b'{"origin": {"type": "dir"}}'),
                          ("config/packs/skills/other/.pack.json.tmp.42", b"{}"), ("config/packs/accepted.json", b"{}")])
        r = self.dry(p)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("note: 4 file(s) of the pack library's transaction", r.stderr)
        self.assertIn("add    config/packs/accepted.json", r.stdout)
        self.assertNotIn(".txn", r.stdout)
        self.assertNotIn("config/packs/.lock", r.stdout)

    def test_a_newer_format_and_a_non_archive_are_refused(self):
        self.assertIn("format 2", self.dry(self.archive([("config/profiles/a.md", b"x")], fmt=2)).stderr)
        p = os.path.join(self.t, "junk")
        self.write(p, "not an archive")
        self.assertNotEqual(self.dry(p).returncode, 0)


class WriteFile(unittest.TestCase):
    """transfer.write_file, the writer of every file an import stores: synced before the rename, and a write that fails leaves the file as it was and no
    temporary file."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(ROOT, "lib"))
        import transfer
        cls.X = transfer

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.f = os.path.join(self.d, "f.json")
        with open(self.f, "wb") as f:
            f.write(b"old\n")

    def test_the_new_file_is_synced_before_it_is_renamed(self):
        calls, fsync, replace = [], os.fsync, os.replace
        with mock.patch("os.fsync", side_effect=lambda fd: (calls.append("fsync"), fsync(fd))[1]), \
                mock.patch("os.replace", side_effect=lambda a, b: (calls.append("replace"), replace(a, b))[1]):
            self.X.write_file(self.f, b"new\n")
        self.assertEqual(calls, ["fsync", "replace"])
        self.assertEqual(rd(self.f), "new\n")

    def test_a_write_that_fails_leaves_the_file_as_it_was_and_no_temporary_file(self):
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
        resource.setrlimit(resource.RLIMIT_FSIZE, (1024, hard))   # python ignores SIGXFSZ: the write past the limit fails with EFBIG
        try:
            with self.assertRaises(OSError):
                self.X.write_file(self.f, b"x" * 4096)
        finally:
            resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
        self.assertEqual(rd(self.f), "old\n")
        self.assertEqual(os.listdir(self.d), ["f.json"])

    def test_a_sync_that_fails_leaves_the_file_as_it_was_and_no_temporary_file(self):
        with mock.patch("os.fsync", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(OSError):
                self.X.write_file(self.f, b"new\n")
        self.assertEqual(rd(self.f), "old\n")
        self.assertEqual(os.listdir(self.d), ["f.json"])


if __name__ == "__main__":
    unittest.main()

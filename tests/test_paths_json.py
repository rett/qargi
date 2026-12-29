#!/usr/bin/env python3
"""qargi paths [--project P] [--json] (lib/paths_doc.py): the document of the kind qargi-paths, which says what qargi reads, writes and executes for
one project and which network destinations it contacts, so that a sandbox profile is built from data.

  1. the three forms, run through bin/qargi in a scratch QARGI_HOME: without --project (no repository, work tree or network entry), a project
     without a seat (at most the one https remote of the origin's fetch URL, read only, with no credential) and a seated project (the entries of
     the assignment and projection directories, the mirror the assignment names and the spool, no network entry); each validates against the kind
     with qargi's own validator (lib/jsonkind.py) and keeps the rules a validator cannot say (the checks of tests/test_kinds.py, the kind's own test);
  2. an invalid seat marker and an assignment that names no mirror are refused, never read as unseated;
  3. the table matches the real paths: the paths that qargi's own verbs make in a scratch QARGI_HOME each lie at or below an entry of the document,
     every entry of the configuration and the state is where lib/paths.py, lib/lib.sh and the guard put it, and the verb itself writes nothing;
  4. the writers of each entry come from the one table of the verbs of the owner's class, which is held against lib/commands.py: every verb of
     it is a verb, every gated verb (one that takes --approved) is in it or named as one that writes no entry, and a verb a coordinator may run
     because it only reads is in none;
  5. the text form lists the same data.

Offline; temporary state only. Run: python3 tests/test_paths_json.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import contextlib, io, json, os, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commands as C  # noqa: E402
import jsonkind as J  # noqa: E402
import paths_doc as D  # noqa: E402
import test_kinds as K  # noqa: E402  (the kind's own test: its rules of the example are the rules of every document)

KIND_FILE = os.path.join(LIB, "kinds", "qargi-paths.json")
ORIGIN = "https://user:s3cret@git.example.org/example/demo.git"


def git(*args, cwd=None):
    subprocess.run(["git"] + list(args), cwd=cwd, check=True, capture_output=True)


class Scratch(unittest.TestCase):
    """A scratch QARGI_HOME (no QARGI_CONF or QARGI_STATE), a home, a TMPDIR and a repository with an https origin."""

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="paths.")
        self.addCleanup(shutil.rmtree, self.t, True)
        self.q, self.home, self.tmp, self.repo = (os.path.join(self.t, n) for n in ("q", "home", "tmp", "repo"))
        for d in (self.home, self.tmp, os.path.join(self.q, "config", "projects")):
            os.makedirs(d)
        git("init", "-q", self.repo)
        git("remote", "add", "origin", ORIGIN, cwd=self.repo)
        self.env = {k: v for k, v in os.environ.items() if k not in ("QARGI_CONF", "QARGI_STATE")}
        self.env.update(QARGI_HOME=self.q, HOME=self.home, TMPDIR=self.tmp, XDG_CONFIG_HOME=os.path.join(self.home, ".config"))
        self.answers = {"repo": {"path": self.repo}, "models": {"provider": {"local": "claude-code", "cloud": "claude-platform"},
                                                                 "extra_runtimes": {"local": ["codex"]}}}
        self.store()

    def store(self, answers=None):
        with open(os.path.join(self.q, "config", "projects", "demo.json"), "w") as f:
            json.dump(answers or self.answers, f)

    def seat(self, assignment=True, mirror=True):
        """Seat the project: the marker in its answers, the assignment (naming its clone and the mirror) and the projection directory."""
        a, p = os.path.join(self.t, "seat", "assignments"), os.path.join(self.t, "seat", "projections")
        os.makedirs(a)
        os.makedirs(p)
        self.clone, self.mirror = os.path.join(self.t, "clone"), os.path.join(self.t, "seat", "mirrors", "demo.git")
        git("init", "-q", self.clone)
        if assignment:
            rec = {"schema": "qargi.assignment/1", "project": "demo", "role_name": "demo-lead", "seat_role": "lead", "kind": "init", "epoch": 1,
                   "clone": self.clone, "state_root": os.path.join(self.q, "state")}
            if mirror:
                rec["mirror"] = self.mirror
            with open(os.path.join(a, "demo.json"), "w") as f:
                json.dump(rec, f)
        answers = json.loads(json.dumps(self.answers))
        answers["marshal"] = {"seat": {"mode": "managed", "assignment_dir": a, "projection_dir": p}}
        self.store(answers)
        return a, p

    def run_bin(self, *args, cwd=None, env=None):
        r = subprocess.run([BIN] + list(args), cwd=cwd or self.t, env=env or self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr

    def doc(self, *args, cwd=None, env=None):
        rc, out, err = self.run_bin("paths", "--json", *args, cwd=cwd, env=env)
        self.assertEqual(rc, 0, err)
        self.assertEqual(J.validate(KIND_FILE, out), [], "the document validates against the kind")
        d = json.loads(out)
        self.assertEqual(K.Example.check_rules(None, d), [], "the rules of the kind that a validator cannot say")
        return d

    def tree(self, top):
        out = set()
        for d, dirs, files in os.walk(top):
            out.update(os.path.join(d, n) for n in dirs + files)
        return out


class Forms(Scratch):
    def test_without_project_there_is_no_repository_work_tree_seat_or_network(self):
        d = self.doc()
        self.assertEqual((d["project"], d["seated"], d["network"], d["dev_run"]), (None, False, [], False))
        roots = {r["name"]: (r["path"], r["source"]) for r in d["roots"]}
        self.assertEqual(roots["REPO"][0], None)
        self.assertEqual(roots["WORK"][0], None)
        self.assertEqual(roots["QARGI_HOME"], (self.q, "environment"))
        self.assertEqual(roots["TMP"], (self.tmp, "environment"))
        roles = {p["role"] for p in d["paths"]}
        self.assertFalse(roles & {"repository", "repository-exclude", "work-tree", "work-skills", "work-agents", "runtime-memory", "project-answers"} | set(D.SEAT_ROLES) & roles)
        self.assertEqual([f["id"] for f in d["forbidden"]], [i for i, _ in D.QUALIFICATION])

    def test_a_project_without_a_seat_has_the_one_https_remote_of_its_origin_read_only_and_without_its_credential(self):
        d = self.doc("--project", "demo")
        self.assertEqual((d["project"], d["seated"]), ("demo", False))
        self.assertEqual(d["network"], [{"purpose": "remote", "host": "git.example.org", "port": 443, "protocol": "https", "access": "read",
                                         "repository": "example/demo", "address": "https://git.example.org/example/demo.git",
                                         "origin": "origin-fetch-url", "credential": "none"}])
        self.assertNotIn("s3cret", json.dumps(d), "the credential in the origin's address is never printed")
        self.assertFalse({p["role"] for p in d["paths"]} & set(D.SEAT_ROLES))
        by = {p["role"]: p for p in d["paths"]}
        self.assertEqual((by["repository"]["path"], by["repository"]["root"], by["repository"]["rel"]), (self.repo, "REPO", ""))
        self.assertEqual(by["repository-exclude"]["path"], os.path.join(os.path.realpath(self.repo), ".git", "info", "exclude"))
        self.assertEqual(by["project-answers"]["path"], os.path.join(self.q, "config", "projects", "demo.json"))

    def test_an_origin_that_is_no_https_address_has_no_network_entry(self):
        for url in ("git@git.example.org:example/demo.git", "ssh://git.example.org/example/demo.git", "http://git.example.org/example/demo.git", "/srv/repos/demo.git"):
            with self.subTest(url=url):
                git("remote", "set-url", "origin", url, cwd=self.repo)
                self.assertEqual(self.doc("--project", "demo")["network"], [])
        git("remote", "remove", "origin", cwd=self.repo)
        self.assertEqual(self.doc("--project", "demo")["network"], [], "no origin, no remote")

    def test_the_address_is_parsed_into_host_port_and_repository(self):
        self.assertEqual(D.remote_of("https://git.example.org:8443/group/sub/demo")["port"], 8443)
        self.assertEqual(D.remote_of("https://git.example.org:8443/group/sub/demo")["repository"], "group/sub/demo")
        self.assertEqual(D.remote_of("https://tok@git.example.org/a/b.git/")["address"], "https://git.example.org/a/b.git")
        for bad in ("https://git.example.org", "https://[::1]/a/b", "https://git.example.org:99999/a/b", "https://-bad-/a/b"):
            with self.subTest(url=bad):
                self.assertIsNone(D.remote_of(bad))

    def test_a_seated_project_has_the_seats_entries_fetches_from_the_mirror_and_contacts_no_network(self):
        a, p = self.seat()
        d = self.doc("--project", "demo")
        self.assertIs(d["seated"], True)
        self.assertEqual(d["network"], [])
        by = {}
        for e in d["paths"]:
            by.setdefault(e["role"], []).append(e)
        self.assertEqual([(e["path"], e["access"], e["source"], e["must_exist"]) for e in by["assignment-directory"]], [(a, "read", "answers", True)])
        self.assertEqual([(e["path"], e["access"], e["source"], e["must_exist"]) for e in by["projection-directory"]], [(p, "read", "answers", True)])
        self.assertEqual([(e["path"], e["access"], e["source"], e["type"]) for e in by["mirror"]], [(self.mirror, "read", "assignment", "dir")])
        self.assertEqual([(e["path"], e["access"], e["within"]) for e in by["spool"]], [(os.path.join(self.q, "state", "spool"), "write", "state")])
        self.assertEqual([e["path"] for e in by["repository"]], [self.clone], "in a managed lead the repository is the clone the assignment names")
        self.assertEqual({r["name"]: r["path"] for r in d["roots"]}["REPO"], self.clone)
        self.assertIn("marshal.seat", by["project-answers"][0]["note"])

    def test_an_invalid_marker_or_an_assignment_without_its_mirror_is_refused_and_never_read_as_unseated(self):
        for seat in ("managed", {"mode": "other", "assignment_dir": "/a", "projection_dir": "/p"}, {"mode": "managed", "assignment_dir": "relative/a", "projection_dir": "/p"},
                     {"mode": "managed", "projection_dir": "/p"}):
            with self.subTest(seat=seat):
                answers = json.loads(json.dumps(self.answers))
                answers["marshal"] = {"seat": seat}
                self.store(answers)
                rc, out, err = self.run_bin("paths", "--json", "--project", "demo")
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn("seat marker marshal.seat of project demo is invalid", err)
        for assignment, mirror in ((False, True), (True, False)):
            with self.subTest(assignment=assignment, mirror=mirror):
                shutil.rmtree(os.path.join(self.t, "seat"), True)
                shutil.rmtree(os.path.join(self.t, "clone"), True)
                self.seat(assignment, mirror)
                rc, out, err = self.run_bin("paths", "--json", "--project", "demo")
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn("names no mirror", err)

    def test_a_project_that_is_not_stored_and_a_bad_argument_are_usage_errors(self):
        self.assertEqual(self.run_bin("paths", "--json", "--project", "nosuch")[:2], (2, ""))
        self.assertEqual(self.run_bin("paths", "--json", "--project", "../demo")[:2], (2, ""))
        self.assertEqual(self.run_bin("paths", "--bogus")[:2], (2, ""))
        self.assertEqual(self.run_bin("paths", "--project")[:2], (2, ""))

    def test_the_runtimes_of_the_project_place_the_links_of_the_work_tree_and_the_memory_link(self):
        wt = os.path.join(self.t, "wt")
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "init", cwd=self.repo)
        git("worktree", "add", "-q", wt, cwd=self.repo)
        d = self.doc("--project", "demo", cwd=wt)
        work = os.path.realpath(wt)
        self.assertEqual({r["name"]: r["path"] for r in d["roots"]}["WORK"], work)
        got = sorted((p["role"], p["runtime"], p["rel"]) for p in d["paths"] if p["root"] == "WORK" and "runtime" in p)
        self.assertEqual(got, [("work-agents", "claude-code", ".claude/agents"), ("work-skills", "claude-code", ".claude/skills"), ("work-skills", "codex", ".agents/skills")])
        tree = [p for p in d["paths"] if p["role"] == "work-tree"]
        self.assertEqual([(p["path"], p["access"], p["rel"]) for p in tree], [(work, "write", "")])
        mem = [p for p in d["paths"] if p["role"] == "runtime-memory"]
        key = "".join(c if c.isalnum() else "-" for c in work)
        self.assertEqual([(p["path"], p["runtime"], p["root"]) for p in mem], [(os.path.join(self.home, ".claude", "projects", key, "memory"), "claude-code", "SYSTEM")])
        self.assertEqual(mem[0]["writers"], ["project link", "project unlink"])
        # outside the work tree the work tree is the repository, and it has no entry of its own
        d = self.doc("--project", "demo")
        self.assertEqual({r["name"]: r["path"] for r in d["roots"]}["WORK"], self.repo)
        self.assertFalse([p for p in d["paths"] if p["role"] == "work-tree"])

    def test_a_state_moved_by_QARGI_STATE_is_stated_against_system_and_its_children_stay_within_it(self):
        env = dict(self.env, QARGI_STATE=os.path.join(self.t, "elsewhere", "state"))
        d = self.doc(env=env)
        state = [p for p in d["paths"] if p["role"] == "state"][0]
        self.assertEqual((state["root"], state["source"], state["within"], state["path"]), ("SYSTEM", "environment", None, os.path.join(self.t, "elsewhere", "state")))
        plans = [p for p in d["paths"] if p["role"] == "plans"][0]
        self.assertEqual((plans["root"], plans["within"]), ("SYSTEM", "state"))

    def test_the_programs_are_the_bootstrap_tools_and_the_optional_ones_and_a_fixed_one_resolves_among_its_candidates(self):
        d = self.doc()
        names = {(p["name"], p["resolution"]) for p in d["programs"]}
        self.assertTrue({("bash", "path-search"), ("git", "path-search"), ("git", "fixed"), ("jq", "path-search"), ("python3", "path-search"),
                         ("ssh-keygen", "path-search"), ("ssh-keygen", "fixed"), ("flock", "path-search"), ("timeout", "path-search"),
                         ("gitleaks", "path-search")} <= names)
        for p in d["programs"]:
            if p["resolution"] == "fixed" and p["path"] is not None:
                self.assertIn(p["path"], p["candidates"])
            if p["resolution"] == "path-search" and p["name"] not in ("bwrap",):
                self.assertEqual(p["path"], shutil.which(p["name"], path=self.env["PATH"]) and os.path.normpath(shutil.which(p["name"], path=self.env["PATH"])))

    def test_the_forbidden_list_names_the_places_of_this_machine(self):
        d = self.doc()
        by = {f["id"]: f for f in d["forbidden"]}
        self.assertEqual(by["authority-store"]["paths"], [self.q + "-authority"], "lead-seat R7: QARGI_HOME with the suffix -authority")
        self.assertEqual(by["credentials-directory"]["paths"], [os.path.join(self.q, "config", "credentials")])
        self.assertEqual({f["id"]: f["qualification"] for f in d["forbidden"]}, dict(D.QUALIFICATION))
        self.assertIn("SSH_AUTH_SOCK", by["agent-sockets"]["env"])
        self.assertIn("GH_TOKEN", by["hosting-login"]["env"])
        env = {k: v for k, v in self.env.items() if k != "QARGI_HOME"}
        env.update(QARGI_CONF=os.path.join(self.t, "c"), QARGI_STATE=os.path.join(self.t, "s"))
        auth = {f["id"]: f for f in self.doc(env=env)["forbidden"]}["authority-store"]
        self.assertEqual(auth["paths"], [], "R7 case 4: no default")
        self.assertIn("set QARGI_AUTH", auth["unresolved"], "a place that cannot be resolved says what to set")
        env["QARGI_AUTH"] = os.path.join(self.t, "auth")
        auth = {f["id"]: f for f in self.doc(env=env)["forbidden"]}["authority-store"]
        self.assertEqual((auth["paths"], auth["unresolved"]), ([os.path.join(self.t, "auth")], None))

    def test_what_cannot_be_resolved_is_named_with_what_to_set(self):
        """unresolved: null when every place of the id resolved, else one line naming what to set; doctor --managed fails the id on it."""
        by = {f["id"]: f for f in self.doc("--project", "demo")["forbidden"]}
        self.assertEqual({i: f["unresolved"] for i, f in by.items()}, {i: None for i, _ in D.QUALIFICATION}, "a project with its repository: all resolved")
        by = {f["id"]: f for f in self.doc()["forbidden"]}
        for fid in ("broker-key-agent", "trusted-signing-keys"):
            self.assertIn("give --project PROJECT", by[fid]["unresolved"] or "", "without a project the repository's trust set is unknown")
        self.assertEqual([i for i, f in by.items() if f["unresolved"]], ["broker-key-agent", "trusted-signing-keys"])
        answers = json.loads(json.dumps(self.answers))
        del answers["repo"]
        self.store(answers)
        by = {f["id"]: f for f in self.doc("--project", "demo")["forbidden"]}
        self.assertIn("set repo.path", by["broker-key-agent"]["unresolved"] or "")
        self.store()
        a, p = self.seat()
        by = {f["id"]: f for f in self.doc("--project", "demo")["forbidden"]}
        self.assertIn("the seat's projection %s cannot be read" % os.path.join(p, "demo", "projection.json"), by["broker-key-agent"]["unresolved"] or "")
        os.makedirs(os.path.join(p, "demo"))
        with open(os.path.join(p, "demo", "projection.json"), "w") as f:
            json.dump({"signers_line": 'qargi-broker namespaces="qargi-handoff" ssh-ed25519 AAAA'}, f)
        by = {f["id"]: f for f in self.doc("--project", "demo")["forbidden"]}
        self.assertEqual(by["broker-key-agent"]["unresolved"], None, "a readable signers line resolves it")
        env = dict(self.env, HOME="relative")
        by = {f["id"]: f for f in self.doc("--project", "demo", env=dict(env, XDG_CONFIG_HOME="relative"))["forbidden"]}
        for fid in ("owner-keys", "agent-sockets", "push-credentials", "hosting-login", "cloud-keys", "trusted-signing-keys"):
            self.assertIn("set HOME", by[fid]["unresolved"] or "", fid)
            self.assertFalse([p for p in by[fid]["paths"] if not p.startswith("/")], fid)
        rc, out, err = self.run_bin("paths")
        self.assertEqual(rc, 0, err)
        self.assertIn("      unresolved: no project is named", out)


class TheTable(Scratch):
    def test_the_paths_qargis_verbs_make_in_a_scratch_home_lie_at_or_below_an_entry(self):
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "init", cwd=self.repo)
        for argv in (["instances", "list"], ["agent", "list", "--project", "demo"], ["local", "list"], ["marshal", "status", "--project", "demo", "--no-fetch"],
                     ["noticed", "list", "--project", "demo"], ["feature", "list", "--project", "demo"]):
            self.run_bin(*argv, cwd=self.repo)
        made = self.tree(self.q)
        self.assertIn(os.path.join(self.q, "config", "instances.json"), made, "the verbs made the setup files")
        d = self.doc("--project", "demo", cwd=self.repo)
        entries = [p["path"] for p in d["paths"]]
        for path in sorted(made):
            if any(e.startswith(path.rstrip("/") + "/") for e in entries):
                continue                                   # a directory above an entry (the configuration, bound file by file)
            with self.subTest(path=os.path.relpath(path, self.q)):
                self.assertTrue(any(D.below(path, e) for e in entries), "%s is made by a verb and lies below no entry" % path)
        for p in d["paths"]:
            if p["must_exist"] and p["root"] == "QARGI_HOME" and p["role"] not in ("owner-signers",):
                with self.subTest(must_exist=p["role"]):
                    self.assertTrue(os.path.exists(p["path"]), "%s must exist and the setup made it" % p["path"])

    def test_the_entries_are_where_the_code_puts_them(self):
        import guard as G
        import paths as PA
        d = self.doc("--project", "demo")
        by = {p["role"]: p["path"] for p in d["paths"]}
        state, conf = os.path.join(self.q, "state"), os.path.join(self.q, "config")
        env = os.environ.copy()
        try:
            os.environ.clear()
            os.environ.update(self.env)
            self.assertEqual((os.path.join(PA.conf(), "instances.json"), os.path.join(PA.state(), "sessions.json")), (by["instances"], by["sessions"]))
            # the directories of the state the guard protects are entries of the document
            for name in ("render", "render-gate", "providers", "features", "handoff", "busy", "runs", "scrub_ok", "history", "suite-logs", "suite-queue",
                         "finish-intent", "apply", "capabilities", "research", "packs", "media", "grants", "artifacts", "plans", "marshal"):
                with self.subTest(state=name):
                    self.assertIn(os.path.join(state, name), set(by.values()) | {p["path"] for p in d["paths"]})
                    self.assertIn(os.path.realpath(os.path.join(state, name)), G.state_sub(name))
            self.assertEqual({os.path.join(state, n) for n in (G.JOURNAL, G.JOURNAL + ".lock", G.REGISTRY, G.REGISTRY + ".lock")} - {p["path"] for p in d["paths"]},
                             {os.path.join(state, G.JOURNAL + ".lock")}, "the journal, the registry and its lock are entries; the journal's lock is within the state")
        finally:
            os.environ.clear()
            os.environ.update(env)
        # lib/lib.sh resolves the setup files to the same places
        script = 'source "%s/lib.sh"; printf "%%s\\n" "$REG" "$TRK" "$MEMBERS_FILE"' % LIB
        r = subprocess.run(["bash", "-c", script], env=dict(self.env, DA_NOSETUP="1"), capture_output=True, text=True)
        self.assertEqual(r.stdout.split(), [by["instances"], by["sessions"], by["members"]], r.stderr)
        self.assertEqual(by["check-records"], os.path.join(state, "check-records"))
        self.assertEqual(by["check-record-profiles"], os.path.join(conf, "check-record", "profiles"))

    def test_a_document_that_does_not_validate_is_a_defect_with_its_findings(self):
        doc = self.doc()
        doc["paths"][0]["role"] = "no-such-role"
        err = io.StringIO()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(D, "document", return_value=doc), contextlib.redirect_stderr(err):
            self.assertEqual(D.main(["--json"]), 70)
        self.assertRegex(err.getvalue(), r"defect: the document does not validate.*\n  enum-unknown \$\.paths\[0\]\.role: \S")

    def test_the_verb_writes_nothing(self):
        self.seat()
        before = self.tree(self.t)
        self.doc("--project", "demo")
        self.doc()
        self.assertEqual(self.run_bin("paths", "--project", "demo")[0], 0)
        self.assertEqual(self.tree(self.t), before)
        self.assertFalse(os.path.exists(os.path.join(self.q, "state")), "no setup ran: the state was not made")

    def test_nothing_below_the_credentials_directory_and_the_configuration_read_only_file_by_file(self):
        os.makedirs(os.path.join(self.q, "config", "credentials"))
        os.makedirs(os.path.join(self.q, "state", "credentials"))
        with open(os.path.join(self.q, "state", "credentials", "grantee_lead_ed25519"), "w"):
            pass
        d = self.doc("--project", "demo")
        conf = os.path.join(self.q, "config")
        self.assertFalse([p for p in d["paths"] if D.below(p["path"], os.path.join(conf, "credentials"))])
        self.assertFalse([p for p in d["paths"] if p["path"] == conf])
        self.assertEqual({p["access"] for p in d["paths"] if D.below(p["path"], conf)}, {"read"})
        keys = [p for p in d["paths"] if p["role"] == "grantee-key"]
        self.assertEqual([(p["rel"], p["access"], p["within"]) for p in keys], [("state/credentials/grantee_lead_ed25519", "read-0600", "state")])


class Writers(unittest.TestCase):
    def verbs(self):
        out = {}
        for area, spec in C.COMMANDS.items():
            vs = spec.get("verbs")
            if isinstance(vs, dict):
                out.update({"%s %s" % (area, v): vd["opts"] for v, vd in vs.items()})
            else:
                out[area] = spec.get("opts", [])
        return out

    def test_every_verb_of_the_table_is_a_verb_and_writes_roles_of_the_kind(self):
        verbs = self.verbs()
        roles = set(K.defs()["path"]["properties"]["role"]["enum"])
        for v, rs in D.OWNER_WRITES.items():
            with self.subTest(verb=v):
                self.assertIn(v, verbs)
                self.assertTrue(set(rs) <= roles, set(rs) - roles)
        for v in D.NOT_WRITERS:
            with self.subTest(verb=v):
                self.assertIn(v, verbs)

    def test_every_gated_verb_is_a_writer_or_named_as_one_that_writes_no_entry_and_never_both(self):
        gated = {v for v, opts in self.verbs().items() if any(o["flag"] == "--approved" for o in opts)}
        self.assertEqual(gated - set(D.OWNER_WRITES) - set(D.NOT_WRITERS), set(), "a gated verb that the table does not place")
        self.assertEqual(set(D.OWNER_WRITES) & set(D.NOT_WRITERS), set())
        self.assertEqual(set(D.NOT_WRITERS) - gated, set(), "the verbs that write no entry are named only when they are gated")

    def test_no_writer_is_a_verb_a_coordinator_may_run_because_it_only_reads(self):
        for v in D.OWNER_WRITES:
            area, _, verb = v.partition(" ")
            key = (area, verb)
            with self.subTest(verb=v):
                self.assertFalse(key in C.ACTOR_VERBS and key not in C.ACTOR_SUBVERBS, "%s is open to a coordinator as a verb that only reads" % v)

    def test_each_entry_carries_the_writers_of_its_role(self):
        doc = D.document(D.context(None))
        for p in doc["paths"]:
            with self.subTest(role=p["role"]):
                self.assertEqual(p["writers"], sorted(v for v, rs in D.OWNER_WRITES.items() if p["role"] in rs))
        self.assertIn("upgrade", {p["role"]: p["writers"] for p in doc["paths"]}["install-record"])


class Text(Scratch):
    def test_the_text_form_lists_the_same_data(self):
        self.seat()
        rc, out, err = self.run_bin("paths", "--project", "demo")
        self.assertEqual(rc, 0, err)
        d = self.doc("--project", "demo")
        self.assertIn("project demo, seated", out)
        for p in d["paths"]:
            with self.subTest(role=p["role"], path=p["path"]):
                self.assertIn("  %s" % p["path"], out)
                self.assertIn(p["role"], out)
        for r in d["roots"]:
            self.assertIn(r["name"], out)
        for p in d["programs"]:
            self.assertIn(p["name"], out)
        for f in d["forbidden"]:
            self.assertIn(f["id"], out)
            for path in f["paths"]:
                self.assertIn("path " + path, out)
        self.assertIn("network\n  none", out)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""The checks of a project (lib/gated_answers.py CHECK_ANSWERS): test_command, gates and release.test_command, what a pass of the whole suite means.

  changed    any other value is a change, stricter or not; null, "", [] and {} count as none; the other release answers are not among them
  set        qargi project set and unset of one, or of release as a whole, is refused with the plan of the three rows and the token as the last line of standard
             output (check-answer-unapproved, nothing stored), a first value included; it applies with that token and the owner's words, and the audit lines
             project:set and project:checks-changed hold the words; a wrong token, another value, missing words and a stored value changed meanwhile are refused; the
             same value again, an empty one where none is stored and the other answers are plain; a member run is refused (member-lead-verb, exit 2)
  whole      project init --force stores them only as they are; a first init, new and attach store them under the approval of the set-up; attach --force shows
             the change in its plan, and its token covers it; none of these in a member run
The two imports are in tests/test_transfer.py and tests/test_lead_state.sh. Offline. Run: python3 tests/test_check_answers.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, json, os, subprocess, sys, unittest, unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [os.path.join(ROOT, "lib"), HERE]
import gated_answers as G  # noqa: E402
import task_check  # noqa: E402
import test_push_answers as P  # noqa: E402

PATHS = ["test_command", "gates", "release.test_command", "task_check"]
GATE = [{"name": "lint", "command": "make lint", "tier": "feature"}]
WORDS = "yes, run make check from now on"


def kinds(new, old):
    return [k for _, _, _, k in G.check_changed(new, old)]


class Changed(unittest.TestCase):
    def test_the_four_answers(self):
        self.assertEqual(list(G.CHECK_ANSWERS), PATHS)
        same = ["unchanged"] * 4
        a = {"test_command": "make check", "gates": GATE, "release": {"test_command": ["make", "all"]}, "task_check": {"sandbox": "own"}}
        self.assertEqual(kinds(a, a), same)
        self.assertEqual(kinds(a, None), ["changed"] * 4)
        self.assertEqual(kinds({}, a), ["changed"] * 4)
        for none in (None, "", [], {}):
            self.assertEqual(kinds({"test_command": none, "gates": none, "release": {"test_command": none}}, None), same, none)
        self.assertEqual(kinds({"release": None}, None), same)
        self.assertEqual(kinds(dict(a, release=dict(a["release"], tag_sign=True), lint_command="x", ci={"not_gates": ["b"]}), a), same)
        self.assertEqual(kinds(dict(a, gates=GATE * 2), a), ["unchanged", "changed", "unchanged", "unchanged"])          # one more gate is a change too

    def test_a_file_that_cannot_be_read_exits_2(self):
        for args in ([], ["/nonexistent"], ["a", "b", "c"]):
            self.assertEqual(G.main(["check-changed", *args]), 2, args)


class Verbs(unittest.TestCase):
    """The verbs on the scratch configuration of tests/test_push_answers.py."""
    q, write, stored, raw, put, audit, token = P.Verbs.q, staticmethod(P.Verbs.write), P.Verbs.stored, P.Verbs.raw, P.Verbs.put, P.Verbs.audit, P.Verbs.token
    tool, repo = P.Verbs.tool, P.Verbs.repo

    def setUp(self):
        P.Verbs.setUp(self)
        self.put(test_command="make check", gates=[], release={"tag_sign": False})

    def refused(self, verb, path, *args):
        before, lines = self.raw(), len(self.audit())
        r = self.q("project", verb, "demo", path, *args)
        self.assertEqual(r.returncode, 1, (path, args, r.stdout, r.stderr))
        self.assertTrue(r.stderr.startswith("qargi: check-answer-unapproved: %s would change the checks of demo (" % path), r.stderr)
        out = r.stdout.splitlines()
        self.assertEqual(out[0], "plan: project %s demo %s changes the checks of demo (what a whole-suite run of a feature or a release runs, and the sandbox of the task check):" % (verb, path))
        self.assertEqual([line.split(":")[0] for line in out[1:5]], ["  " + p for p in PATHS])
        if path.startswith("task_check"):
            self.assertTrue(out[5].startswith("  the sandbox profile "), r.stdout)
        else:
            self.assertEqual(out[5:-1], [])
        self.assertTrue(P.TOKEN_RE.match(out[-1]), r.stdout)
        self.assertEqual((self.raw(), len(self.audit())), (before, lines))
        return r

    def test_a_change_takes_the_token_and_the_words(self):
        r = self.refused("set", "test_command", "make fast")
        self.assertEqual(r.stdout.splitlines()[1:5], ['  test_command: "make check" -> "make fast"', "  gates: null (unchanged)", "  release.test_command: null (unchanged)", "  task_check: null (unchanged)"])
        t = self.token(r)
        for args in (("--plan", t), ("--approved", WORDS), ("--plan", "0" * 12, "--approved", WORDS), ("--plan", "", "--approved", WORDS)):
            self.assertIn("does not cover this change", self.refused("set", "test_command", "make fast", *args).stderr)
        self.refused("set", "test_command", "false", "--plan", t, "--approved", WORDS)                  # another value
        self.put(gates=GATE)                                                                          # what the plan showed changed meanwhile
        self.refused("set", "test_command", "make fast", "--plan", t, "--approved", WORDS)
        self.put(gates=[])
        r = self.q("project", "set", "demo", "test_command", "make fast", "--plan", t, "--approved", WORDS)
        self.assertEqual((r.returncode, self.stored()["test_command"]), (0, "make fast"), r.stderr)
        self.assertIn('checks of demo: changed with the owner\'s words (test_command "make check" -> "make fast"); audit line project:checks-changed', r.stdout)
        a, b = self.audit()[-2:]
        self.assertEqual((a["verb"], a["approved"], b["verb"], b["approved"]), ("project:set", WORDS, "project:checks-changed", WORDS))
        self.assertEqual(b["detail"], 'demo test_command (test_command "make check" -> "make fast")')

    def test_every_set_and_unset_that_changes_one(self):
        rel = {"tag_sign": False, "test_command": "make all"}
        for stored, verb, path, *args in (({}, "set", "gates", json.dumps(GATE)), ({"gates": GATE}, "set", "gates", "[]"), ({"gates": GATE}, "unset", "gates"),
                                          ({}, "unset", "test_command"), ({}, "set", "test_command", '["make", "all"]'),
                                          ({"test_command": ""}, "set", "test_command", "make check"),                                       # a first value is asked too
                                          ({}, "set", "release.test_command", "make all"), ({}, "set", "release", json.dumps(rel)),
                                          ({"release": rel}, "set", "release", '{"tag_sign": false}'), ({"release": rel}, "unset", "release"),
                                          ({"release": rel}, "unset", "release.test_command")):
            self.put(test_command="make check", gates=[], release={"tag_sign": False})
            self.put(**stored)
            before = self.raw()
            r = self.q("project", verb, "demo", path, *args)
            if r.returncode == 1 and "check-answer-unapproved" not in r.stderr:                         # no value the answer may have: refused before, nothing changed
                self.assertEqual((path, self.raw()), ("test_command", before), r.stderr)
                continue
            r = self.refused(verb, path, *args)
            r = self.q("project", verb, "demo", path, *args, "--plan", self.token(r), "--approved", WORDS)
            self.assertEqual(r.returncode, 0, (verb, path, args, r.stderr))
            self.assertNotEqual(self.raw(), before)
            self.assertEqual(self.audit()[-1]["verb"], "project:checks-changed")

    def test_what_changes_none_is_plain(self):
        lines = len(self.audit())
        for args in (("set", "demo", "test_command", "make check"), ("set", "demo", "gates", "[]"), ("unset", "demo", "gates"), ("set", "demo", "release.after_steps", '["publish"]'),
                     ("set", "demo", "release", '{"after_steps": ["publish"]}'), ("unset", "demo", "release"), ("set", "demo", "lint_command", "make lint")):
            r = self.q("project", *args)
            self.assertEqual((r.returncode, r.stderr), (0, ""), args)
            self.assertNotIn("checks of demo", r.stdout)
        self.assertEqual({a["verb"] for a in self.audit()[lines:]}, {"project:set", "project:unset"})
        self.assertEqual(self.q("project", "set", "demo", "lint_command", "x", "--plan", "0" * 12, "--approved", "x").returncode, 2)

    def profile(self, name, **more):
        """A sandbox profile file of the configuration; its sha256."""
        doc = dict({"binds": [], "env": {"pass": [], "set": []}, "id": name, "network": "loopback", "schema": "check-record-sandbox/1", "unshare": ["ipc", "net", "pid"]}, **more)
        data = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
        os.makedirs(os.path.join(self.t, "c", "check-record", "profiles"), exist_ok=True)
        with open(os.path.join(self.t, "c", "check-record", "profiles", name + ".json"), "wb") as f:
            f.write(data)
        return hashlib.sha256(data).hexdigest()

    def approve(self, verb, path, *args):
        r = self.q("project", verb, "demo", path, *args, "--plan", self.token(self.refused(verb, path, *args)), "--approved", WORDS)
        self.assertEqual((r.returncode, self.audit()[-1]["verb"], self.audit()[-1]["approved"]), (0, "project:checks-changed", WORDS), r.stderr)

    def test_the_plan_shows_what_the_sandbox_profile_gives(self):
        shown = lambda *a: self.refused(*a).stdout.splitlines()[5:-1]
        path = os.path.join(self.t, "c", "check-record", "profiles", "own.json")
        self.profile("own", binds=[{"mode": "overlay", "path": "/srv/cache"}, {"mode": "ro", "path": "/srv/" + "d" * 400}], expose=["/run/tool"], terminal="private",
                     env={"pass": ["LANG"], "set": [{"name": "A", "value": 'x"  terminal: none'}, {"name": "LONG", "value": "v" * 4096}]})
        self.assertEqual(shown("set", "task_check.sandbox", "own"), [
            "  the sandbox profile own (%s) gives a check, beside the programs of the system:" % path,
            "    folder, writable, and what is written is thrown away: /srv/cache",
            "    folder, read-only: /srv/%s... (cut, 405 characters; the file has the whole)" % ("d" * 295),
            "    path under a hidden directory, read-only: /run/tool",
            '    variable: A="x\\"  terminal: none"',
            '    variable: LONG="%s... (cut, 4098 characters; the file has the whole)' % ("v" * 299),
            "    variable: LANG, as it is in your environment",
            "    terminal: pseudo-terminals of its own",
            "    namespaces of its own: ipc, net, pid"])
        plain = ["    folder: none", "    variable: none", "    terminal: none", "    namespaces of its own: ipc, net, pid"]
        self.profile("own")
        self.assertEqual(shown("set", "task_check", '{"sandbox": "own"}')[1:], plain)
        self.put(task_check={"sandbox": "default"})
        self.assertEqual(shown("unset", "task_check"), ["  the sandbox profile terminal (built into qargi) gives a check, beside the programs of the system:", *plain[:2],
                                                        "    terminal: pseudo-terminals of its own", plain[3]])

    def test_what_is_shown_is_the_content_of_the_token(self):
        value = {"sandbox": "own", "sandbox_sha256": self.profile("own")}
        with unittest.mock.patch.dict(os.environ, {"QARGI_CONF": os.path.join(self.t, "c")}):
            self.assertIn("  folder: none", G.sandbox_lines(value))
            self.profile("own", binds=[{"mode": "ro", "path": "/srv"}])
            with self.assertRaisesRegex(task_check.NoVerdict, "is not the one the owner approved"):
                G.sandbox_lines(value)
        self.assertEqual(G._cut("a\x1b[2Jb\n\u202e"), "a?[2Jb??")

    def test_the_token_is_bound_to_the_content_of_the_profile(self):
        self.profile("own")
        t = self.token(self.refused("set", "task_check.sandbox", "own"))
        self.profile("own", binds=[{"mode": "ro", "path": "/srv"}])
        r = self.refused("set", "task_check.sandbox", "own", "--plan", t, "--approved", WORDS)
        self.assertIn("    folder, read-only: /srv", r.stdout)
        self.assertIn("does not cover this change", r.stderr)

    def test_the_sandbox_of_the_task_check(self):
        said = lambda: self.stored().get("task_check")
        sha = self.profile("own")
        self.approve("set", "task_check.sandbox", "own")
        self.assertEqual(said(), {"sandbox": "own", "sandbox_sha256": sha})                             # the name and the content
        self.assertEqual(self.q("project", "set", "demo", "task_check.sandbox", "own").returncode, 0)
        new = self.profile("own", unshare=["net", "pid"])                                               # the same name with other content
        r = self.refused("set", "task_check.sandbox", "own")
        self.assertIn(new, r.stdout)
        self.approve("set", "task_check", '{"sandbox": "own", "sandbox_sha256": "%s"}' % sha)            # the file is read, not the value given
        self.assertEqual(said(), {"sandbox": "own", "sandbox_sha256": new})
        self.assertEqual(self.q("project", "set", "demo", "task_check.sandbox_sha256", sha).returncode, 0)
        self.assertEqual(said()["sandbox_sha256"], new)
        for args in (("set", "task_check.sandbox", "default"), ("set", "task_check.sandbox", "terminal"), ("unset", "task_check")):
            self.profile("own")
            self.put(task_check={"sandbox": "own", "sandbox_sha256": self.profile("own")})              # unshares as much, and has no terminal
            if args[-1] == "default":
                r = self.q("project", args[0], "demo", *args[1:])                                       # a built-in one that shows no more
                self.assertEqual((r.returncode, said()), (0, {"sandbox": "default"}), r.stderr)
            else:
                self.refused(*args)
        self.put(task_check={"sandbox": "own", "sandbox_sha256": sha})
        self.profile("own", unshare=["net", "pid"])                                                     # not the approved file: nothing to compare with
        self.refused("set", "task_check.sandbox", "default")
        self.put(task_check={"sandbox": "terminal"})
        self.assertEqual(self.q("project", "set", "demo", "task_check.sandbox", "default").returncode, 0)
        self.refused("set", "task_check.sandbox", "terminal")
        self.refused("unset", "task_check.sandbox")
        before = self.raw()
        self.profile("terminal")
        for value in ("none", "nowhere", "../x"):
            self.assertEqual(self.q("project", "set", "demo", "task_check.sandbox", value).returncode, 1, value)
        self.assertEqual(self.q("project", "set", "demo", "task_check.sandbox", "own", env=dict(self.env, QARGI_MEMBER_RUN=self.t)).returncode, 2)
        self.assertEqual(self.raw(), before)

    def test_a_member_run_changes_none(self):
        self.put(release={"test_command": "make all"})
        before = self.raw()
        for verb, path, *args in (("set", "test_command", "make fast"), ("set", "gates", json.dumps(GATE)), ("set", "release.test_command", "true"), ("set", "release", "{}"),
                                  ("unset", "test_command"), ("unset", "gates"), ("unset", "release")):
            for more in ((), ("--plan", "0" * 12, "--approved", WORDS)):
                r = self.q("project", verb, "demo", path, *args, *more, env=self.member)
                self.assertEqual(r.returncode, 2, (verb, path, r.stdout, r.stderr))
                self.assertIn("is not available in a member run", r.stderr)
                self.assertNotIn("plan token:", r.stdout)
                self.assertEqual(self.raw(), before)

    def test_init_force_stores_them_only_as_they_are(self):
        f, doc, before = os.path.join(self.t, "w.json"), self.stored(), self.raw()
        for change in ({"test_command": "true"}, {"gates": GATE}, {"release": {"test_command": "true"}}, {"test_command": None}, {"task_check": {"sandbox": "own", "sandbox_sha256": self.profile("own")}}):
            self.write(f, dict(doc, **change))
            for env in (self.env, self.member):
                r = self.q("project", "init", "demo", "--answers", f, "--force", env=env)
                self.assertNotEqual(r.returncode, 0, change)
                self.assertEqual(self.raw(), before)
            if change["test_command" if "test_command" in change else next(iter(change))] is not None:
                r = self.q("project", "init", "demo", "--answers", f, "--force")
                self.assertIn("qargi: check-answer-unapproved: the answers would change the checks of demo (", r.stderr)
        self.write(f, dict(doc, notes="another"))
        r = self.q("project", "init", "demo", "--answers", f, "--force")
        self.assertEqual((r.returncode, self.stored()["notes"]), (0, "another"), r.stderr)

    def test_the_first_set_up_stores_them_and_a_member_run_does_not(self):
        f = os.path.join(self.t, "w.json")
        for name, env, rc in (("first", self.env, 0), ("memb", self.member, 2)):
            self.write(f, dict(self.template, project=name, test_command="make check", gates=GATE))
            r = self.q("project", "init", name, "--answers", f, env=env)
            self.assertEqual((r.returncode, os.path.exists(os.path.join(self.t, "c", "projects", name + ".json"))), (rc, rc == 0), r.stderr)

    def test_new_and_attach(self):
        qt, repo, there = self.tool(), self.repo("repo"), lambda n: os.path.join(self.t, "c", "projects", n + ".json")

        def plan(args, extra, env=None):
            e = dict(env or self.env, PUSH_TEST_EXTRA=json.dumps(extra))
            r = self.q(*args, env=e, tool=qt)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r, lambda *more: self.q(*args, *more, env=e, tool=qt)
        for n, env, rc in (("fresh", self.env, 0), ("memb", self.member, 2)):
            r, go = plan(("project", "new", n, "--dir", os.path.join(self.t, n), "--url", "https://github.com/example/" + n), {"test_command": "make check"}, env)
            r = go("--plan", self.token(r), "--approved", "go")
            self.assertEqual((r.returncode, os.path.exists(there(n))), (rc, rc == 0), r.stderr)
        attach = ("project", "attach", repo, "--name", "afp", "--url", "https://github.com/example/afp")
        r, go = plan(attach, {"test_command": "make check"}, self.member)
        self.assertEqual((go("--plan", self.token(r), "--approved", "go").returncode, os.path.exists(there("afp"))), (2, False))
        r, go = plan(attach, {"test_command": "make check"})
        self.assertNotIn("this changes the checks", r.stdout)
        r = go("--plan", self.token(r), "--approved", "go")
        self.assertEqual((r.returncode, self.stored(there("afp"))["test_command"]), (0, "make check"), r.stderr)
        r, go = plan(attach + ("--force",), {"test_command": "make all"})
        self.assertIn('this changes the checks of afp, what a whole-suite run runs: test_command "make check" -> "make all"', r.stdout)
        t = self.token(r)
        self.assertEqual(self.stored(there("afp"))["test_command"], "make check")
        doc = self.stored(there("afp"))
        self.write(there("afp"), dict(doc, test_command="make other"))                                 # the plan showed another old value
        self.assertNotEqual(go("--plan", t, "--approved", WORDS).returncode, 0)
        self.assertEqual(self.stored(there("afp"))["test_command"], "make other")
        self.write(there("afp"), doc)
        go("--plan", t)
        self.assertEqual(self.stored(there("afp")), doc)                                               # the token without the words
        r = go("--plan", t, "--approved", WORDS)
        self.assertEqual((r.returncode, self.stored(there("afp"))["test_command"]), (0, "make all"), r.stderr)
        self.assertEqual([(a["verb"], a["approved"]) for a in self.audit()][-1], ("project:checks-changed", WORDS))
        r, go = plan(attach + ("--force",), {"test_command": "make all"})
        self.assertNotIn("this changes the checks", r.stdout)

    def test_a_second_project_on_the_repository(self):
        """Another project with other checks on a repository that a stored one holds is a way round its checks: no whole file stores one, and repo.path takes the token and the words."""
        there, f = lambda n: os.path.join(self.t, "c", "projects", n + ".json"), os.path.join(self.t, "w.json")
        held, wt = self.repo("held"), os.path.join(self.t, "held-wt")
        subprocess.run(["git", "-C", held, "worktree", "add", "-q", "--detach", wt], check=True)
        os.symlink(held, os.path.join(self.t, "held-link"))
        self.write(there("demo"), dict(self.stored(), repo=dict(self.stored()["repo"], path=held)))
        doc = lambda n, path, **more: dict(self.template, project=n, repo=dict(self.template["repo"], path=path), **more)

        def init(n, d, *more):
            self.write(f, d)
            return self.q("project", "init", n, "--answers", f, *more)
        for path in (held, wt, os.path.join(self.t, "held-link")):
            for more in ({"test_command": "true"}, {"test_command": ""}, {"test_command": "make check", "gates": GATE}, {"test_command": "make check", "release": {"test_command": "true"}}):
                r = init("evil", doc("evil", path, **more))
                self.assertEqual((r.returncode, os.path.exists(there("evil"))), (1, False), (path, more, r.stderr))
                self.assertIn("qargi: check-answer-unapproved: evil would hold a repository that is held with other checks (demo ", r.stderr)
        # attach: refused before a plan, and with a token and words
        r = self.q("project", "attach", held, "--name", "afp", "--url", "https://github.com/example/afp", env=dict(self.env, PUSH_TEST_EXTRA=json.dumps({"test_command": "true"})), tool=self.tool())
        self.assertEqual((r.returncode, os.path.exists(there("afp"))), (1, False), r.stdout)
        self.assertIn("other checks (demo test_command \"make check\", here \"true\")", r.stderr)
        # an unrelated project, while the answers of another cannot be read: the file and what to do are named
        self.write(f, doc("evil", self.repo("apart"), test_command="true"))
        with open(there("torn"), "w") as t:
            t.write("{")
        r = self.q("project", "init", "evil", "--answers", f)
        self.assertEqual((r.returncode, os.path.exists(there("evil"))), (1, False), r.stderr)
        self.assertIn("the stored answers of torn cannot be read", r.stderr)
        self.assertIn(there("torn") + ". Correct that file (qargi project validate FILE", r.stderr)
        os.unlink(there("torn"))
        # the same checks are stored; a change of them is asked as ever, and once approved the two differ and other answers and init --force stay plain
        r = init("evil", doc("evil", wt, test_command="make check"))
        self.assertEqual(r.returncode, 0, r.stderr)
        t = self.token(self.q("project", "set", "evil", "test_command", "make fast"))
        self.assertEqual(self.q("project", "set", "evil", "test_command", "make fast", "--plan", t, "--approved", WORDS).returncode, 0)
        self.assertEqual(self.q("project", "set", "evil", "notes", "x").returncode, 0)
        self.assertEqual(self.q("project", "set", "evil", "repo.path", held).returncode, 0)              # the same repository
        self.assertEqual(init("evil", dict(self.stored(there("evil")), notes="y"), "--force").returncode, 0)
        # a project with other checks that is pointed at the repository
        other = self.repo("other")
        self.assertEqual(init("weak", doc("weak", other, test_command="true")).returncode, 0)
        before = open(there("weak"), "rb").read()
        whole = json.dumps(dict(self.stored(there("weak"))["repo"], path=held))
        for path, value in (("repo.path", held), ("repo.path", wt), ("repo", whole)):
            r = self.q("project", "set", "weak", path, value)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("qargi: check-answer-unapproved: %s would bring weak onto a repository that is held with other checks (demo test_command" % path, r.stderr)
            t = self.token(r)
            for args in (("--plan", t), ("--approved", WORDS), ("--plan", "0" * 12, "--approved", WORDS)):
                self.assertEqual(self.q("project", "set", "weak", path, value, *args).returncode, 1, args)
            self.assertEqual(self.q("project", "set", "weak", path, value, "--plan", t, "--approved", WORDS, env=self.member).returncode, 2)
            self.assertEqual(open(there("weak"), "rb").read(), before)
        self.assertNotEqual(init("weak", dict(self.stored(there("weak")), repo=json.loads(whole)), "--force").returncode, 0)
        r = self.q("project", "set", "weak", "repo.path", held, "--plan", self.token(self.q("project", "set", "weak", "repo.path", held)), "--approved", WORDS)
        self.assertEqual((r.returncode, self.stored(there("weak"))["repo"]["path"]), (0, held), r.stderr)
        self.assertEqual((self.audit()[-1]["verb"], self.audit()[-1]["approved"]), ("project:set", WORDS))

    def test_the_catalogue_names_the_code_and_the_verbs(self):
        import refusal
        e = refusal.load(ROOT)["codes"]["check-answer-unapproved"]
        self.assertEqual((e["class"], e["exit"], e["status"], e["fields"]), ("project-rule", 1, "live", {}))
        self.assertEqual({v for site in e["sites"] for v in site["verbs"]}, {"project set", "project unset", "project init", "project new", "project attach"})


if __name__ == "__main__":
    unittest.main()

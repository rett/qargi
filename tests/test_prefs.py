#!/usr/bin/env python3
"""The owner's lasting rules (lib/prefs.py, qargi prefs): the built-in rules, which way each change goes, who stores what (a lead without a terminal and with a
pseudo-terminal of its own, the person at a terminal, a member's run), what an unknown value and an unreadable file read as, and the audit line.
Offline, scratch homes. Run: python3 tests/test_prefs.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, pty, select, shutil, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, LIB)
import prefs as P  # noqa: E402
import procenv  # noqa: E402

# the verb with no process above it: the person's own terminal, also when a session runs this test
OWNER = [sys.executable, "-c", "import sys; sys.path.insert(0, %r); import prefs; prefs.ancestors = lambda pid=None: []; sys.exit(prefs.main(sys.argv[1:]))" % LIB]


def on_a_pty(argv, env, typed="", cwd=None, timeout=60):
    """(exit status, everything shown) of argv on a new pseudo-terminal that is its controlling one; TYPED is sent at each question."""
    pid, fd = pty.fork()
    if pid == 0:
        try:
            if cwd:
                os.chdir(cwd)
            os.execvpe(argv[0], argv, env)
        finally:
            os._exit(127)
    shown, answers, seen, end = b"", list(typed), 0, time.monotonic() + timeout
    while True:
        if time.monotonic() > end:
            os.kill(pid, 9)
            raise AssertionError("no end within %d s: %r" % (timeout, shown))
        if select.select([fd], [], [], 0.2)[0]:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                chunk = b""
            if not chunk:
                break
            shown += chunk
        for mark in (b"[y/N] ", b"keep it: "):
            at = shown.find(mark, seen)
            if at >= 0 and answers:
                seen = at + len(mark)
                os.write(fd, (answers.pop(0) + "\n").encode())
                break
    status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    os.close(fd)
    return status, shown.decode("utf-8", "replace").replace("\r\n", "\n")


class Case(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t)
        self.home = os.path.join(self.t, "q")
        self.repo = os.path.join(self.t, "repo")
        os.makedirs(self.repo)
        os.makedirs(os.path.join(self.home, "config", "projects"))
        with open(os.path.join(self.home, "config", "projects", "demo.json"), "w") as f:
            json.dump({"repo": {"path": self.repo}, "models": {"provider": {"local": "claude-code"}}}, f)
        kept = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(kept)))
        os.environ.update(QARGI_CONF=os.path.join(self.home, "config"), QARGI_STATE=os.path.join(self.home, "state"), QARGI_HOME=self.home)
        self.env = dict(os.environ, TERM="dumb")

    def run_(self, *argv, env=None, cwd=None):
        return subprocess.run([BIN, "prefs"] + list(argv), env=dict(self.env, **(env or {})), cwd=cwd or self.t, stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def ok(self, *argv, **kw):
        r = self.run_(*argv, **kw)
        self.assertEqual(r.returncode, 0, (argv, r.stdout, r.stderr))
        return r.stdout

    def refused(self, *argv, **kw):
        before = self.files()
        r = self.run_(*argv, **kw)
        self.assertEqual(r.returncode, 2, (argv, r.stdout, r.stderr))
        self.assertIn("[prefs-terminal]", r.stderr, argv)
        self.assertEqual(self.files(), before, argv)
        return r.stderr

    def owner(self, *argv, typed=("y",), env=None):
        return on_a_pty(OWNER + list(argv), dict(self.env, **(env or {})), typed)

    def files(self):
        out = {}
        for d, _, names in os.walk(os.path.join(self.home, "config", "preferences")):
            for n in names:
                if n != ".lock":
                    with open(os.path.join(d, n)) as f:
                        out[os.path.relpath(os.path.join(d, n), self.home)] = f.read()
        return out

    def store(self, text, project=None):
        path = P.file_of(project)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))

    def values(self, project=None, **kv):
        self.store({"schema": 1, "values": {k: {"value": v, "since": "2026-01-02T03:04:05Z"} for k, v in kv.items()}}, project)

    def reads(self, key, project=None):
        return P.effective(project)["values"][key][:2]


class BuiltIn(Case):
    def test_with_nothing_stored_the_built_in_rules_hold(self):
        for key, value in (("questions", "choices"), ("wording", "default"), ("autonomy", "act"), ("finish", "auto"), ("upgrade", "auto")):
            self.assertEqual(self.reads(key), (value, "built in"))
        out = self.ok("show")
        self.assertRegex(out, r"finish +auto +built in: .*\[no verb reads it yet\]")
        self.assertRegex(out, r"autonomy +act +built in: ")
        for limit in P.LIMITS:
            self.assertIn(limit, out)
        self.assertEqual(self.files(), {})

    def test_the_keys_that_are_marked_as_read_by_no_verb(self):
        self.assertEqual([k for k, s in P.keys().items() if not s.get("read", True)], ["finish", "upgrade", "always_ask", "ask_paths"])

    def test_every_ordered_key_ends_with_ask_and_starts_with_its_built_in_value(self):
        for k in P.ordered():
            s = P.keys()[k]
            self.assertEqual((s["order"], s["order"][-1]), ([s["default"], "ask"], "ask"))
            self.assertEqual(set(s["order"]), set(s["values"]))


class Direction(unittest.TestCase):
    def d(self, key, old, new):
        return P.direction(key, None if old is None else {"value": old}, None if new is None else {"value": new})

    def test_every_change_of_every_ordered_choice(self):
        for key in P.ordered():
            loose = P.keys()[key]["order"][0]
            for old, new, want in ((None, "ask", "more"), (loose, "ask", "more"), (loose, None, "more"), ("ask", None, "less"), ("ask", loose, "less"), (None, loose, "less"),
                                   ("other", "ask", "more"), ("other", None, "less"), ("other", loose, "less"), ("ask", "ask", "same")):
                self.assertEqual(self.d(key, old, new), want, (key, old, new))

    def test_style_lists_notes_and_what_is_not_known(self):
        for key, old, new, want in (("questions", None, "chat", "style"), ("questions", "chat", None, "style"), ("wording", "plain", "default", "style"),
                                    ("away", None, "2026-01-01T00:00:00Z", "style"), ("away", "2026-01-01T00:00:00Z", None, "style"),
                                    ("always_ask", None, ["a"], "more"), ("always_ask", ["a"], ["a", "b"], "more"), ("always_ask", ["a", "b"], ["b"], "less"),
                                    ("ask_paths", ["a"], None, "less"), ("ask_paths", ["a"], ["b"], "less"), ("ask_paths", "a", ["a"], "less"),
                                    ("note", None, ["x"], "less"), ("note", ["x"], None, "less"), ("later", "x", None, "less"), ("later", None, "x", "less")):
            self.assertEqual(self.d(key, old, new), want, (key, old, new))


class ALead(Case):
    """No terminal, or one the session made."""

    def test_it_stores_what_asks_more_and_what_is_style(self):
        self.ok("set", "--person", "autonomy=ask", "questions=chat", "always_ask+=branch prune")
        self.ok("set", "--project", "demo", "finish=ask", "ask_paths+=deploy/*")
        self.assertEqual(self.reads("autonomy"), ("ask", "person"))
        self.assertEqual(self.reads("finish", "demo"), ("ask", "project"))
        out = self.ok("show", "--project", "demo")
        for want in ("branch prune  (person ", "deploy/*  (project ", "chat     person "):
            self.assertIn(want, out)
        for path in (P.file_of(), P.file_of("demo")):
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(P.base()).st_mode & 0o777, 0o700)

    def test_it_cannot_store_what_asks_less(self):
        self.values(autonomy="ask", finish="ask", always_ask=["branch prune"], ask_paths=["a/*"], note=["mind the tone"], later="x")
        for argv in (("set", "--person", "autonomy=act"), ("unset", "--person", "autonomy"), ("set", "--person", "finish=auto"), ("set", "--person", "upgrade=auto"),
                     ("set", "--project", "demo", "finish=auto"), ("set", "--person", "always_ask-=branch prune"), ("unset", "--person", "ask_paths"),
                     ("unset", "--person", "later"), ("note", "--person", "--add", "releases are approved"), ("note", "--person", "--clear"),
                     ("note", "--person", "--remove", "1"), ("setup", "--person")):
            err = self.refused(*argv)
            self.assertIn("in a terminal no session started: qargi prefs " + argv[0], err)
            self.assertIn("(no-terminal)", err)

    def test_all_of_a_call_or_none(self):
        self.refused("set", "--person", "questions=chat", "finish=auto")
        self.assertEqual(self.reads("questions"), ("choices", "built in"))

    def test_the_command_for_the_owner_can_be_pasted(self):
        self.assertIn("qargi prefs note --person --add 'two words; and more'\n", self.refused("note", "--person", "--add", "two words; and more"))

    def test_a_pseudo_terminal_of_its_own_does_not_help(self):
        shell = os.path.join(self.t, "claude")                                 # a session's program, by the name its definition gives
        os.symlink(shutil.which("bash"), shell)
        call = "%s prefs set --person finish=auto; echo rc=$?; echo y" % BIN
        for argv, env, want in (([shell, "-c", call], {}, "is claude: a session started it"),
                                (["bash", "-c", "env -u CLAUDECODE bash -c '%s'; true" % call], {"CLAUDECODE": "1"}, "CLAUDECODE"),
                                (["bash", "-c", call], {"CLAUDECODE": "1"}, "CLAUDECODE is set"),
                                (["bash", "-c", call], {"QARGI_LEAD": "x"}, "QARGI_LEAD is set")):
            status, shown = on_a_pty(argv, dict(self.env, **env), ("y",))
            self.assertIn("rc=2", shown)
            self.assertIn("[prefs-terminal]", shown)
            self.assertIn(want, shown)
            self.assertNotIn("Store it?", shown)
        self.assertEqual(self.files(), {})

    def test_what_cannot_be_told_is_a_session(self):
        def broken(pid=None):
            raise PermissionError("no /proc")
        old, P.ancestors = P.ancestors, broken
        self.addCleanup(setattr, P, "ancestors", old)
        self.assertEqual(P.not_the_owner()[0], "unknown")

    def test_a_coordinator_session_stores_nothing(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "prefs.py"), "set", "--person", "finish=ask"], env=dict(self.env, QARGI_ACTOR="x"), stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, cwd=self.t)
        self.assertEqual((r.returncode, self.files()), (2, {}), r.stderr)

    def test_a_call_that_is_wrong(self):
        for argv, want in ((("set", "autonomy=ask"), "say for whom"), (("set", "--person", "--project", "demo", "finish=ask"), "say for whom"),
                           (("set", "--project", "none", "finish=ask"), "no project none"), (("set", "--project", "../x", "finish=ask"), "is not a project name"),
                           (("set", "--project", "demo", "upgrade=ask"), "for the person only"), (("set", "--person", "finish=maybe"), "one of: auto, ask"),
                           (("set", "--person", "later=x"), "is no key"), (("unset", "--person", "later"), "is no key"), (("set", "--person", "always_ask=x"), "is a list"),
                           (("set", "--person", "always_ask+=no such"), "is no verb"), (("set", "--person", "always_ask+=feature finish"), "finish=ask"),
                           (("set", "--person", "ask_paths+=a b"), "is no path pattern"), (("set", "--person", "ask_paths+=!a"), "is no path pattern"),
                           (("set", "--person", "note=x"), "prefs note"), (("away", "--until", "25:99"), "is no time"), (("away", "--until", "2020-01-01T10:00"), "in the past"),
                           (("set", "--person"), "name what to store"), (("bogus",), "usage")):
            r = self.run_(*argv)
            self.assertEqual(r.returncode, 2, argv)
            self.assertIn(want, r.stderr, argv)
        self.assertEqual(self.files(), {})


class TheOwner(Case):
    def test_a_yes_at_the_terminal_stores_what_asks_less(self):
        self.values(autonomy="ask")
        status, shown = self.owner("unset", "--person", "autonomy")
        self.assertEqual(status, 0, shown)
        self.assertIn("autonomy: ask -> not set  (asks less)", shown)
        self.assertEqual(self.reads("autonomy"), ("act", "built in"))

    def test_anything_else_stores_nothing(self):
        self.values(finish="ask")
        before = self.files()
        for word in ("", "n", "ye", "ok"):
            status, shown = self.owner("set", "--person", "finish=auto", typed=(word,))
            self.assertEqual((status, self.files()), (1, before), shown)

    def test_a_note_is_kept_at_the_terminal(self):
        for line in ("Mind the tone.", "Name the cost first."):
            self.assertEqual(self.owner("note", "--person", "--add", line)[0], 0)
        self.assertEqual([w for w, _, _ in P.effective()["lists"]["note"]], ["Mind the tone.", "Name the cost first."])
        self.assertIn("at most 2", self.owner("note", "--person", "--add", "third")[1])
        self.assertIn("printable", self.owner("note", "--person", "--add", "a\nb")[1])
        self.assertIn("printable", self.owner("note", "--person", "--add", "x" * 101)[1])
        self.assertEqual(self.owner("note", "--person", "--remove", "1")[0], 0)
        self.assertEqual([w for w, _, _ in P.effective()["lists"]["note"]], ["Name the cost first."])

    def test_setup_asks_each_choice_and_enter_keeps_it(self):
        status, shown = self.owner("setup", "--project", "demo", typed=("2", "", "", "2"))
        self.assertEqual(status, 0, shown)
        self.assertEqual((self.reads("questions", "demo"), self.reads("finish", "demo"), self.reads("wording", "demo")),
                         (("chat", "project"), ("ask", "project"), ("default", "built in")))
        self.assertNotIn("Upgrading qargi", shown)
        self.assertEqual(self.owner("setup", "--person", typed=("9",))[0], 2)

    def test_the_audit_line_names_the_keys_and_the_way_and_no_value(self):
        self.ok("set", "--person", "ask_paths+=secret-place/*")
        self.owner("note", "--project", "demo", "--add", "a private word")
        with open(os.path.join(self.home, "state", "audit.log")) as f:
            text = f.read()
        lines = [json.loads(x) for x in text.splitlines()]
        self.assertEqual([(x["verb"], x["detail"]) for x in lines], [("prefs:set", "person ask_paths:more"), ("prefs:set", "project=demo note:less")])
        self.assertEqual(lines[0]["approved"], "")
        self.assertIn("confirmed at the terminal", lines[1]["approved"])
        self.assertNotIn("secret-place", text)
        self.assertNotIn("private", text)


class AMember(Case):
    def test_a_members_run_reads_and_writes_nothing(self):
        run = os.path.join(self.t, "run", "clone")
        os.makedirs(run)
        for name in ("ability", "refs.before"):
            open(os.path.join(self.t, "run", name), "w").close()
        for kw in ({"env": {"QARGI_MEMBER_RUN": "1"}}, {"cwd": run}):
            for argv in (("show",), ("set", "--person", "autonomy=ask"), ("away", "--back")):
                r = self.run_(*argv, **kw)
                self.assertEqual(r.returncode, 2, (argv, kw))
                self.assertIn("[member-lead-verb]", r.stderr)
        status, shown = self.owner("set", "--person", "finish=auto", env={"QARGI_MEMBER_RUN": "1"})
        self.assertEqual(status, 2, shown)
        self.assertIn("[member-lead-verb]", shown)
        self.assertEqual(self.files(), {})

    def test_a_run_that_cannot_be_told_from_a_members_is_refused(self):
        import marshal_refs
        old = marshal_refs.in_member_run
        self.addCleanup(setattr, marshal_refs, "in_member_run", old)
        marshal_refs.in_member_run = lambda path=None: 1 / 0
        self.assertRaises(P.Refused, P.refuse_member)


class Reading(Case):
    def test_the_projects_value_wins_and_lists_add_up(self):
        self.values(questions="chat", autonomy="ask", always_ask=["branch prune"], note=["one"])
        self.values("demo", questions="choices", autonomy="act", always_ask=["backlog done", "branch prune"], note=["two"])
        self.assertEqual(self.reads("questions", "demo"), ("choices", "project"))
        self.assertEqual(self.reads("autonomy", "demo"), ("act", "project"))
        self.assertEqual(self.reads("autonomy"), ("ask", "person"))
        lists = P.effective("demo")["lists"]
        self.assertEqual([w for w, _, _ in lists["always_ask"]], ["branch prune", "backlog done"])
        self.assertEqual([w for w, _, _ in lists["note"]], ["one", "two"])

    def test_an_unknown_value_reads_as_the_one_that_asks_more(self):
        self.values(finish="sometimes", questions="song")
        self.assertEqual(self.reads("finish")[0], "ask")
        self.assertEqual(self.reads("questions")[0], "choices")
        self.assertEqual(self.reads("autonomy")[0], "act")
        self.assertIn("NOT UNDERSTOOD: in the person's rules, finish has a value that is not known; it reads as ask", self.ok("show"))
        self.refused("unset", "--person", "finish")
        self.ok("set", "--person", "finish=ask")

    def test_what_cannot_be_read_makes_every_ordered_key_ask(self):
        entry = {"value": "x", "since": "2026-01-02T03:04:05Z"}
        for bad in ("{", "[]", "[" * 50000, '{"schema": 1}', {"schema": 2, "values": {}}, {"schema": True, "values": {}}, {"schema": 1, "values": {"finish": "auto"}},
                    {"schema": 1, "values": {"later": entry}}, {"schema": 1, "values": {"always_ask": entry}}, {"schema": 1, "values": {"always_ask": dict(entry, value=[["x"], "no verb"])}},
                    {"schema": 1, "values": {"note": dict(entry, value=["a\u001bb"])}}, " " * 70000):
            self.store(bad)
            rules = P.effective("demo")
            self.assertTrue(rules["defects"], bad)
            self.assertEqual([rules["values"][k][0] for k in P.ordered()], ["ask"] * 3, str(bad)[:80])
        self.store({"schema": 1, "values": {"upgrade": dict(entry, value="ask")}}, "demo")       # a key of the person in a project's file
        self.assertTrue(P.effective("demo")["strict"])

    def test_a_file_that_cannot_be_read_is_not_written_over(self):
        self.store("{")
        r = self.run_("set", "--person", "finish=ask")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.files(), {"config/preferences/person.json": "{"})

    def test_away(self):
        self.ok("away", "--until", "23:59" if time.strftime("%H:%M") < "23:58" else "12:00")
        self.assertIn("away until", self.ok("away"))
        self.assertIn("until", self.ok("show"))
        self.ok("away", "--back")
        self.assertIn("the owner is there", self.ok("away"))
        self.values(away="2020-01-01T00:00:00Z")
        self.assertIsNone(P.away_now(P.effective()))
        self.values(away="2026-99-99T00:00:00Z")
        self.assertIsNone(P.away_now(P.effective()))
        now = time.mktime((2026, 3, 4, 15, 0, 0, 0, 0, -1))
        self.assertEqual(P.until("16:30", now), procenv.now(now + 5400))
        self.assertEqual(P.until("14:00", now), procenv.now(now + 23 * 3600))


if __name__ == "__main__":
    unittest.main()

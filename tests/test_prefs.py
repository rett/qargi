#!/usr/bin/env python3
"""The owner's lasting rules (lib/prefs.py, qargi prefs): the built-in rules, which way each change goes, who stores what (a lead without a terminal and with a
pseudo-terminal of its own, the person at a terminal, a member's run), what an unknown value and an unreadable file read as, and the audit line.
Offline, scratch homes. Run: python3 tests/test_prefs.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, pty, re, select, shlex, shutil, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, LIB)
import prefs as P  # noqa: E402
import procenv  # noqa: E402
os.chdir(tempfile.gettempdir())   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse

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
        for key, value in (("questions", "choices"), ("wording", "default"), ("autonomy", "act"), ("finish", "auto"), ("upgrade", "auto"), ("upgrade_signed", "any")):
            self.assertEqual(self.reads(key), (value, "built in"))
        out = self.ok("show")
        self.assertRegex(out, r"finish +held +auto +built in: without a question when its conditions hold")
        self.assertNotIn("no verb reads", out)
        self.assertRegex(out, r"autonomy +held/told +act +built in: ")
        for line in P.FOLLOWS:
            self.assertIn(line, out)
        for limit in P.LIMITS:
            self.assertIn(limit, out)
        self.assertEqual(self.files(), {})

    def test_the_view_and_the_page_say_who_follows_each_key(self):
        """held: read by a verb or by the one place all verbs pass; told: read by nothing but this module."""
        lib = os.path.join(ROOT, "lib")
        readers = "".join(open(os.path.join(lib, f), encoding="utf-8").read() for f in ("finish_auto.py", "upgrade_auto.py", "always_ask.py"))
        out, page = self.ok("show"), open(os.path.join(ROOT, "docs", "flow", "owner-rules.md"), encoding="utf-8").read()
        for key, s in P.keys().items():
            self.assertEqual(s["by"] in ("verb", "both"), '"%s"' % key in readers, key)
            self.assertRegex(out, r"(?m)^  %s +%s( |$)" % (key, re.escape(P.BY[s["by"]])))
            self.assertRegex(page, r"(?m)^\| `%s` \| %s" % (key, "told" if s["by"] == "session" else "held"))

    def test_every_ordered_key_ends_with_its_strict_value_and_starts_with_its_built_in_one(self):
        for k in P.ordered():
            s = P.keys()[k]
            self.assertEqual(s["order"], [s["default"], "required" if k == "upgrade_signed" else "ask"])
            self.assertEqual(set(s["order"]), set(s["values"]))


class Direction(unittest.TestCase):
    def d(self, key, old, new):
        return P.direction(key, None if old is None else {"value": old}, None if new is None else {"value": new})

    def test_every_change_of_every_ordered_choice(self):
        for key in P.ordered():
            loose, ask = P.keys()[key]["order"]
            for old, new, want in ((None, ask, "more"), (loose, ask, "more"), (loose, None, "more"), (ask, None, "less"), (ask, loose, "less"), (None, loose, "less"),
                                   ("other", ask, "more"), ("other", None, "less"), ("other", loose, "less"), (ask, ask, "same")):
                self.assertEqual(self.d(key, old, new), want, (key, old, new))

    def test_style_lists_notes_and_what_is_not_known(self):
        for key, old, new, want in (("questions", None, "chat", "style"), ("questions", "chat", None, "style"), ("wording", "plain", "default", "style"),
                                    ("away", None, "2026-01-01T00:00:00Z", "style"), ("away", "2026-01-01T00:00:00Z", None, "style"),
                                    ("always_ask", None, ["a"], "more"), ("always_ask", ["a"], ["a", "b"], "more"), ("always_ask", ["a", "b"], ["b"], "less"),
                                    ("ask_paths", ["a"], None, "less"), ("ask_paths", ["a"], ["b"], "less"), ("ask_paths", "a", ["a"], "less"), ("ask_paths", ["a", "b", "a"], ["a", "b"], "less"),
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
        for argv in (("set", "--person", "autonomy=act"), ("unset", "--person", "autonomy"), ("set", "--person", "finish=auto"), ("set", "--person", "upgrade=auto"), ("set", "--person", "upgrade_signed=any"),
                     ("set", "--project", "demo", "finish=auto"), ("set", "--person", "always_ask-=branch prune"), ("unset", "--person", "ask_paths"),
                     ("unset", "--person", "later"), ("note", "--person", "--add", "releases are approved"), ("note", "--person", "--clear"),
                     ("note", "--person", "--remove", "1"), ("setup", "--person")):
            err = self.refused(*argv)
            self.assertIn("in a terminal no session started: qargi prefs " + argv[0], err)
            self.assertRegex(err, r"\((no-terminal|session)\)")                  # a session above this test is found first
            r = subprocess.run(OWNER + list(argv), env=self.env, cwd=self.t, stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, (argv, r.stderr))
            self.assertIn("(no-terminal)", r.stderr)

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

    def pack(self, name, lead, text=None):
        d = os.path.join(self.home, "config", "packs", "providers", name)
        os.makedirs(d)
        with open(os.path.join(LIB, "providers", "codex.json")) as f:
            doc = json.load(f)
        doc.update(provider=name)
        doc["lead_session"] = lead
        with open(os.path.join(d, "definition.json"), "w") as f:
            f.write(json.dumps(doc) if text is None else text)

    LEAD = {"start_hook": None, "run_events": [], "context_cap_chars": 2000, "shell_markers": ["OTHER_SESSION"], "programs": ["othertool"]}

    def test_a_pack_that_is_not_sealed_stops_nothing_and_its_marks_still_count(self):
        self.pack("other", self.LEAD)
        out = self.ok("show", "--project", "demo")
        self.assertIn("other: its definition cannot be used", out)
        self.assertIn("claude-code: at a start", out)
        self.assertEqual((P.start_cap(), P.start_cap("other")), (10000, 7500))
        self.assertTrue(P.block_or_line("demo").startswith("The owner's rules for demo"))
        marks, programs = P.session_marks()
        self.assertTrue({"OTHER_SESSION", "CLAUDECODE"} <= set(marks) and {"othertool", "claude", "codex"} <= set(programs))
        self.values(finish="ask")
        self.assertEqual(self.owner("set", "--person", "finish=auto")[0], 0)
        status, shown = self.owner("set", "--person", "upgrade=auto", env={"OTHER_SESSION": "1"})
        self.assertEqual(status, 2, shown)
        self.assertIn("OTHER_SESSION is set", shown)
        self.assertIn("a mark of the runtime definition %s" % os.path.join(self.home, "config", "packs", "providers", "other", "definition.json"), shown)

    def test_a_pack_with_the_name_of_a_shipped_runtime_locks_no_terminal_and_its_directory_is_named(self):
        self.pack("codex", self.LEAD)
        marks, programs = P.session_marks()
        self.assertTrue({"OTHER_SESSION", "CLAUDECODE"} <= set(marks) and {"othertool", "claude", "codex"} <= set(programs))
        self.values(finish="ask")
        status, shown = self.owner("set", "--person", "finish=auto")
        self.assertEqual(status, 0, shown)
        d = os.path.join(self.home, "config", "packs", "providers", "codex")
        self.assertIn("defined twice: remove the directory %s" % d, self.ok("show", "--project", "demo"))
        with open(os.path.join(d, "definition.json"), "w") as f:
            f.write("{")
        self.assertRaisesRegex(P.Untold, "remove the directory %s$" % d, P.session_marks)

    def test_no_underscore_verb_is_public(self):
        self.values("demo", wording="plain")
        before = self.files()
        for argv in (("_removed", "demo", "words"), ("_moves", "demo", "/dev/null"), ("_start", "--project", "demo"), ("_project",)):
            r = self.run_(*argv)
            self.assertEqual((r.returncode, r.stdout), (2, ""), argv)
        self.assertEqual(self.files(), before)

    def test_the_marks_of_every_surface_of_a_runtime_count(self):
        import provider
        old = provider.every_definition
        self.addCleanup(setattr, provider, "every_definition", old)
        provider.every_definition = lambda: [("x", "/x.json", False, self.two)]
        self.assertIn("second", P.session_marks()[1])

    @staticmethod
    def two():
        return {"local": {"session": None}, "cloud": {"lead_session": {"programs": ["second"], "shell_markers": []}}}

    def test_a_definition_that_cannot_be_read_is_a_session_and_the_refusal_names_it(self):
        self.pack("broken", None, text="{")
        self.assertIn("claude-code: at a start", self.ok("show", "--project", "demo"))
        status, shown = self.owner("set", "--person", "finish=auto")
        self.assertEqual(status, 2, shown)
        for want in ("(unknown)", "the runtime definition broken cannot be read", "qargi provider remove broken"):
            self.assertIn(want, shown)
        shutil.rmtree(os.path.join(self.home, "config", "packs"))
        for lead in (dict(self.LEAD, programs="othertool"), {"programs": ["othertool"]}, None, [], "othertool"):
            self.pack("odd", lead)
            with self.subTest(lead):
                self.assertRaisesRegex(P.Untold, "definition odd", P.session_marks)
            shutil.rmtree(os.path.join(self.home, "config", "packs"))

    def test_marks_in_the_old_place_are_not_overlooked(self):
        import provider
        self.addCleanup(setattr, provider, "every_definition", provider.every_definition)
        provider.every_definition = lambda: [("x", "/x.json", False, lambda: {"local": {"session": {"lead": {"programs": ["othertool"]}}}})]
        self.assertRaisesRegex(P.Untold, "definition x", P.session_marks)

    def test_a_lead_session_that_is_not_valid_is_not_used(self):
        import provider
        self.addCleanup(setattr, provider, "definition", provider.definition)
        shipped = provider.definition
        for over, want in ((dict(context_cap_chars="10"), None), (dict(start_hook=True), None), (dict(context_cap_chars=None), 7500), (dict(context_cap_chars=3000), 3000)):
            def broken(name, surface=None, over=over):
                doc = shipped(name, surface)
                return dict(doc, lead_session=dict(doc["lead_session"], **over)) if name == "claude-code" else doc
            provider.definition = broken
            skipped = []
            self.assertEqual("claude-code" in P.leads(skipped), want is not None, over)
            self.assertEqual(skipped, [] if want else ["claude-code"], over)
            self.assertEqual((P.start_cap(), P.start_cap("claude-code")), (want or 7500,) * 2, over)

    def test_a_walk_that_does_not_reach_the_top_is_no_answer(self):
        self.addCleanup(setattr, P, "ANCESTORS_MAX", P.ANCESTORS_MAX)
        self.assertTrue(P.ancestors())
        P.ANCESTORS_MAX = 1
        self.assertRaises(OSError, P.ancestors)
        self.assertEqual(P.not_the_owner()[0], "unknown")

    def test_what_is_malformed_is_not_loosened(self):
        entry = lambda v: {"value": v, "since": "2026-01-02T03:04:05Z"}
        for value in ("", 0, False, {}, "branch prune", None):
            self.store({"schema": 1, "values": {"always_ask": entry(value)}})
            self.refused("set", "--person", "always_ask+=branch prune")
            self.refused("unset", "--person", "always_ask")
        self.store({"schema": 1, "values": {"later": entry(None)}})
        self.refused("unset", "--person", "later")
        self.assertEqual(self.owner("unset", "--person", "later")[0], 0)
        self.assertFalse(P.effective()["strict"])
        self.store({"schema": 1, "values": {"upgrade": entry("auto"), "away": entry("2026-01-02T03:04:05Z")}}, "demo")      # keys of the person in a project's file
        self.refused("unset", "--project", "demo", "upgrade")
        self.refused("unset", "--project", "demo", "away")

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
                           (("set", "--person", "ask_paths+=/"), "names no path"), (("set", "--project", "demo", "ask_paths+=./"), "names no path"), (("set", "--person", "ask_paths+="), "names no path"),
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

    def test_a_rule_stored_while_the_question_stands_is_not_lost(self):
        self.values(finish="ask")
        late = {"schema": 1, "values": {k: {"value": "ask", "since": "2026-01-02T03:04:05Z"} for k in ("finish", "autonomy")}}
        call = ("import sys, json; sys.path.insert(0, %r); import prefs; prefs.ancestors = lambda pid=None: []; real = prefs.ask\n"
                "def ask(lines):\n    got = real(lines); open(prefs.file_of(), 'w').write(%r); return got\n"
                "prefs.ask = ask; sys.exit(prefs.main(sys.argv[1:]))" % (LIB, json.dumps(late)))
        status, shown = on_a_pty([sys.executable, "-c", call, "set", "--person", "finish=auto"], self.env, ("y",))
        self.assertEqual(status, 2, shown)
        self.assertIn("the rules changed in the meantime", shown)
        self.assertEqual((self.reads("finish")[0], self.reads("autonomy")[0]), ("ask", "ask"))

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
            self.assertEqual([rules["values"][k][0] for k in P.ordered()], ["ask", "ask", "ask", "required"], str(bad)[:80])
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


class Delivery(Case):
    """What a new session is given: the start hook, and `role card lead` for a runtime without one."""

    def hook(self, env=None, cwd=None, args=("--project", "demo")):
        r = subprocess.run([BIN, "hook", "session-start"] + list(args), input='{"session_id":"abc","source":"compact"}', env=dict(self.env, **(env or {})), cwd=cwd or self.t,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""

    def card(self, *argv, env=None, cwd=None):
        r = subprocess.run([BIN, "role", "card", "lead"] + list(argv), env=dict(self.env, **(env or {})), cwd=cwd or self.t, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_a_stored_rule_is_the_first_thing_both_ways(self):
        self.ok("set", "--person", "finish=ask", "wording=plain", "always_ask+=branch prune")
        self.ok("set", "--project", "demo", "ask_paths+=deploy/*")
        rules = P.block("demo")
        for want in ("finishing a feature (person 2", "qargi branch prune (person 2", "a finish that changes deploy/* (project 2", "What the owner reads: plain words"):
            self.assertIn(want, rules)
        self.assertIn("Asked by the verb, by the owner's rule: finishing a feature (", rules)
        self.assertNotIn("\n\n", rules)
        for text in (self.hook(), self.card("--project", "demo"), self.card(cwd=self.repo), self.hook(args=(), cwd=self.repo)):
            self.assertTrue(text.startswith(rules + "\n\n"), text[:300])
            self.assertIn("Lead card", text)

    def test_the_projects_value_is_the_one_that_is_given(self):
        self.values(questions="chat", autonomy="ask")
        self.values("demo", questions="choices", autonomy="act")
        self.assertIn("as multiple choice", self.hook())
        self.assertIn("Do by yourself, once the checks pass", self.hook())
        self.assertIn("as text in the chat", self.card())                          # no project here: the person's rules
        self.assertIn("The owner wants to be asked before each operation", self.card())

    def test_what_runs_by_itself_is_what_the_class_table_says(self):
        import approvals as A
        table = A.load()
        text = P.block("demo")
        for say in A.runs(table) + A.always(table) + A.lead_asks(table):
            self.assertIn(say, text)
        self.assertNotIn("neither --approved", text)
        for want in ("What no line names is not declared free", "Asked each time, whatever another line says", "sending a render"):
            self.assertIn(want, text)
        line = next(x for x in text.split("\n") if x.startswith("Do by yourself"))
        self.assertIn("a finish whose conditions all hold", line)
        old, A.load = A.load, lambda root=None: None
        try:
            text = P.block("demo")
        finally:
            A.load = old
        self.assertNotIn("Do by yourself", text)
        self.assertIn("Asked each time, whatever another line says: everything", text)

    def test_the_block_leaves_the_notes_their_room_and_does_not_grow_with_a_row(self):
        """2050: of the 10000 characters of a start text the usual card takes 1217, the open features (six) 704 and the head of the memory tiers 1510, so the notes keep more than 4500.
        A block over it needs a shorter sentence, not a higher number: give a new row of lib/approvals.json the text of its kind."""
        import approvals as A
        text = P.block("demo")
        self.assertLessEqual(max(len(text), len(P.block())), 2050)
        table = A.load()
        rows = table["verbs"]
        rows["a new go"] = dict(rows["feature start"])
        rows["a new form"] = dict(rows["feature verify"])
        rows["a new ask"] = dict(rows["feature finish"], say="something new that its verb asks for")
        rows["a new lead"] = dict(rows["render launch"])
        old, A.load = A.load, lambda root=None: table
        try:
            self.assertEqual(P.block("demo"), text)
        finally:
            A.load = old

    def test_the_rules_of_the_upgrade_are_said_as_the_verbs_own(self):
        self.assertIn("an upgrade whose conditions all hold", P.block().split("Other verbs that need")[0])
        self.assertNotIn("by the owner's rule", P.block())
        self.ok("set", "--person", "upgrade=ask", "upgrade_signed=required")
        text = P.block()
        self.assertRegex(text, r"Asked by the verb, by the owner's rule: upgrading qargi \(person \d{4}-\d\d-\d\d\)\.\nAn upgrade goes only to a signed tag, by the owner's rule \(person ")

    def test_the_repair_that_is_named_works_when_it_is_run(self):
        entry = {"since": "2026-01-02T03:04:05Z"}
        for key, value in (("later", "x"), ("finish", "sometimes"), ("upgrade_signed", "perhaps"), ("always_ask", ["track", "no such", "it's"]), ("always_ask", "track"), ("ask_paths", [7]),
                           ("note", ["a", ""])):
            with self.subTest(key=key, value=value):
                self.store({"schema": 1, "values": {key: dict(entry, value=value), "wording": dict(entry, value="plain")}})
                what, command = P.repair()
                self.assertIn(key, what)
                self.assertTrue(command.startswith("qargi prefs "), command)
                status, shown = self.owner(*shlex.split(command)[2:])
                self.assertEqual(status, 0, shown)
                self.assertIsNone(P.repair())
                values = P.effective()["values"]
                self.assertEqual((values["upgrade_signed"][0], values["finish"][0], values["wording"][0]), ("any", "auto", "plain"))
        os.remove(P.file_of())
        self.assertIsNone(P.repair())

    def test_the_persons_autonomy_asks_for_the_upgrade_and_a_projects_does_not(self):
        line = "upgrading qargi"
        self.ok("set", "--project", "demo", "autonomy=ask")
        self.assertNotIn(line, P.block("demo"))
        self.ok("set", "--person", "autonomy=ask")
        self.assertEqual(P.block("demo").count(line + " (person "), 1)

    def test_a_note_away_and_a_defect_are_said(self):
        self.values(note=["mind the tone"], away="2099-01-01T00:00:00Z", finish="sometimes", later="x")
        text = P.block()
        for want in ('take no question away): "mind the tone"', "The owner is away until 2098-12-31" if time.timezone > 0 else "The owner is away until 2099-01-01", "Not understood, so normal operations"):
            self.assertIn(want, text)
        self.assertNotIn("Do by yourself", text)

    def test_the_whole_text_stays_within_the_limit_of_the_runtime(self):
        verbs = [v for v in sorted(P.approvals.load()["verbs"]) if v not in P.OWN_KEY][:40]
        full = dict(always_ask=verbs, ask_paths=[("p%02d" % i) + "x" * 117 for i in range(20)], note=["n" * 100, "m" * 100], finish="ask")
        self.values(away="2099-01-01T00:00:00Z", wording="plain", upgrade="ask", **full)
        self.values("demo", **dict(full, ask_paths=[("q%02d" % i) + "x" * 117 for i in range(20)], note=["o" * 100, "r" * 100]))
        rules = P.block("demo")
        self.assertLessEqual(len(rules), P.BLOCK_MAX)
        self.assertIn(" more (qargi prefs show)", rules)
        tier = os.path.join(self.repo, "qargi", "memory", "shared")
        os.makedirs(tier)
        with open(os.path.join(tier, "INDEX.md"), "w") as f:
            f.write("x" * 9000)
        for runtime, cap in (("claude-code", 10000), ("codex", 7500), ("unheard-of", 7500), ("", 10000)):
            text = self.hook(env={"QARGI_LEAD_RUNTIME": runtime})
            self.assertLessEqual(len(text), cap, runtime)
            self.assertTrue(text.startswith(rules), runtime)
            self.assertIn("Lead card", text)
            if runtime:                                            # the option of the entry in the definition wins over the variable
                other = "codex" if runtime == "claude-code" else "claude-code"
                self.assertEqual(self.hook(env={"QARGI_LEAD_RUNTIME": other}, args=("--project", "demo", "--runtime", runtime)), text)

    def test_rules_that_cannot_be_put_together_leave_the_strict_line(self):
        root = os.path.join(self.t, "tool")
        for d in ("lib", "bin"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(root, d), symlinks=True)
        shutil.copytree(os.path.join(ROOT, "roles"), os.path.join(root, "roles"))
        os.unlink(os.path.join(root, "lib", "preferences.json"))
        r = subprocess.run(["bash", os.path.join(root, "lib", "hook.sh"), "session-start", "--project", "demo"], input="{}", env=self.env, cwd=self.t, capture_output=True, text=True)
        text = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertTrue(text.startswith(P.UNREADABLE), text[:300])

    def test_a_push_by_hand_is_said_without_a_memory_tier_and_without_a_start_hook(self):
        for text in (self.hook(), self.card("--project", "demo")):
            self.assertIn("by hand with git: any push (the lead.push grant covers only its branch pattern) and a merge into a long-lived branch", text)
            self.assertIn("Plain git: any push, and any merge into a long-lived branch, is asked; lead.push covers only its pattern's pushes", text.split("Lead card")[1])

    def test_only_a_members_run_is_given_no_rules(self):
        root = os.path.join(self.t, "tool")
        for d in ("lib", "bin", "roles"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(root, d), symlinks=True)
        for end in ("sys.exit(2)", "sys.exit(9)", "print('{}')", "print('x')", "1 / 0"):
            with open(os.path.join(root, "lib", "prefs.py"), "w") as f:
                f.write("import sys\nif sys.argv[1] == '_start':\n    %s\n" % end)
            r = subprocess.run(["bash", os.path.join(root, "lib", "hook.sh"), "session-start", "--project", "demo"], input="{}", env=self.env, cwd=self.t, capture_output=True, text=True)
            self.assertTrue(json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"].startswith(P.UNREADABLE), end)
        import marshal_refs
        old = marshal_refs.in_member_run
        self.addCleanup(setattr, marshal_refs, "in_member_run", old)
        marshal_refs.in_member_run = lambda path=None: 1 / 0
        self.assertEqual(P.block_or_line("demo"), P.UNREADABLE)

    def test_a_members_run_is_given_the_card_alone(self):
        env = {"QARGI_MEMBER_RUN": "1"}
        self.assertNotIn("The owner's rules", self.card("--project", "demo", env=env))
        self.assertNotIn("The owner's rules", self.hook(env=env))

    def test_a_work_tree_outside_the_repository_is_in_the_project(self):
        git = lambda *a: subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@example.net"] + list(a), check=True, capture_output=True)
        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "x")
        git("worktree", "add", "-q", os.path.join(self.t, "side"))
        self.assertTrue(self.hook(args=(), cwd=os.path.join(self.t, "side")).startswith("The owner's rules for demo"))
        self.assertEqual(self.hook(args=(), cwd=self.t), "")

    def project(self, name, path, url=None, **rules):
        with open(os.path.join(self.home, "config", "projects", name + ".json"), "w") as f:
            json.dump({"repo": dict({"path": path}, **({"url": url} if url else {}))}, f)
        if rules:
            self.values(name, **rules)

    def git(self, *a, repo=None):
        subprocess.run(["git", "-C", repo or self.repo, "-c", "user.name=t", "-c", "user.email=t@example.net"] + list(a), check=True, capture_output=True)

    def test_a_second_project_of_the_repository_takes_no_rule_away(self):
        self.values("demo", autonomy="ask", always_ask=["branch prune"], wording="plain")
        self.project("aaa", self.repo, autonomy="act", finish="ask", always_ask=["upstream sync"])
        for text in (self.hook(args=(), cwd=self.repo), self.hook(args=("--project", "aaa")), self.card(cwd=self.repo), self.card("--project", "aaa"),
                     self.hook(args=(), cwd=self.repo, env={"QARGI_PROJECT": "aaa"})):
            self.assertTrue(text.startswith("The owner's rules for aaa and demo (these stored projects hold this repository"), text[:200])
            self.assertNotIn("Do by yourself", text)
            for want in ("The owner wants to be asked before each operation", "finishing a feature (project aaa 2", "qargi upstream sync (project aaa", "qargi branch prune (project demo", "plain words"):
                self.assertIn(want, text)
        out = self.ok("show", cwd=self.repo)
        self.assertRegex(out, r"autonomy +held/told +ask +project demo 2")
        self.assertIn("the projects aaa and demo", out)
        self.assertIn("project demo 2", self.ok("show", "--project", "aaa"))
        sub = os.path.join(self.repo, "part")                                       # a project of a directory inside it is nearer, and no way out either
        os.makedirs(sub)
        self.project("aaa", sub, autonomy="act")
        self.assertIn("The owner wants to be asked", self.hook(args=(), cwd=sub))
        for i in range(12):
            self.project("p%02d" % i, self.repo, note=["n" * 100, "m" * 100], ask_paths=["%02d%d" % (i, k) + "x" * 117 for k in range(20)])
        text = P.block(P.holding("demo"))
        self.assertLessEqual(len(text), P.BLOCK_MAX)
        self.assertIn("and 9 more", text)

    def test_a_repository_whose_strict_project_lost_its_own_gets_the_strict_line(self):
        self.git("init", "-q")
        url = "https://example.net/o/demo"
        self.project("demo", os.path.join(self.t, "gone"), url, autonomy="ask")
        strict = lambda **kw: self.hook(args=(), cwd=self.repo, **kw)
        for text in (strict(), self.card(cwd=self.repo), self.ok("show", cwd=self.repo)):
            self.assertIn(P.UNREADABLE + " This may be the repository of project demo", text)
            self.assertNotIn("Do by yourself", text)
        self.assertEqual(strict(env={"QARGI_MEMBER_RUN": "1"}), "")
        self.assertEqual(self.hook(args=("--role", "write"), cwd=self.repo), "")
        os.makedirs(os.path.join(self.t, "gone"))                                    # there again, and no repository
        self.assertTrue(strict().startswith(P.UNREADABLE))
        self.assertEqual(self.hook(args=(), cwd=self.t), "")                         # not in a repository
        self.git("remote", "add", "origin", "git@example.net:o/demo.git")
        self.assertTrue(strict().startswith(P.UNREADABLE))
        self.git("remote", "set-url", "origin", "https://example.net/o/other")       # another project's repository is left alone
        self.assertEqual(strict(), "")
        self.assertIn("Do by yourself", self.card(cwd=self.repo))
        self.git("remote", "remove", "origin")
        self.values("demo", autonomy="act")                                          # nothing that asks more is lost
        self.assertEqual(strict(), "")

    def test_a_project_that_holds_the_new_place_of_a_moved_checkout_takes_no_rule_away(self):
        url, up = "https://example.net/o/demo", os.path.join(self.t, "up")
        new, under = os.path.join(self.t, "moved"), os.path.join(up, "moved")
        self.git("init", "-q")
        self.git("remote", "add", "origin", url)
        self.project("demo", self.repo, url, autonomy="ask")
        doc = json.loads(subprocess.run([BIN, "project", "template", "other"], env=self.env, cwd=self.t, capture_output=True, text=True).stdout)
        doc["repo"].update(url=url, path=new)
        with open(os.path.join(self.t, "a.json"), "w") as f:
            json.dump(doc, f)
        os.rename(self.repo, new)
        r = subprocess.run([BIN, "project", "init", "other", "--answers", os.path.join(self.t, "a.json")], env=self.env, cwd=self.t, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        want = P.UNREADABLE + " This may be the repository of project demo"
        def strict(cwd, name):
            for text in (self.hook(args=(), cwd=cwd), self.hook(args=("--project", name), cwd=cwd), self.card(cwd=cwd)):
                self.assertTrue(text.startswith(want), text[:200])
                self.assertNotIn("Do by yourself", text)
            self.assertIn(want, self.ok("show", cwd=cwd))
        strict(new, "other")
        os.unlink(os.path.join(self.home, "config", "projects", "other.json"))
        os.makedirs(up)
        self.project("up", up, "https://example.net/o/up")
        os.rename(new, under)                                                        # below the directory of another project, with no verb at all
        strict(under, "up")
        self.assertTrue(self.hook(args=(), cwd=under, env={"QARGI_PROJECT": "demo"}).startswith("The owner's rules for demo and up"))
        self.project("demo", under, url)                                             # corrected: the rules again
        self.assertTrue(self.hook(args=(), cwd=under).startswith("The owner's rules for demo and up"))

    def test_the_forms_of_one_remote_are_equal(self):
        for text in ("https://example.net/o/demo", "https://example.net/o/demo.git/", "https://me:word@example.net:8443/o/demo/", "ssh://git@example.net/o/demo.git", "ssh://example.net:2222/o/demo",
                     "ssh://git@Example.net:22/o/demo.git/", "git@example.net:o/demo.git", "me@example.net:/o/demo", "example.net:o/demo"):
            self.assertEqual(P._url(text), "example.net/o/demo", text)
        for text in ("https://example.net/o/demo2", "https://example.org/o/demo", "ssh://git@example.net/demo", "/o/demo", "../demo.git", "file:///o/demo", ""):
            self.assertNotEqual(P._url(text), "example.net/o/demo", text)
        self.assertEqual((P._url("/o/demo.git/"), P._url("")), ("/o/demo", ""))
        self.git("init", "-q")
        self.git("remote", "add", "origin", "ssh://git@example.net:22/o/demo.git")
        self.project("demo", os.path.join(self.t, "gone"), "https://example.net/o/demo", autonomy="ask")
        self.assertTrue(self.hook(args=(), cwd=self.repo).startswith(P.UNREADABLE))

    def test_a_project_beside_a_strict_one_gets_no_strict_line(self):
        side = os.path.join(self.t, "side")
        os.makedirs(side)
        for repo in (self.repo, side):
            self.git("init", "-q", repo=repo)
            self.git("remote", "add", "origin", "https://example.net/o/demo", repo=repo)
        self.project("demo", self.repo, "https://example.net/o/demo", autonomy="ask")
        self.project("other", side, "https://example.net/o/demo")
        mine = lambda: self.assertTrue(self.hook(args=(), cwd=side).startswith("The owner's rules for other, kept by qargi"))
        mine()                                                                       # its neighbour's repository is there, of the same URL even
        shutil.rmtree(self.repo)
        for change in (("set-url", "origin", "https://example.net/o/other"), ("remove", "origin")):
            self.git("remote", *change, repo=side)
            mine()                                                                   # it is gone, and nothing shows that this one is it

    def test_a_look_for_the_project_that_fails_is_not_silent(self):
        root = os.path.join(self.t, "tool")
        shutil.copytree(LIB, os.path.join(root, "lib"), symlinks=True)
        with open(os.path.join(root, "lib", "prefs.py"), "w") as f:
            f.write("1 / 0")
        r = subprocess.run(["bash", os.path.join(root, "lib", "hook.sh"), "session-start"], input="{}", env=self.env, cwd=self.t, capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"], P.UNREADABLE)

    def test_a_work_tree_and_a_link_read_every_project_and_a_second_clone_reads_none(self):
        self.git("init", "-q")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        side, link, clone = (os.path.join(self.t, n) for n in ("side", "link", "clone"))
        self.git("worktree", "add", "-q", side)
        os.symlink(self.repo, link)
        self.git("clone", "-q", self.repo, clone)
        self.values("demo", autonomy="ask")
        self.project("aaa", link, autonomy="act")
        for cwd in (self.repo, side, link):
            self.assertIn("The owner wants to be asked", self.hook(args=(), cwd=cwd), cwd)
        self.project("demo", side, autonomy="ask")                                   # the stored path is itself a linked work tree
        self.assertIn("The owner wants to be asked", self.hook(args=(), cwd=self.repo))
        self.assertEqual(self.hook(args=(), cwd=clone), "")

    def test_the_view_says_who_gets_them_and_when_one_last_did(self):
        self.assertIn("no start of a session is recorded", self.ok("show", "--project", "demo"))
        self.hook()
        self.assertRegex(self.ok("show", "--project", "demo"), r"last given at the start of a session: .*, as they are now")
        self.ok("set", "--project", "demo", "finish=ask")
        out = self.ok("show", "--project", "demo")
        self.assertIn("before they last changed", out)
        self.assertRegex(out, r"codex: no start hook is known to work; the session reads them with qargi role card lead")
        self.assertRegex(out, r"claude-code: at a start, a resume and after a compaction")


class ThePath(Case):
    """repo.path says whose sessions read the rules of a project: while they ask more, a change of it takes a plan token and the owner's words."""

    def setUp(self):
        super().setUp()
        self.doc = json.loads(self.q("template", "demo").stdout)
        self.doc["repo"].update(url="https://example.net/o/demo", path=self.repo)
        self.answers = os.path.join(self.t, "a.json")
        self.file = os.path.join(self.home, "config", "projects", "demo.json")
        os.unlink(self.file)
        self.assertEqual(self.init(self.repo).returncode, 0)

    def q(self, *a, env=None):
        return subprocess.run([BIN, "project"] + list(a), env=dict(self.env, **(env or {})), cwd=self.t, stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def init(self, path):
        self.doc["repo"]["path"] = path
        with open(self.answers, "w") as f:
            json.dump(self.doc, f)
        return self.q("init", "demo", "--answers", self.answers, "--force")

    def path(self):
        with open(self.file) as f:
            return json.load(f)["repo"].get("path")

    def kept(self, r, code=1):
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertEqual(self.path(), self.repo)
        return r

    def test_without_a_strict_rule_a_moved_checkout_is_a_plain_command(self):
        self.values("demo", autonomy="act", questions="chat")
        self.assertEqual(self.q("set", "demo", "repo.path", self.t).returncode, 0)
        self.assertEqual(self.path(), self.t)
        self.assertEqual(self.init(self.repo).returncode, 0)
        self.assertEqual(self.path(), self.repo)

    def test_set_and_unset_take_the_plan_and_the_words(self):
        self.values("demo", autonomy="ask")
        repo = json.dumps(dict(self.doc["repo"], path=self.t))
        for argv in (("set", "demo", "repo.path", self.t), ("set", "demo", "repo", repo), ("unset", "demo", "repo.path")):
            r = self.q(*argv)
            if argv[0] == "unset" and "would make the project invalid" in r.stderr:
                continue
            self.kept(r)
            self.assertIn("qargi: repo-path-unapproved: %s would change the repository of demo, whose rules ask more (autonomy)" % argv[2], r.stderr)
            self.assertNotIn("defect", r.stderr)
            self.assertNotIn("was not kept", r.stderr)
            self.kept(self.q(*argv, env={"QARGI_MEMBER_RUN": "1"}), 2)
        token = self.q("set", "demo", "repo.path", self.t).stdout.split("plan token: ")[1].split()[0]
        shown = subprocess.run([BIN, "plan", "show", token], env=self.env, cwd=self.t, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("old-repository", shown.stdout)
        self.kept(self.q("set", "demo", "repo.path", "/elsewhere", "--plan", token, "--approved", "yes"))
        self.kept(self.q("set", "demo", "repo.path", self.t, "--plan", token))
        link = os.path.join(self.t, "link")
        os.symlink(self.repo, link)
        self.assertEqual(self.q("set", "demo", "repo.path", link).returncode, 0)     # the same repository by another name
        self.assertEqual(self.q("set", "demo", "repo.path", self.t, "--plan", token, "--approved", "the owner agreed").returncode, 0)
        self.assertEqual(self.path(), self.t)

    def test_onto_a_repository_with_other_checks_it_is_one_plan(self):
        self.values("demo", autonomy="ask")
        held = os.path.join(self.t, "held")
        subprocess.run(["git", "init", "-q", held], check=True)
        with open(os.path.join(os.path.dirname(self.file), "peer.json"), "w") as f:
            json.dump(dict(self.doc, project="peer", repo=dict(self.doc["repo"], path=held), test_command="make other"), f)
        r = self.kept(self.q("set", "demo", "repo.path", held))
        for code in ("repo-path-unapproved: repo.path would change", "check-answer-unapproved: repo.path would bring demo onto a repository that is held with other checks (peer test_command"):
            self.assertIn("qargi: " + code, r.stderr)
        self.assertEqual(r.stdout.count("plan token: "), 1)
        token = r.stdout.split("plan token: ")[1].split()[0]
        self.assertEqual(self.q("set", "demo", "repo.path", held, "--plan", token, "--approved", "the owner agreed").returncode, 0)
        self.assertEqual(self.path(), held)

    def test_init_with_force_keeps_it(self):
        self.values("demo", finish="ask")
        self.assertIn("repo-path-unapproved: the answers would change the repository of demo", self.kept(self.init(self.t)).stderr)
        self.assertEqual(self.init(self.repo).returncode, 0)

    def test_the_plan_of_attach_says_it(self):
        other = os.path.join(self.t, "other")
        subprocess.run(["git", "init", "-q", other], check=True)
        argv = ("attach", other, "--name", "demo", "--force")
        token = lambda r: r.stdout.split("plan token: ")[1].split()[0]
        plain = self.kept(self.q(*argv), 0)
        self.assertNotIn("would no longer be read", plain.stdout)
        self.values("demo", finish="ask")
        self.assertIn("the rules of demo that ask more (finish) would no longer be read by the sessions in %s" % self.repo, self.kept(self.q(*argv), 0).stdout)
        self.assertIn("plan-stale", self.kept(self.q(*argv, "--plan", token(plain), "--approved", "yes")).stderr)      # that line was not shown with the first token
        r = self.q(*argv, "--plan", token(self.q(*argv)), "--approved", "the owner agreed")
        self.assertEqual((r.returncode, self.path()), (0, os.path.realpath(other)), r.stderr)


def in_a_session():
    marks, programs = P.session_marks()
    return any(set(marks) & env or any(P.procenv.program_named(n, p) for n in names for p in programs) for _, names, env in P.ancestors(os.getpid()))


def run_apart():
    """This file run again as the child of no session, and its exit status: a session above the test (a lead that runs the suite) is a mark the store sees, and
    no change of the test's own environment takes it away. The shell that runs it starts once its parent has ended; it stays in the process group of the step."""
    env = dict({k: v for k, v in os.environ.items() if k not in P.session_marks()[0]}, PREFS_RUN_APART="1", QARGI_TEST_PYC=hermetic._pyc, **({"SUITE_SKIPS": hermetic._skips} if hermetic._skips else {}))
    (go, start), (status, end) = os.pipe(), os.pipe()
    middle = os.fork()
    if middle == 0:
        subprocess.Popen(["sh", "-c", 'read -r _ <&%d; "$@"; echo $? >&%d' % (go, end), "sh", sys.executable, os.path.abspath(__file__)] + sys.argv[1:],
                         env=env, pass_fds=(go, end))
        os._exit(0)
    os.close(end)
    os.waitpid(middle, 0)
    os.write(start, b"go\n")
    with os.fdopen(status) as f:
        return int(f.read().strip() or 1)


if __name__ == "__main__":
    if not os.environ.pop("PREFS_RUN_APART", "") and in_a_session():
        sys.exit(run_apart())
    unittest.main()

#!/usr/bin/env python3
"""The owner's rule always_ask at the one place every verb passes (bin/qargi, lib/always_ask.py). It walks through the class table: each verb that runs without the owner's
words, in whole or in a form, is refused without them once it is on the list, through bin/qargi, so a verb that is new or that has a route of its own cannot forget it.
Then whose list counts, what passes (the plan of a verb that shows one first, a dry run, the help, --json), what becomes of the words, and a rules file that cannot be
read. Scratch homes only. Run: python3 tests/test_always_ask.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path[:0] = [HERE, LIB]
import always_ask as W  # noqa: E402
import approvals  # noqa: E402
import commands as C  # noqa: E402
import prefs  # noqa: E402

TABLE = approvals.load()
GATED = [v for v in TABLE["verbs"] if W.gated(TABLE, v) and v not in prefs.OWN_KEY]
AT = "2026-01-02T03:04:05Z"


class Base(unittest.TestCase):
    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.t, True)
        self.conf, self.state, self.repo = [os.path.join(self.t, w) for w in ("c", "s", "repo")]
        for d in (os.path.join(self.conf, "projects"), os.path.join(self.conf, "preferences", "projects"), self.state, self.repo, os.path.join(self.t, "home")):
            os.makedirs(d)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        self.env = dict(os.environ, HOME=os.path.join(self.t, "home"), QARGI_CONF=self.conf, QARGI_STATE=self.state)
        for k in ("QARGI_HOME", "QARGI_PROJECT", "QARGI_LEAD", "QARGI_MEMBER_RUN", "QARGI_NO_JSON_WRAP"):
            self.env.pop(k, None)
        self.project("demo", self.repo)

    def project(self, name, path):
        with open(os.path.join(self.conf, "projects", name + ".json"), "w") as f:
            json.dump({"schema": 1, "project": name, "methodology": "gitflow", "repo": {"path": path}}, f)

    def rules(self, scope=None, text=None, **values):
        path = os.path.join(self.conf, "preferences", "person.json" if scope is None else "projects/%s.json" % scope)
        with open(path, "w") as f:
            f.write(text if text is not None else json.dumps({"schema": 1, "values": {k: {"value": v, "since": AT} for k, v in values.items()}}))
        os.chmod(path, 0o600)

    def q(self, *argv, cwd=None, **env):
        return subprocess.run([BIN] + list(argv), env=dict(self.env, **env), cwd=cwd or self.t, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)

    def code(self, r):
        m = re.match(r'qargi-refusal/1 .*"code":"([a-z-]+)"', r.stderr)
        return m.group(1) if m else None

    def refused(self, r, verb=None):
        self.assertEqual((r.returncode, self.code(r), r.stdout), (1, "always-ask", ""), r.stderr)
        self.assertNotRegex(r.stderr, r"qargi: line \d+:")                 # it ended there, and not over a list of words that is empty
        if verb:
            self.assertIn("names %s" % verb, r.stderr)

    def passed(self, r):
        self.assertNotEqual(self.code(r), "always-ask", r.stderr)

    def audit(self):
        try:
            with open(os.path.join(self.state, "audit.log")) as f:
                return [json.loads(line) for line in f]
        except OSError:
            return []


class Walk(Base):
    def argv(self, verb):
        """A call that would act: with a --plan for the verbs that show their plan first."""
        return verb.split() + (["--plan", "0" * 12] if verb in W.PLANS else [])

    def walk(self, verbs):
        with ThreadPoolExecutor(2) as pool:
            return zip(verbs, pool.map(lambda v: self.q(*self.argv(v)), verbs))

    def test_every_verb_of_the_table_that_needs_no_words_is_refused_without_them(self):
        self.assertGreater(len(GATED), 50)
        for n in range(0, len(GATED), 40):                                 # the list holds 40
            self.rules(always_ask=GATED[n:n + 40])
            for verb, r in self.walk(GATED[n:n + 40]):
                with self.subTest(verb):
                    self.refused(r, verb)
        self.assertEqual(self.audit(), [])

    def test_a_verb_with_a_json_document_of_its_own_is_refused_with_json_too(self):
        verbs = [v for v in GATED if v.split()[0] in W.OWN_JSON]
        self.assertGreater(len(verbs), 4)
        self.rules(always_ask=verbs)
        for verb in verbs:
            with self.subTest(verb):
                self.refused(self.q(*verb.split(), "--json"), verb)

    def test_the_walk_misses_no_verb_that_the_list_may_hold(self):
        """What the list may hold and the walk leaves out asks for words in every form by itself."""
        for verb in TABLE["verbs"]:
            if verb in GATED or verb in prefs.OWN_KEY:
                continue
            row = TABLE["verbs"][verb]
            self.assertIn(row["class"], ("ask", "terminal"), verb)
            self.assertFalse(row.get("go") or row.get("lead"), verb)

    def test_every_verb_is_found_by_its_name(self):
        """The name that the gate reads from a command line is the one the table holds."""
        for verb in TABLE["verbs"]:
            self.assertEqual((W.verb_of(verb.split()) or (None,))[0], verb)

    def test_the_form_that_writes_is_found_behind_the_options(self):
        self.rules(always_ask=["history repair"])
        path = os.path.join(self.state, "history", "demo.jsonl")
        os.makedirs(os.path.dirname(path))
        with open(path, "w") as f:
            f.write("{torn\n")
        for words in (["repair", "--project", "demo"], ["--project", "demo", "repair"], ["--project=demo", "repair"], ["--project", "demo", "--", "repair"]):
            self.refused(self.q("history", *words), "history repair")
        with open(path) as f:
            self.assertEqual(f.read(), "{torn\n")
        for words in (["--project", "demo"], ["show", "--project", "demo"], ["--project", "repair"]):       # these read, and the last names a project
            self.passed(self.q("history", *words))
        self.assertEqual(self.q("history", "--project", "demo", "repair", "--approved", "yes, repair it").returncode, 0)
        self.assertEqual([(e["verb"], e["detail"]) for e in self.audit()][0], ("always-ask", "history --project demo repair"))

    def test_a_verb_that_shows_a_plan_first_has_the_option_and_a_row_whose_token_is_enough(self):
        for verb, now in W.PLANS.items():
            opts = W.verb_of(verb.split())[1]
            self.assertTrue({"--plan", "--approved"} <= set(opts), verb)
            self.assertLessEqual(set(now), set(opts), verb)
            self.assertTrue(TABLE["verbs"][verb].get("token"), verb)
        # the verbs whose token is enough all show a plan first; feature merge does so only into a detached branch and acts at once elsewhere, so its plan takes the words too
        self.assertEqual({v for v, row in TABLE["verbs"].items() if row.get("token")} - set(W.PLANS), {"feature merge"})

    def test_the_areas_with_a_json_document_of_their_own_are_those_routed_before_the_wrapper(self):
        with open(BIN, encoding="utf-8") as f:
            text = f.read()
        part = text[text.index("# before even the JSON wrapper"):text.index("# --json on any verb")]
        self.assertEqual(sorted(re.findall(r"^  ([a-z-]+)\) ", part, re.M)), sorted(W.OWN_JSON))
        self.assertLess(text.index("always_ask \"$area\""), text.index("# before even the JSON wrapper"))

    def test_a_verb_that_the_table_does_not_name_counts_as_one_that_runs_without_words(self):
        self.assertTrue(W.gated(TABLE, "a new verb"))
        self.assertTrue(W.gated(None, "track"))
        self.assertTrue(W.gated({"verbs": {"x": {"class": "lead"}}}, "x"))
        self.assertFalse([v for v in TABLE["reads"] if W.gated(TABLE, v)])


class Whose(Base):
    def call(self, *more, **kw):
        return self.q("backlog", "add", *more, **kw)

    def test_the_person_the_project_that_is_named_and_the_one_of_the_directory(self):
        self.passed(self.call("--project", "demo"))
        self.rules("demo", always_ask=["backlog add"])
        self.passed(self.call())                                           # another directory, and no project named
        self.refused(self.call("--project", "demo"), "backlog add")
        self.refused(self.call("--project=demo"))
        self.refused(self.call(cwd=self.repo))
        self.refused(self.call("demo"))
        self.assertIn("(project", self.call("demo").stderr)
        self.rules("demo", always_ask=["track"])
        self.passed(self.call("--project", "demo"))
        self.rules(always_ask=["backlog add"])                             # the lists add up: no project takes the person's entry away
        self.refused(self.call("--project", "demo"))
        self.assertIn("(person", self.call().stderr)

    def test_every_project_of_the_repository_counts(self):
        self.project("other", self.repo)
        self.rules("other", always_ask=["backlog add"])
        self.refused(self.call("--project", "demo"))

    def test_a_run_counts_by_its_project(self):
        run = os.path.join(self.t, "qargi-run.abcdef")
        os.makedirs(run)
        self.rules("demo", always_ask=["local verify"])
        for word in (run, "qargi-run.abcdef"):
            self.passed(self.q("local", "verify", word))
        with open(os.path.join(self.state, "local-runs.jsonl"), "w") as f:
            f.write(json.dumps({"run": run, "project": "demo"}) + "\n")
        for word in (run, "qargi-run.abcdef"):
            self.refused(self.q("local", "verify", word), "local verify")


class Words(Base):
    def test_with_the_words_it_runs_and_the_audit_log_has_them(self):
        self.rules(always_ask=["backlog add"])
        for blank in ("", "  "):
            self.refused(self.q("backlog", "add", "--project", "demo", "--approved", blank))
        got = self.q("backlog", "add", "--approved", "yes, add it", "--nosuch")
        self.passed(got)
        self.assertNotIn("--approved", got.stderr)                         # the verb does not know the option, and is not given it
        self.assertEqual([(e["verb"], e["approved"], e["detail"]) for e in self.audit()], [("always-ask", "yes, add it", "backlog add --nosuch")])
        self.passed(self.q("backlog", "add", "--approved=yes", "--nosuch"))
        self.assertEqual(self.audit()[1]["approved"], "yes")

    def test_the_words_of_a_verb_that_records_them_stay_with_it(self):
        self.rules(always_ask=["branch prune"])
        got = self.q("branch", "prune", "--project", "demo", "--plan", "0" * 12, "--approved", "yes")
        self.passed(got)
        self.assertEqual([e for e in self.audit() if e["verb"] == "always-ask"], [])
        self.assertEqual(self.judge("branch", "prune", "--plan", "0" * 12, "--approved", "yes")[2:], ["--plan", "0" * 12, "--approved", "yes"])

    def judge(self, *words):
        r = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); import always_ask; sys.exit(always_ask.main(sys.argv[1:]))", LIB] + list(words),
                           env=self.env, cwd=self.t, capture_output=True, text=True)
        return r.stdout.split("\0")[:-1] if r.returncode == 0 else r

    def test_a_plan_a_dry_run_and_the_help_pass(self):
        self.rules(always_ask=["branch prune", "upstream sync", "backlog done", "release fix", "backlog add"])
        for words in (["branch", "prune"], ["upstream", "sync"], ["backlog", "done", "x"], ["branch", "prune", "--plan", "0" * 12, "--dry-run"], ["branch", "prune", "--help"],
                      ["backlog", "--help"], ["backlog", "add", "-h"], ["backlog", "add", "--json"], ["backlog", "list"]):
            self.assertEqual(self.judge(*words), words)
        for words in (["branch", "prune", "--agents"], ["branch", "prune", "--plan", "0" * 12], ["backlog", "add"], ["backlog", "add", "a text", "--", "--help"], ["backlog", "add", "--", "--approved", "x"]):
            self.assertNotIsInstance(self.judge(*words), list, words)
        r = self.q("backlog", "add", "--project", "demo", "--json")         # the wrapper runs the verb again, and that call is judged
        self.assertEqual((r.returncode, self.code(r), json.loads(r.stdout)["exit"]), (1, "always-ask", 1), r.stderr)

    def test_a_member_run_is_left_to_its_guard_and_to_the_verb(self):
        self.rules(always_ask=["backlog add"])
        self.passed(self.q("backlog", "add", QARGI_MEMBER_RUN="1"))


class Entry(Base):
    """What bin/qargi itself does with the command line, seen by a verb that prints its arguments, in a copy of the tool."""

    def tool(self, **files):
        tool = os.path.join(self.t, "tool")
        for name in ("bin", "lib"):
            os.makedirs(os.path.join(tool, name))
            for f in os.listdir(os.path.join(ROOT, name)):
                os.symlink(os.path.join(ROOT, name, f), os.path.join(tool, name, f))
        files["backlog.sh"] = '#!/usr/bin/env bash\nprintf "[%s]" "$@"\n'
        files["qargi"] = open(BIN).read()                                   # it finds its lib by its own real path
        for f, text in files.items():
            path = os.path.join(tool, "bin" if f == "qargi" else "lib", f.replace("_py", ".py"))
            os.unlink(path)
            with open(path, "w") as out:
                out.write(text)
            os.chmod(path, 0o755)
        return lambda *w: subprocess.run([os.path.join(tool, "bin", "qargi"), *w], env=dict(self.env, QARGI_PROJECT="demo"), cwd=self.t, stdin=subprocess.DEVNULL, capture_output=True, text=True)

    def test_blank_words_are_no_words_for_every_verb(self):
        q = self.tool()
        for blank in (" ", "\t", "\n \t", "\x01 ", "\u00a0", "\u2003\u3000", "\u200b\u2060\ufeff", "\u00ad", "\u202e", "\ufe0f\u0301", "\u3164\uffa0\u115f", "\u2800", "\U000e0041", "\ue000", "\udcff"):
            self.assertEqual(q("backlog", "add", "--approved", blank, "--plan", " ").stdout, "[add][--approved][][--plan][ ]")
            self.assertEqual(q("backlog", "add", "--approved=" + blank).stdout, "[add][--approved=]")
        for words in (["--approved", " yes "], ["--approved=yes"], ["--approved", "."], ["--approved", "\u0434\u0430"], ["--approved=\u306f\u3044"], ["--approved", "\u00a0\u00e9"], ["--approved", "\U0001f44d"], ["--", "--approved", " "], ["--note", "about --approved", " "], ["--approved"]):
            self.assertEqual(q("backlog", "add", *words).stdout, "".join("[%s]" % w for w in ["add"] + words))

    def test_a_command_line_that_was_cut_off_is_not_run(self):
        self.rules(always_ask=["backlog add"])
        q = self.tool(always_ask_py='import os, sys\n\n\ndef main(argv):\n    sys.stdout.write("\\0".join(argv[:2]) + "\\0")\n    sys.stdout.flush()\n    os._exit(1)\n')
        r = q("backlog", "add", "--note", "a text", "--project", "demo")
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)


class Unread(Base):
    def test_a_file_that_cannot_be_read_refuses_what_needs_no_words(self):
        for bad in ("{", "[]", '{"schema": 1, "values": {"always_ask": {"value": "track", "since": "%s"}}}' % AT):
            self.rules(text=bad)
            r = self.q("backlog", "add")
            self.refused(r)
            self.assertIn("not understood, so any verb could be on the list", r.stderr)
            self.passed(self.q("backlog", "list"))                         # one that only reads
            self.passed(self.q("prefs", "show"))
            for verb in prefs.OWN_KEY:                                     # they refuse it themselves, with the reason
                self.passed(self.q(*verb.split(), "x", "--plan", "0" * 12))
            self.passed(self.q("backlog", "add", "--approved", "yes"))

    def test_without_the_key_no_verb_is_touched(self):
        self.rules(finish="ask")
        self.rules("demo", autonomy="ask")
        self.passed(self.q("backlog", "add", "--project", "demo"))


if __name__ == "__main__":
    unittest.main()

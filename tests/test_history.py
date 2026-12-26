#!/usr/bin/env python3
"""The history of the whole-suite runs and the review reports (lib/history.py): the append-only file (modes, no rewrite, a torn last line, the attempt
number, the cap of the logs and its exception for the latest pass of a branch), the entries against their registry files, the tolerant reader, and
the verb `qargi history` (text, --json, show, the filters, the member guard), and its figures (`stats`: each one on a written history, with the values
worked out by hand). Hermetic and fast. Run: python3 tests/test_history.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import argparse
import datetime
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, LIB)
import history as H  # noqa: E402
import history_write as W  # noqa: E402
import jsonkind as K  # noqa: E402

HEAD = "a" * 40
TREE = "b" * 40
CMD = "bash tests/run.sh -j 2"


def slurp(path):
    with open(path) as f:
        return f.read()


def load(path):
    with open(path) as f:
        return json.load(f)


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def errors(findings):
    return ["%s %s %s" % (f[0], f[1], f.message) for f in findings]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="history.")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        self.saved = os.environ.get("QARGI_STATE")
        os.environ["QARGI_STATE"] = self.state          # lib/history.py reads the state from the environment, as the verbs do

    def tearDown(self):
        if self.saved is None:
            os.environ.pop("QARGI_STATE", None)
        else:
            os.environ["QARGI_STATE"] = self.saved
        subprocess.run(["rm", "-rf", self.tmp])

    def path(self, project="demo"):
        return H.history_path(project)

    def raw(self, project="demo"):
        with open(self.path(project), "rb") as f:
            return f.read()

    def make_log(self, text="ok   fine\n"):
        p = os.path.join(self.tmp, "run.log")
        with open(p, "w") as f:
            f.write(text)
        return p

    def write_suite(self, project="demo", result="pass", head=HEAD, tree=TREE, command=CMD, env_id="", branch="feature/x", names=None, gates=None, log=True,
                    name="x", started="2026-11-27T01:02:03Z", seconds=7, verb="feature verify", host="", ended=""):
        """`history.py write suite` in this process (the state is the environment's); the failing names and the gates go through files."""
        args = ["suite", "--project", project, "--verb", verb, "--name", name, "--branch", branch, "--head", head, "--tree", tree,
                "--command=" + command, "--env-id=" + env_id, "--result", result, "--started", started, "--seconds", str(seconds), "--load-start", "0.50"]
        if log:
            args += ["--log", self.make_log()]
        if names is not None:
            n = os.path.join(self.tmp, "names")
            with open(n, "w") as f:
                f.write("".join(x + "\n" for x in names))
            args += ["--names", n]
        if gates is not None:
            g = os.path.join(self.tmp, "gates")
            with open(g, "w") as f:
                f.write("".join(json.dumps(x) + "\n" for x in gates))
            args += ["--gates", g]
        if host:
            args += ["--host", host]
        if ended:
            args += ["--ended", ended]
        rc = W.write_main(args)
        self.assertEqual(rc, 0)
        return H.read(project, warn=False)[0][-1]

    def run_cli(self, *args, cwd=None, env=None):
        p = subprocess.run([BIN, *args], capture_output=True, text=True, cwd=cwd, env=env or dict(os.environ), timeout=60)
        return p.returncode, p.stdout, p.stderr


class AppendOnly(Base):
    def test_the_directory_is_700_and_the_file_600(self):
        self.write_suite()
        self.assertEqual(mode(os.path.dirname(self.path())), 0o700)
        self.assertEqual(mode(self.path()), 0o600)
        self.assertEqual(mode(os.path.join(self.state, "suite-logs", "runs")), 0o700)

    def test_a_loose_directory_is_tightened_and_a_loose_file_too(self):
        d = os.path.dirname(self.path())
        os.makedirs(d, mode=0o755)
        os.chmod(d, 0o755)
        with open(self.path(), "w"):
            pass
        os.chmod(self.path(), 0o644)
        self.write_suite()
        self.assertEqual((mode(d), mode(self.path())), (0o700, 0o600))

    def test_an_append_never_changes_the_bytes_before_it(self):
        self.write_suite(result="fail", names=["FAIL one"])
        before = self.raw()
        inode = os.stat(self.path()).st_ino
        self.write_suite(result="pass")
        after = self.raw()
        self.assertTrue(after.startswith(before))
        self.assertGreater(len(after), len(before))
        self.assertEqual(os.stat(self.path()).st_ino, inode)        # the same file: nothing was renamed over it
        self.assertEqual(after.count(b"\n"), 2)
        self.assertTrue(after.endswith(b"\n"))

    def test_the_file_is_opened_for_append(self):
        text = slurp(os.path.join(LIB, "history.py"))
        self.assertIn("O_APPEND", text)
        self.assertIn("LOCK_EX", text)
        self.assertIn("os.fsync", text)

    def test_one_line_is_one_valid_entry(self):
        self.write_suite(result="fail", names=["FAIL: a"], gates=[{"name": "unit", "tier": "feature", "result": "fail", "seconds": 3}])
        lines = self.raw().decode().splitlines()
        self.assertEqual(len(lines), 1)
        doc = json.loads(lines[0])
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history-entry"), lines[0])), [])
        self.assertEqual((doc["schema"], doc["kind"], doc["entry_kind"], doc["project"]), (1, "qargi-history-entry", "suite", "demo"))
        self.assertRegex(doc["id"], r"^[0-9a-f]{16}$")
        self.assertEqual((doc["head"], doc["tree"], doc["command"], doc["environment_id"]), (HEAD, TREE, CMD, None))
        self.assertEqual(doc["gates"], [{"name": "unit", "result": "fail", "seconds": 3}])
        self.assertEqual((doc["failing_tests"], doc["failing_total"], doc["result"], doc["seconds"], doc["attempt"]), (["FAIL: a"], 1, "fail", 7, 1))
        self.assertEqual((doc["started"], doc["load_start"]), ("2026-11-27T01:02:03Z", "0.50"))
        self.assertRegex(doc["ended"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertTrue(doc["load_end"] is None or re.match(r"^\d+\.\d+$", doc["load_end"]))

    def test_a_link_in_the_place_of_the_file_or_the_directory_is_refused(self):
        os.makedirs(os.path.join(self.tmp, "elsewhere"))
        os.symlink(os.path.join(self.tmp, "elsewhere"), os.path.join(self.state, "history"))
        buf = io.StringIO()
        with redirect_stderr(buf):
            self.assertEqual(W.write_main(["suite", "--project", "demo", "--verb", "feature verify", "--name", "x", "--branch", "b", "--head", HEAD, "--tree", TREE,
                                           "--command=c", "--result", "pass", "--started", "2026-11-27T01:02:03Z", "--seconds", "1"]), 1)
        self.assertIn("is a link", buf.getvalue())
        self.assertEqual(os.listdir(os.path.join(self.tmp, "elsewhere")), [])

    def test_an_entry_that_breaks_its_registry_file_is_not_written(self):
        entry = {"schema": 1, "kind": "qargi-history-entry", "entry_kind": "suite", "id": "not-hex", "project": "demo", "time": "2026-11-27T01:02:03Z"}
        with self.assertRaises(H.HistoryError):
            H.append("demo", entry)
        self.assertFalse(os.path.exists(self.path()))

    def test_concurrent_appends_get_distinct_attempts(self):
        code = ("import sys; sys.path.insert(0, %r); import history_write as W; import history as H; "
                "sys.exit(W.write_main(['suite', '--project', 'demo', '--verb', 'feature verify', '--name', 'x', '--branch', 'b', '--head', %r, '--tree', %r, "
                "'--command=' + %r, '--result', 'pass', '--started', '2026-11-27T01:02:03Z', '--seconds', '1']))" % (LIB, HEAD, TREE, CMD))
        procs = [subprocess.Popen([sys.executable, "-I", "-c", code]) for _ in range(4)]
        self.assertEqual([p.wait(timeout=60) for p in procs], [0, 0, 0, 0])
        entries, skipped = H.read("demo")
        self.assertEqual(skipped, 0)
        self.assertEqual(sorted(e["attempt"] for e in entries), [1, 2, 3, 4])
        self.assertEqual(len({e["id"] for e in entries}), 4)


class Reader(Base):
    def test_a_torn_last_line_is_skipped_with_a_warning_and_never_fatal(self):
        self.write_suite()
        with open(self.path(), "ab") as f:
            f.write(b'{"schema":1,"kind":"qargi-history-entry","entry_kind":"suite","id":"0123')
        buf = io.StringIO()
        with redirect_stderr(buf):
            entries, skipped = H.read("demo")
        self.assertEqual((len(entries), skipped), (1, 1))
        self.assertIn("skipped 1 line(s)", buf.getvalue())
        quiet = io.StringIO()
        with redirect_stderr(quiet):
            H.read("demo", warn=False)
        self.assertEqual(quiet.getvalue(), "")

    def test_the_next_append_starts_a_line_of_its_own_and_keeps_the_torn_bytes(self):
        self.write_suite()
        with open(self.path(), "ab") as f:
            f.write(b'{"torn"')
        before = self.raw()
        self.write_suite(result="fail")
        after = self.raw()
        self.assertTrue(after.startswith(before))                      # nothing before the new line was touched
        self.assertEqual(after[len(before):len(before) + 1], b"\n")
        entries, skipped = H.read("demo", warn=False)
        self.assertEqual((len(entries), skipped), (2, 1))

    def test_garbage_lines_and_foreign_objects_are_skipped(self):
        good = self.write_suite()
        with open(self.path(), "ab") as f:
            f.write(b"\xff\xfe not json\n[1,2]\n{\"kind\":\"other\"}\n\n   \n")
        self.write_suite(result="fail")
        entries, skipped = H.read("demo", warn=False)
        self.assertEqual((len(entries), skipped), (2, 3))
        self.assertEqual(entries[0]["id"], good["id"])

    def test_no_file_is_no_entry(self):
        self.assertEqual(H.read("demo"), ([], 0))

    def test_select_by_kind_and_head_prefix(self):
        a = self.write_suite(head="1" * 40)
        b = self.write_suite(head="2" * 40, tree="c" * 40)
        entries = [a, b, {"entry_kind": "review", "base_sha": "2" * 40, "id": "x"}]
        self.assertEqual([e["id"] for e in H.select(entries, kind="suite")], [a["id"], b["id"]])
        self.assertEqual([e.get("id") for e in H.select(entries, head="2222")], [b["id"], "x"])
        self.assertEqual(H.select(entries, kind="review", head="1111"), [])


class Attempts(Base):
    def test_the_attempt_counts_the_earlier_runs_of_one_head_tree_and_command(self):
        self.assertEqual([self.write_suite()["attempt"] for _ in range(3)], [1, 2, 3])
        self.assertEqual(self.write_suite(head="c" * 40)["attempt"], 1)                       # another head
        self.assertEqual(self.write_suite(tree="d" * 40)["attempt"], 1)                       # another tree
        self.assertEqual(self.write_suite(command="make test")["attempt"], 1)                 # another command
        self.assertEqual(self.write_suite(env_id="e1")["attempt"], 1)                         # another environment id
        self.assertEqual(self.write_suite(env_id="e1")["attempt"], 2)
        self.assertEqual(self.write_suite(branch="feature/y")["attempt"], 4)                  # the branch is not part of it
        self.assertEqual(self.write_suite(project="other")["attempt"], 1)                     # nor does another project count
        self.assertEqual(self.write_suite(result="fail")["attempt"], 5)                       # a failed run counts as an attempt

    def test_attempt_number_ignores_review_entries(self):
        entries = [{"entry_kind": "review", "head": HEAD, "tree": TREE, "command": CMD, "environment_id": None}]
        self.assertEqual(H.attempt_number(entries, HEAD, TREE, CMD, None), 1)


class Logs(Base):
    def entries(self):
        return H.read("demo", warn=False)[0]

    def logs(self):
        d = os.path.join(self.state, "suite-logs", "runs")
        return sorted(f[:-4] for f in os.listdir(d)) if os.path.isdir(d) else []

    def test_each_run_keeps_its_log_with_mode_600(self):
        e = self.write_suite()
        self.assertEqual(e["log"], os.path.join(self.state, "suite-logs", "runs", e["id"] + ".log"))
        self.assertEqual(slurp(e["log"]), "ok   fine\n")
        self.assertEqual(mode(e["log"]), 0o600)
        self.assertIsNone(self.write_suite(log=False)["log"])

    def test_the_newest_20_logs_stay_and_the_oldest_are_removed_as_entries_are_appended(self):
        ids = [self.write_suite(result="fail", head="%040x" % i, branch="feature/x")["id"] for i in range(23)]
        self.assertEqual(self.logs(), sorted(ids[3:]))
        self.assertEqual(len(self.entries()), 23)                                             # the entries stay: only the logs are pruned
        self.assertTrue(all(e["log"] for e in self.entries()))

    def test_the_log_of_the_latest_pass_of_a_branch_is_never_pruned(self):
        kept = self.write_suite(result="pass", head="1" * 40, branch="feature/a")["id"]       # the oldest, and the latest pass of feature/a
        older = self.write_suite(result="pass", head="2" * 40, branch="feature/b")["id"]      # a pass that a later pass of its branch replaces
        newer = self.write_suite(result="pass", head="3" * 40, branch="feature/b")["id"]
        failed = [self.write_suite(result="fail", head="%040x" % (10 + i), branch="feature/c")["id"] for i in range(21)]
        logs = self.logs()
        self.assertIn(kept, logs)                                   # outside the newest 20, but the latest pass of its branch
        self.assertIn(newer, logs)
        self.assertNotIn(older, logs)                               # outside the newest 20, and a later pass of its branch exists
        self.assertEqual(sorted(set(logs) - {kept, newer}), sorted(failed[1:]))     # the newest 20 are the failures but the first
        self.assertEqual(len(logs), 22)                                              # and the latest pass of each of two branches besides

    def test_a_removed_log_does_not_fail_the_next_append(self):
        first = self.write_suite()
        os.unlink(first["log"])
        self.write_suite()
        self.assertEqual(len(self.entries()), 2)

    def test_only_logs_below_the_runs_directory_are_removed_whatever_the_entry_says(self):
        victim = os.path.join(self.tmp, "victim.log")
        with open(victim, "w"):
            pass
        entry = {"schema": 1, "kind": "qargi-history-entry", "entry_kind": "suite", "id": "0" * 16, "project": "demo", "time": "2026-11-27T01:02:03Z",
                 "result": "fail", "branch": "b", "log": victim}
        os.makedirs(os.path.dirname(H.history_path("demo")), mode=0o700, exist_ok=True)
        with open(H.history_path("demo"), "ab") as f:
            f.write((H.dumps(entry) + "\n").encode())
        for i in range(H.KEEP_LOGS):
            self.write_suite(result="fail", head="%040x" % i)
        self.assertTrue(os.path.exists(victim))


class Suite(Base):
    def test_the_failing_names_are_capped_at_200_and_counted(self):
        names = ["FAIL case %d" % i for i in range(250)]
        e = self.write_suite(result="fail", names=names)
        self.assertEqual((len(e["failing_tests"]), e["failing_total"], e["failing_tests"][0], e["failing_tests"][-1]), (200, 250, "FAIL case 0", "FAIL case 199"))

    def test_the_failing_names_may_come_on_standard_input(self):
        code = ("import sys; sys.path.insert(0, %r); import history_write as W; import history as H; "
                "sys.exit(W.write_main(['suite', '--project', 'demo', '--verb', 'release verify', '--name', '1.0.0', '--branch', 'release/1.0.0', '--head', %r, '--tree', %r, "
                "'--command=c', '--result', 'fail', '--started', '2026-11-27T01:02:03Z', '--seconds', '1', '--names', '-']))" % (LIB, HEAD, TREE))
        p = subprocess.run([sys.executable, "-I", "-c", code], input="FAIL one\n--- FAIL: two (0.00s)\n\n", universal_newlines=True, capture_output=True, timeout=60)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        e = H.read("demo", warn=False)[0][-1]
        self.assertEqual((e["failing_tests"], e["failing_total"], e["verb"], e["name"]), (["FAIL one", "--- FAIL: two (0.00s)"], 2, "release verify", "1.0.0"))

    def test_a_long_name_is_cut(self):
        e = self.write_suite(result="fail", names=["FAIL " + "x" * 1000])
        self.assertEqual(len(e["failing_tests"][0]), H.MAX_NAME)

    def test_gates_keep_their_order_and_a_gate_that_did_not_run_has_no_seconds(self):
        e = self.write_suite(result="fail", gates=[{"name": "lint", "tier": "feature", "result": "pass", "seconds": 2}, {"name": "unit", "tier": "feature", "result": "fail", "seconds": 9},
                                                   {"name": "slow", "tier": "release", "result": "not run"}, {"name": "ci", "tier": "release", "result": "covered by unit"}])
        self.assertEqual([(g["name"], g["result"], g["seconds"]) for g in e["gates"]],
                         [("lint", "pass", 2), ("unit", "fail", 9), ("slow", "not run", None), ("ci", "covered by unit", None)])

    def test_an_interrupted_run_is_an_entry_too(self):
        e = self.write_suite(result="interrupted")
        self.assertEqual(e["result"], "interrupted")

    def test_the_load_average_is_text_or_null(self):
        self.assertTrue(H.load_average() is None or re.match(r"^\d+\.\d+$", H.load_average()))
        self.assertEqual(self.write_suite()["load_start"], "0.50")


class Review(Base):
    def facts(self, **over):
        d = {"verdict": "accept", "report_sha256": "f" * 64, "tests_run": None}
        d.update(over)
        p = os.path.join(self.tmp, "facts.json")
        with open(p, "w") as f:
            json.dump(d, f)
        return p

    def write_review(self, facts=None, runtime="", model="m1", profile="advisor"):
        args = ["review", "--project", "demo", "--run", "qargi.abc123", "--slug", "check-it", "--facts", facts or self.facts(), "--base", "develop",
                "--base-sha", "1" * 40, "--role", "review", "--class", "read-only", "--profile=" + profile, "--runtime=" + runtime,
                "--model=" + model]
        self.assertEqual(W.write_main(args), 0)
        return H.read("demo", warn=False)[0][-1]

    def test_a_review_entry_holds_the_verdict_the_hash_and_the_registry_facts_but_no_text(self):
        e = self.write_review()
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history-entry"), json.dumps(e))), [])
        self.assertEqual((e["entry_kind"], e["run"], e["slug"], e["verdict"], e["report_sha256"], e["base"], e["base_sha"]),
                         ("review", "qargi.abc123", "check-it", "accept", "f" * 64, "develop", "1" * 40))
        self.assertEqual((e["role"], e["class"], e["profile"], e["runtime"], e["model"], e["vendor"], e["tests_run"]),
                         ("review", "read-only", "advisor", "unknown", "m1", None, None))
        self.assertNotIn("report", e)

    def test_what_the_registry_does_not_record_is_written_as_unknown(self):
        e = self.write_review(runtime="", model="", profile="")
        self.assertEqual((e["profile"], e["runtime"], e["model"], e["vendor"]), ("unknown", "unknown", "unknown", None))
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history-entry"), json.dumps(e))), [])

    def test_show_names_the_profile_the_runtime_and_the_model(self):
        e = self.write_review(runtime="no-such-runtime")
        lines = H.show_text(e).splitlines()
        i = lines.index("profile: advisor")
        self.assertEqual(lines[i:i + 3], ["profile: advisor", "runtime: no-such-runtime", "model: m1"])

    def test_an_entry_without_the_fields_is_read_as_unknown_and_left_as_it_is(self):
        e = self.write_review()
        for stored in ({k: v for k, v in e.items() if k not in ("profile", "runtime", "model")}, dict({k: v for k, v in e.items() if k != "profile"}, runtime=None, model=None)):
            with self.subTest(stored=sorted(stored)):
                before = dict(stored)
                self.assertEqual(errors(K.validate(K.registry_path("qargi-history-entry"), json.dumps(stored))), [])
                lines = H.show_text(stored).splitlines()
                for want in ("profile: unknown", "runtime: unknown", "model: unknown"):
                    self.assertEqual(lines.count(want), 1, lines)
                self.assertEqual(stored, before)

    def test_a_suite_entry_shows_no_profile_runtime_or_model(self):
        text = H.show_text(self.write_suite(name="alpha", head="1" * 40, tree="2" * 40, result="pass", seconds=3))
        for name in ("profile", "runtime", "model"):
            self.assertNotIn(name + ":", text)

    def test_tests_run_is_kept_as_a_list_of_names_or_a_count(self):
        self.assertEqual(self.write_review(self.facts(tests_run=["python3 tests/test_x.py", "bash t.sh"]))["tests_run"], ["python3 tests/test_x.py", "bash t.sh"])
        self.assertEqual(self.write_review(self.facts(tests_run=12))["tests_run"], 12)
        self.assertIsNone(self.write_review(self.facts(tests_run={"a": 1}))["tests_run"])
        self.assertIsNone(self.write_review(self.facts(tests_run=True))["tests_run"])

    def test_the_vendor_is_the_family_the_descriptor_gives(self):
        import provider as P
        named = [n for n in P.names(P.PROVIDERS) if "local" in P.surfaces_of(n) and isinstance(P.definition(n, "local", root=P.PROVIDERS).get("family"), str)]
        self.assertTrue(named)
        want = P.definition(named[0], "local").get("family")
        self.assertEqual(self.write_review(runtime=named[0])["vendor"], want)
        self.assertIsNone(self.write_review(runtime="no-such-runtime")["vendor"])

    def signed(self, verdict="accept", head="1" * 40, cls="read-only", base_sha="1" * 40, began="3" * 40):
        a = argparse.Namespace(facts=self.facts(verdict=verdict), run="r", slug="s", base="feature/x", base_sha=base_sha, role="review", cls=cls, profile="advisor", runtime="", model="")
        return H.review_entry("demo", a, signoff={"head": head, "tree": "2" * 40, "base": began, "ci_files": ["a.yml"]})

    def test_the_mark_of_a_sign_off_is_only_for_an_accept_of_a_read_only_review_at_its_own_head(self):
        e = self.signed()
        self.assertEqual(e["signoff"], {"head": "1" * 40, "tree": "2" * 40, "base": "3" * 40, "ci_files": ["a.yml"]})
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history-entry"), json.dumps(e))), [])
        self.assertIn("accept (sign-off)", H.table([e]))
        for bad in ({"verdict": "revise"}, {"head": "3" * 40}, {"cls": "write"}, {"base_sha": ""}, {"began": None}):
            with self.subTest(bad=bad), self.assertRaises(H.HistoryError):
                self.signed(**bad)

    def test_an_entry_of_review_check_has_no_mark(self):
        e = self.write_review()
        self.assertNotIn("signoff", e)
        self.assertNotIn("sign-off", H.table([e]))

    def test_facts_that_are_not_a_verdict_and_a_hash_write_nothing(self):
        for bad in ({"verdict": "maybe", "report_sha256": "f" * 64}, {"verdict": "accept", "report_sha256": "xyz"}):
            buf = io.StringIO()
            with redirect_stderr(buf):
                self.assertEqual(W.write_main(["review", "--project", "demo", "--run", "r", "--slug", "s", "--facts", self.facts(**bad)]), 1)
            self.assertIn("no entry was written", buf.getvalue())
        self.assertFalse(os.path.exists(self.path()))


class Verb(Base):
    """qargi history, through bin/qargi: the text table, --json against the kind, show, the filters and the exit statuses."""

    def populate(self):
        self.a = self.write_suite(name="alpha", head="1a2b3c4d" + "0" * 32, tree="9f8e7d6c" + "0" * 32, result="pass", seconds=30)
        self.b = self.write_suite(name="alpha", head="1a2b3c4d" + "0" * 32, tree="9f8e7d6c" + "0" * 32, result="fail", seconds=41, names=["FAIL: a case", "--- FAIL: TestB (0.00s)"])
        facts = os.path.join(self.tmp, "facts.json")
        with open(facts, "w") as f:
            json.dump({"verdict": "revise", "report_sha256": "e" * 64, "tests_run": ["python3 tests/test_x.py"]}, f)
        self.assertEqual(W.write_main(["review", "--project", "demo", "--run", "qargi.zzz999", "--slug", "look", "--facts", facts, "--base", "develop",
                                       "--base-sha", "7a0be12" + "0" * 33, "--role", "review", "--class", "read-only", "--runtime=", "--model=m"]), 0)
        self.c = H.read("demo", warn=False)[0][-1]
        self.d = self.write_suite(name="beta", head="5c5c5c5c" + "0" * 32, tree="aaaaaaaa" + "0" * 32, result="pass", seconds=5)

    def test_the_text_is_newest_first_with_the_columns_of_the_table(self):
        self.populate()
        rc, out, err = self.run_cli("history", "--project", "demo")
        self.assertEqual((rc, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0].split(), ["TIME", "KIND", "NAME", "HEAD", "TREE", "RESULT", "SECONDS", "ATTEMPT", "ID"])
        rows = [l.split() for l in lines[1:]]
        self.assertEqual([r[-1] for r in rows], [self.d["id"], self.c["id"], self.b["id"], self.a["id"]])          # newest first
        self.assertEqual(rows[0][1:8], ["suite", "beta", "5c5c5c5c", "aaaaaaaa", "pass", "5", "1"])
        self.assertEqual(rows[1][1:8], ["review", "look", "7a0be120", "-", "revise", "-", "-"])
        self.assertEqual(rows[2][1:8], ["suite", "alpha", "1a2b3c4d", "9f8e7d6c", "fail", "41", "2"])
        self.assertEqual(rows[3][1:8], ["suite", "alpha", "1a2b3c4d", "9f8e7d6c", "pass", "30", "1"])
        self.assertTrue(all(re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", r[0]) for r in rows))

    def test_the_filters(self):
        self.populate()
        ids = lambda *args: [l.split()[-1] for l in self.run_cli("history", "--project", "demo", *args)[1].splitlines()[1:]]
        self.assertEqual(ids("--kind", "review"), [self.c["id"]])
        self.assertEqual(ids("--kind", "suite"), [self.d["id"], self.b["id"], self.a["id"]])
        self.assertEqual(ids("--head", "1a2b"), [self.b["id"], self.a["id"]])
        self.assertEqual(ids("--head", "7a0b"), [self.c["id"]])                 # the base of a review entry counts as its head
        self.assertEqual(ids("--head", "1a2b", "--kind", "review"), [])
        self.assertEqual(ids("--base", "develop"), [self.c["id"]])                # the base branch of a review entry, the whole name
        self.assertEqual(ids("--base", "dev"), [])
        self.assertEqual(ids("--base", "develop", "--limit", "1"), [self.c["id"]])   # the filter comes before the limit, though a newer entry follows
        rc, out, _ = self.run_cli("history", "--project", "demo", "--limit", "1")
        self.assertEqual((rc, out.count("\n")), (0, 3))
        self.assertIn("(3 more; --limit N shows more)", out)

    def test_no_entry_is_a_line_and_exit_0(self):
        rc, out, err = self.run_cli("history", "--project", "demo")
        self.assertEqual((rc, out, err), (0, "no history entry of demo\n", ""))
        self.populate()
        rc, out, _ = self.run_cli("history", "--project", "demo", "--head", "ffff")
        self.assertEqual((rc, out), (0, "no history entry of demo matches\n"))

    def test_json_is_one_document_of_the_kind_qargi_history(self):
        self.populate()
        rc, out, err = self.run_cli("history", "--project", "demo", "--json")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history"), out)), [])
        doc = json.loads(out)
        self.assertEqual((doc["schema"], doc["kind"], doc["project"], doc["matched"], doc["skipped"]), (1, "qargi-history", "demo", 4, 0))
        self.assertEqual([e["id"] for e in doc["entries"]], [self.d["id"], self.c["id"], self.b["id"], self.a["id"]])
        self.assertEqual(doc["entries"][2]["failing_tests"], ["FAIL: a case", "--- FAIL: TestB (0.00s)"])
        self.assertEqual(doc["entries"][1]["tests_run"], ["python3 tests/test_x.py"])
        self.assertTrue(out.endswith("}\n") and out.count("\n") > 10)
        rc, out, _ = self.run_cli("history", "--project", "demo", "--json", "--kind", "suite", "--limit", "2")
        doc = json.loads(out)
        self.assertEqual((rc, doc["matched"], len(doc["entries"])), (0, 3, 2))

    def test_json_with_nothing_to_list_is_still_a_document(self):
        rc, out, _ = self.run_cli("history", "--project", "demo", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history"), out)), [])
        self.assertEqual((json.loads(out)["entries"], json.loads(out)["matched"]), ([], 0))

    def test_an_unreadable_line_is_counted_and_warned_about(self):
        self.populate()
        with open(self.path(), "ab") as f:
            f.write(b'{"torn":')
        rc, out, err = self.run_cli("history", "--project", "demo", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual((json.loads(out)["skipped"], json.loads(out)["matched"]), (1, 4))
        self.assertIn("skipped 1 line(s)", err)
        rc, out, err = self.run_cli("history", "--project", "demo")
        self.assertEqual(rc, 0)
        self.assertIn("skipped 1 line(s)", err)

    def test_a_document_that_fails_its_registry_file_is_exit_70_and_prints_nothing(self):
        os.makedirs(os.path.dirname(self.path()), mode=0o700)
        with open(self.path(), "w") as f:
            f.write(json.dumps({"schema": 1, "kind": "qargi-history-entry", "entry_kind": "suite", "id": "0123456789abcdef", "project": "demo",
                                "time": "2026-11-27T01:02:03Z", "seconds": "slow"}) + "\n")
        rc, out, err = self.run_cli("history", "--project", "demo", "--json")
        self.assertEqual((rc, out), (70, ""))
        self.assertIn("a defect of qargi", err)
        rc, out, _ = self.run_cli("history", "--project", "demo")                  # the text form does not go through the registry file
        self.assertEqual(rc, 0)

    def test_show_prints_every_field_and_with_json_the_entry_as_stored(self):
        self.populate()
        rc, out, err = self.run_cli("history", "show", self.b["id"][:6], "--project", "demo")
        self.assertEqual((rc, err), (0, ""))
        for want in ("id: " + self.b["id"], "entry_kind: suite", "verb: feature verify", "name: alpha", "result: fail", "attempt: 2", "head: 1a2b3c4d",
                     "command: " + CMD, "environment_id: -", "gates:" if self.b["gates"] else "failing tests: 2", "  FAIL: a case", "  --- FAIL: TestB (0.00s)"):
            self.assertIn(want, out)
        rc, out, _ = self.run_cli("history", "show", self.b["id"], "--project", "demo", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), self.b)
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history-entry"), out)), [])
        rc, out, _ = self.run_cli("history", "show", self.c["id"], "--project", "demo")
        self.assertIn("verdict: revise", out)
        self.assertIn("report_sha256: " + "e" * 64, out)
        self.assertIn("tests_run: python3 tests/test_x.py", out)

    def test_show_says_that_a_pruned_log_is_gone(self):
        e = self.write_suite()
        rc, out, _ = self.run_cli("history", "show", e["id"], "--project", "demo")
        self.assertIn("log: " + e["log"] + "\n", out)
        os.unlink(e["log"])
        rc, out, _ = self.run_cli("history", "show", e["id"], "--project", "demo")
        self.assertIn("log: " + e["log"] + " (the file is gone)\n", out)
        rc, out, _ = self.run_cli("history", "show", e["id"], "--project", "demo", "--json")
        self.assertEqual(json.loads(out)["log"], e["log"])

    def test_show_names_the_whole_range_of_an_id_prefix(self):
        rc, _, err = self.run_cli("history", "show", "abc", "--project", "demo")
        self.assertEqual(rc, 2)
        self.assertIn("4 to 64 digits", err)

    def test_show_escapes_control_characters_of_a_test_name(self):
        e = self.write_suite(result="fail", names=["FAIL \x1b[31mred\x1b[0m"])
        rc, out, _ = self.run_cli("history", "show", e["id"], "--project", "demo")
        self.assertEqual(rc, 0)
        self.assertNotIn("\x1b", out)
        self.assertIn("FAIL \\x1b[31mred\\x1b[0m", out)

    def test_show_of_no_entry_or_of_two_is_exit_1(self):
        self.populate()
        rc, out, err = self.run_cli("history", "show", "ffffffff", "--project", "demo")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("no history entry of demo has the id ffffffff", err)
        os.makedirs(os.path.dirname(self.path()), mode=0o700, exist_ok=True)
        with open(self.path(), "a") as f:
            for tail in ("1" * 12, "2" * 12):
                f.write(json.dumps({"schema": 1, "kind": "qargi-history-entry", "entry_kind": "review", "id": "abcd" + tail, "project": "demo", "time": "2026-11-27T01:02:03Z"}) + "\n")
        rc, out, err = self.run_cli("history", "show", "abcd", "--project", "demo")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("2 history entries of demo start with abcd", err)

    def test_a_wrong_call_is_exit_2(self):
        for args in (["--limit", "0"], ["--limit", "1001"], ["--limit", "x"], ["--kind", "other"], ["--head", "zz"], ["--head", "abc"], ["show"], ["show", "xyz"], ["show", "abcd", "--kind", "suite"],
                     ["bogus"], ["abcd", "show"], ["--base", ""], ["--base", "a\nb"], ["--base", "x" * 301], ["show", "abcd", "--base", "develop"]):
            rc, out, err = self.run_cli("history", "--project", "demo", *args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertTrue(err.strip(), args)

    def test_without_a_project_it_says_so(self):
        rc, out, err = self.run_cli("history", cwd=self.tmp)
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("name a project with --project P", err)

    def test_the_project_is_the_one_in_effect(self):
        self.populate()
        os.makedirs(os.path.join(os.environ["QARGI_CONF"], "projects"), exist_ok=True)
        env = dict(os.environ, QARGI_PROJECT="demo")
        rc, out, _ = self.run_cli("history", "--kind", "review", env=env)
        self.assertEqual((rc, len(out.splitlines())), (0, 2))

    def test_the_help_forms(self):
        for args in (["history", "--help"], ["history", "show", "--help"], ["history", "-h"], ["help", "history"]):
            rc, out, _ = self.run_cli(*args)
            self.assertEqual(rc, 0, args)
            self.assertIn("qargi history", out)
            self.assertIn("evidence", out)
        rc, out, _ = self.run_cli("help", "json", "qargi-history-entry")
        self.assertEqual(rc, 0)
        self.assertIn("Printed by: qargi history show ID --json on stdout.", out)

    def test_it_writes_nothing(self):
        self.populate()
        before = {}
        for d, _, files in os.walk(self.state):
            for f in files:
                p = os.path.join(d, f)
                before[p] = (os.stat(p).st_mtime_ns, os.stat(p).st_size)
        for args in (["history", "--project", "demo"], ["history", "--project", "demo", "--json"], ["history", "show", self.a["id"], "--project", "demo"]):
            self.run_cli(*args)
        after = {}
        for d, _, files in os.walk(self.state):
            for f in files:
                p = os.path.join(d, f)
                after[p] = (os.stat(p).st_mtime_ns, os.stat(p).st_size)
        self.assertEqual(before, after)


C1 = "bash tests/run.sh -j 2"
C2 = "make test"
E1 = "5e5e5e5e5e5e"


def sid(n):
    return "%016x" % n


def head(n):
    return "e" + ("%x" % n) * 39


def tree(n):
    return "f" + ("%x" % n) * 39


def plus(started, seconds):
    t = datetime.datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ") + datetime.timedelta(seconds=seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def sfx(n, name, h, t, result, started, seconds, qw=0, gates=(), verb="feature verify", cmd=C1, env=E1, drop=()):
    """A suite entry as the verbs write it, with the fields set that the figures read (the head number h and the tree number t make the commit and tree ids)."""
    ended = plus(started, seconds)
    e = {"schema": 1, "kind": "qargi-history-entry", "entry_kind": "suite", "id": sid(n), "project": "demo", "time": ended, "verb": verb, "name": name,
         "branch": "feature/" + name, "head": head(h), "tree": tree(t), "command": cmd, "environment_id": env,
         "gates": [{"name": g[0], "result": g[1], "seconds": g[2]} for g in gates], "result": result, "started": started, "ended": ended,
         "seconds": seconds, "queue_wait_s": qw, "failing_tests": [], "failing_total": 0, "load_start": None, "load_end": None, "attempt": 1, "log": None}
    for k in drop:
        del e[k]
    return e


# One history, worked out by hand (the numbers are in the tests below). File order is time order; id 13 repeats id 2, the first of the two counts.
#  n  verb             name   head tree cmd env  result       started               s     queue  gates
MAIN = [
    sfx(1, "alpha", 1, 1, "pass", "2026-12-01T10:00:00Z", 600, 60, [("lint", "pass", 10), ("unit", "pass", 590)]),
    sfx(2, "alpha", 2, 2, "fail", "2026-12-01T11:00:00Z", 1200, 0, [("lint", "pass", 10), ("unit", "fail", 1190)]),
    sfx(3, "alpha", 2, 2, "fail", "2026-12-02T09:00:00Z", 1800, 120, [("lint", "pass", 20), ("unit", "fail", 1780)]),
    sfx(4, "alpha", 2, 2, "pass", "2026-12-02T12:00:00Z", 1800, 0, [("lint", "pass", 30), ("unit", "pass", 1770)]),
    sfx(5, "alpha", 3, 3, "pass", "2026-12-03T00:00:00Z", 3600, 0, [("lint", "pass", 10), ("unit", "pass", 3590)]),
    sfx(6, "beta", 4, 4, "fail", "2026-12-03T13:00:00Z", 900, 30, [("unit", "pass", 700), ("lint", "fail", 200)]),
    sfx(7, "beta", 4, 4, "interrupted", "2026-12-03T14:00:00Z", 300, 0, [("lint", "pass", 10), ("unit", "not run", None)]),
    sfx(8, "beta", 4, 4, "interrupted", "2026-12-03T15:00:00Z", 100, 0),
    sfx(9, "beta", 5, 5, "interrupted", "2026-12-03T16:00:00Z", 200, 0),
    sfx(10, "beta", 6, 4, "pass", "2026-12-03T17:00:00Z", 1500, 0, [("lint", "pass", 20), ("unit", "pass", 1480)]),
    sfx(11, "1.0", 3, 3, "pass", "2026-12-04T08:00:00Z", 7200, 0, verb="release verify", cmd=C2, env=None),
    sfx(12, "1.0", 8, 8, "pass", "2026-12-05T08:00:00Z", 3600, 300, verb="release verify", cmd=C2, env=None),
    dict(sfx(2, "alpha", 2, 2, "pass", "2026-12-06T08:00:00Z", 99999, 777)),                    # the id of the second entry again: left out
    sfx(14, "old", 9, 9, "pass", "2026-11-30T08:00:00Z", 50, drop=("tree", "environment_id", "gates", "queue_wait_s")),     # an entry of an older version
]
MAIN.insert(0, MAIN.pop(-1))          # the old one is the oldest: first in the file, the repeat stays last


class Stats(Base):
    """qargi history stats: each figure on written fixtures, with the values worked out by hand."""

    def put(self, entries, raw=()):
        """Writes the file as the verbs would have left it: the entries in order, then the raw lines."""
        path = self.path()
        d = os.path.dirname(path)
        os.makedirs(d, mode=0o700, exist_ok=True)
        with open(path, "wb") as f:
            for e in entries:
                f.write(H.dumps(e).encode() + b"\n")
            for line in raw:
                f.write(line)
        os.chmod(path, 0o600)

    def stats(self, *args, entries=None):
        if entries is not None:
            self.put(entries)
        rc, out, err = self.run_cli("history", "stats", "--project", "demo", "--json", *args)
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history-stats"), out)), [])
        return json.loads(out)

    def text(self, *args, entries=None):
        if entries is not None:
            self.put(entries)
        rc, out, err = self.run_cli("history", "stats", "--project", "demo", *args)
        self.assertEqual((rc, err), (0, ""), out)
        return out

    def test_the_fixture_entries_are_valid_entries_of_their_kind(self):
        reg = K.registry_path("qargi-history-entry")
        for e in MAIN:
            self.assertEqual(errors(K.validate(reg, H.dumps(e))), [], e["id"])

    def test_the_results_the_queue_wait_and_the_counts(self):
        d = self.stats(entries=MAIN)
        self.assertEqual((d["schema"], d["kind"], d["project"], d["since"], d["skipped"]), (1, "qargi-history-stats", "demo", None, 0))
        self.assertEqual((d["suite_entries"], d["duplicate_ids"]), (13, 1))
        # pass: 50 600 1500 1800 3600 3600 7200 (7 runs, 18350 s, 4th of 7 is 1800); fail: 900 1200 1800 (3900 s, 2nd is 1200);
        # interrupted: 100 200 300 (600 s, 2nd is 200); all 13 sorted, the 7th is 1200, and 18350 + 3900 + 600 = 22850 s
        self.assertEqual(d["results"], {"total": {"runs": 13, "seconds": 22850, "median_seconds": 1200},
                                        "pass": {"runs": 7, "seconds": 18350, "median_seconds": 1800},
                                        "fail": {"runs": 3, "seconds": 3900, "median_seconds": 1200},
                                        "interrupted": {"runs": 3, "seconds": 600, "median_seconds": 200}})
        # 60 + 120 + 30 + 300 s on the 12 entries that have the field; the old entry has none
        self.assertEqual(d["queue_wait"], {"seconds": 510, "runs": 12})

    def test_each_verb_and_name_with_the_most_hours_first(self):
        d = self.stats(entries=MAIN)
        self.assertEqual(d["names"], [
            {"verb": "release verify", "name": "1.0", "runs": 2, "passes": 2, "fails": 0, "interruptions": 0, "seconds": 10800},
            {"verb": "feature verify", "name": "alpha", "runs": 5, "passes": 3, "fails": 2, "interruptions": 0, "seconds": 9000},
            {"verb": "feature verify", "name": "beta", "runs": 5, "passes": 1, "fails": 1, "interruptions": 3, "seconds": 3000},
            {"verb": "feature verify", "name": "old", "runs": 1, "passes": 1, "fails": 0, "interruptions": 0, "seconds": 50}])
        self.assertEqual(sum(n["seconds"] for n in d["names"]), d["results"]["total"]["seconds"])

    def test_superseded_passes_and_two_names_with_one_head(self):
        d = self.stats(entries=MAIN)
        # alpha passed on heads 1, 2, 3: the first two cannot have been the last (600 + 1800 s). The release 1.0 passed on head 3, the head of alpha's
        # last pass, and then on head 8: its first pass is superseded (7200 s), alpha's last pass is not touched by the release that shares its head.
        # beta has one pass and old one: neither is.
        self.assertEqual(d["superseded_passes"], {"passes": 3, "seconds": 9600})

    def test_a_pass_is_superseded_by_a_later_pass_on_another_head_only(self):
        entries = [sfx(1, "a", 1, 1, "pass", "2026-12-01T10:00:00Z", 100), sfx(2, "a", 1, 1, "pass", "2026-12-01T11:00:00Z", 200),
                   sfx(3, "b", 1, 1, "pass", "2026-12-01T12:00:00Z", 400), sfx(4, "a", 2, 2, "pass", "2026-12-01T13:00:00Z", 800),
                   sfx(5, "a", 1, 1, "pass", "2026-12-01T14:00:00Z", 1600), sfx(6, "c", 1, 1, "pass", "2026-12-01T15:00:00Z", 3200),
                   sfx(7, "c", 1, 1, "pass", "2026-12-01T16:00:00Z", 6400)]
        d = self.stats(entries=entries)
        # a: heads 1, 1, 2, 1. The passes before the last one on another head are superseded: the first two (head 1, then 2 follows) and the
        # one on head 2 (head 1 follows) = 100 + 200 + 800 s; the last pass of a and b's only pass stay, and so do the two passes of c on one head.
        self.assertEqual(d["superseded_passes"], {"passes": 3, "seconds": 1100})

    def test_reruns_of_a_key_that_had_a_fail_by_head_and_by_tree(self):
        d = self.stats(entries=MAIN)
        # by head, key (head, tree, command, environment id): head 2 failed in 2 and 3, so 3 (fail) and 4 (pass) are reruns; head 4 failed in 6, so 7 and
        # 8 (interrupted) are reruns: 4 reruns, 1 passed. By tree, key (tree, command, environment id): the same four, and 10, which ran another head
        # of tree 4 after the fail of 6 and passed: 5 reruns, 2 passed. The old entry has no tree and no environment id: left out of both.
        self.assertEqual(d["reruns"], {"by_head": {"runs": 4, "passed": 1}, "by_tree": {"runs": 5, "passed": 2}})
        self.assertEqual((d["without"]["reruns_head"], d["without"]["reruns_tree"]), (1, 1))

    def test_a_pass_before_the_fail_of_its_key_is_no_rerun(self):
        entries = [sfx(1, "a", 1, 1, "pass", "2026-12-01T10:00:00Z", 100), sfx(2, "a", 1, 1, "fail", "2026-12-01T11:00:00Z", 100),
                   sfx(3, "a", 1, 1, "pass", "2026-12-01T12:00:00Z", 100, cmd="other"), sfx(4, "a", 1, 1, "pass", "2026-12-01T13:00:00Z", 100, env=None)]
        d = self.stats(entries=entries)
        # the pass before the fail, the other command and the other environment id are other keys; only the fail itself opens one
        self.assertEqual(d["reruns"], {"by_head": {"runs": 0, "passed": 0}, "by_tree": {"runs": 0, "passed": 0}})

    def test_heads_with_more_than_one_interruption(self):
        d = self.stats(entries=MAIN)
        self.assertEqual(d["interrupted_heads"], [{"head": head(4), "interruptions": 2}])      # head 5 was interrupted once
        entries = MAIN + [sfx(20, "beta", 5, 5, "interrupted", "2026-12-06T10:00:00Z", 10), sfx(21, "beta", 5, 5, "interrupted", "2026-12-06T11:00:00Z", 10),
                          sfx(22, "beta", 5, 5, "interrupted", "2026-12-06T12:00:00Z", 10)]
        self.assertEqual(self.stats(entries=entries)["interrupted_heads"], [{"head": head(5), "interruptions": 4}, {"head": head(4), "interruptions": 2}])

    def test_the_passes_of_each_command_and_environment_id(self):
        d = self.stats(entries=MAIN)
        # C1 and E1: passes of 600, 1800, 3600 and 1500 s (file order). Sorted 600 1500 1800 3600: the 2nd is the median (1500) and the 4th the
        # 90th percentile (ceil(0.9 * 4) = 4th = 3600); the last three are 1800, 3600, 1500. C2 without environment: 7200 then 3600 s, sorted
        # 3600 7200: the 1st is the median (3600), the 2nd the 90th percentile (7200). The old pass has no environment id: left out.
        self.assertEqual(d["commands"], [
            {"command": C1, "environment_id": E1, "passes": 4, "median_seconds": 1500, "p90_seconds": 3600, "last_seconds": [1800, 3600, 1500]},
            {"command": C2, "environment_id": None, "passes": 2, "median_seconds": 3600, "p90_seconds": 7200, "last_seconds": [7200, 3600]}])
        self.assertEqual(d["without"]["commands"], 1)

    def test_nearest_rank_percentiles_are_values_of_the_list(self):
        for n, (median, p90) in {1: (10, 10), 2: (10, 20), 3: (20, 30), 4: (20, 40), 9: (50, 90), 10: (50, 90), 11: (60, 100)}.items():
            entries = [sfx(i, "a", i, i, "pass", "2026-12-01T10:00:00Z", 10 * i) for i in range(1, n + 1)]
            c = self.stats(entries=entries)["commands"][0]
            self.assertEqual((n, c["median_seconds"], c["p90_seconds"], c["last_seconds"]), (n, median, p90, [10 * i for i in range(max(1, n - 2), n + 1)]))

    def test_each_gate_and_the_fails_of_a_gate_that_ran_after_a_slower_one(self):
        d = self.stats(entries=MAIN)
        # lint: 7 passes (10 10 20 30 10 10 20 s) and 1 fail (200 s); sorted 10 10 10 10 20 20 30 200, the 4th of 8 is 10. unit: passes 590 1770 3590 700
        # 1480 s, fails 1190 1780 s; sorted 590 700 1190 1480 1770 1780 3590, the 4th of 7 is 1480; its `not run` in entry 7 is no figure.
        # Entry 6 ran unit (700 s) and then failed lint after 200 s: a late fail with 700 s before it. The fails of unit came after a lint of 10 or 20 s.
        self.assertEqual(d["gates"], [
            {"name": "lint", "passes": 7, "fails": 1, "median_seconds": 10, "late_fails": 1, "late_seconds_before": 700},
            {"name": "unit", "passes": 5, "fails": 2, "median_seconds": 1480, "late_fails": 0, "late_seconds_before": 0}])
        self.assertEqual(d["late_gate_fails"], {"fails": 1, "seconds_before": 700})
        self.assertEqual((d["without"]["gates"], d["without"]["gate_rows"], d["without"]["gate_seconds"]), (1, 0, 0))

    def test_a_late_fail_needs_a_strictly_slower_gate_before_it(self):
        entries = [sfx(1, "a", 1, 1, "fail", "2026-12-01T10:00:00Z", 100, gates=[("slow", "pass", 50), ("fast", "fail", 50)]),         # as slow: not late
                   sfx(2, "a", 2, 2, "fail", "2026-12-01T11:00:00Z", 100, gates=[("slow", "pass", 51), ("fast", "fail", 50)]),         # one second slower: late
                   sfx(3, "a", 3, 3, "fail", "2026-12-01T12:00:00Z", 100, gates=[("one", "pass", 5), ("slow", "pass", 60), ("fast", "fail", 20)])]   # late, 65 s before
        d = self.stats(entries=entries)
        self.assertEqual(d["late_gate_fails"], {"fails": 2, "seconds_before": 51 + 65})
        by = {g["name"]: g for g in d["gates"]}
        self.assertEqual((by["fast"]["fails"], by["fast"]["late_fails"], by["fast"]["late_seconds_before"]), (3, 2, 116))
        self.assertEqual((by["slow"]["passes"], by["slow"]["median_seconds"]), (3, 51))

    def test_gate_rows_and_seconds_that_are_missing_are_counted_not_guessed(self):
        e = sfx(1, "a", 1, 1, "fail", "2026-12-01T10:00:00Z", 100, gates=[("slow", "pass", 90), ("lint", "fail", None)])
        e["gates"] += [{"result": "pass", "seconds": 1}, {"name": "x"}, "text", {"name": "ghost", "result": "covered by slow", "seconds": None}]
        d = self.stats(entries=[e])
        self.assertEqual((d["without"]["gate_rows"], d["without"]["gate_seconds"]), (3, 1))
        self.assertEqual([(g["name"], g["passes"], g["fails"], g["median_seconds"]) for g in d["gates"]], [("lint", 0, 1, None), ("slow", 1, 0, 90)])
        self.assertEqual(d["late_gate_fails"], {"fails": 0, "seconds_before": 0})          # the fail has no seconds: it cannot be judged late

    def test_since_includes_the_start_that_is_exactly_the_bound(self):
        # the time form: entry 4 started at 2026-12-02T12:00:00Z exactly, entry 3 three hours before
        d = self.stats("--since", "2026-12-02T12:00:00Z", entries=MAIN)
        self.assertEqual((d["since"], d["suite_entries"]), ("2026-12-02T12:00:00Z", 9))                 # entries 4 to 12
        # pass: 1500 1800 3600 3600 7200 (5 runs, 17700 s, the 3rd is 3600); fail: 900; interrupted 100 200 300 (600 s); all nine: 19200 s, 5th of 9 is 1500
        self.assertEqual(d["results"], {"total": {"runs": 9, "seconds": 19200, "median_seconds": 1500},
                                        "pass": {"runs": 5, "seconds": 17700, "median_seconds": 3600},
                                        "fail": {"runs": 1, "seconds": 900, "median_seconds": 900},
                                        "interrupted": {"runs": 3, "seconds": 600, "median_seconds": 200}})
        self.assertEqual((d["without"]["started"], d["duplicate_ids"]), (0, 1))       # the old entry has a start: it is before the bound, not without one
        # the fails of head 2 are before the bound: entry 4 is the first of its key, no rerun; entries 7 and 8 rerun entry 6; entry 10 reruns it by tree
        self.assertEqual(d["reruns"], {"by_head": {"runs": 2, "passed": 0}, "by_tree": {"runs": 3, "passed": 1}})
        self.assertEqual(d["superseded_passes"], {"passes": 2, "seconds": 1800 + 7200})              # alpha's entry 4 and the release's first pass
        # one second later leaves entry 4 out
        self.assertEqual(self.stats("--since", "2026-12-02T12:00:01Z")["suite_entries"], 8)
        self.assertEqual(self.stats("--since", "2026-12-02T11:59:59Z")["suite_entries"], 9)

    def test_since_a_date_is_its_midnight_in_utc(self):
        # entry 5 started at 2026-12-03T00:00:00Z exactly; entries 5 to 12 are eight
        d = self.stats("--since", "2026-12-03", entries=MAIN)
        self.assertEqual((d["since"], d["suite_entries"]), ("2026-12-03T00:00:00Z", 8))
        self.assertEqual(self.stats("--since", "2026-12-04")["suite_entries"], 2)
        self.assertEqual(self.stats("--since", "2026-11-30")["suite_entries"], 13)             # the old entry started on that date, at 08:00
        self.assertEqual(self.stats("--since", "2026-12-01")["suite_entries"], 12)             # the old entry is before it
        self.assertEqual(self.stats("--since", "2026-12-03T00:00:00Z")["since"], "2026-12-03T00:00:00Z")

    def test_since_leaves_out_an_entry_with_no_start_and_counts_it(self):
        e = sfx(1, "a", 1, 1, "pass", "2026-12-01T10:00:00Z", 100, drop=("started",))
        entries = [e, sfx(2, "a", 2, 2, "pass", "2026-12-02T10:00:00Z", 200)]
        self.assertEqual(self.stats(entries=entries)["suite_entries"], 2)                      # no bound: nothing needs the start
        d = self.stats("--since", "2026-12-01")
        self.assertEqual((d["suite_entries"], d["without"]["started"]), (1, 1))
        e = dict(e, started="yesterday")
        self.assertEqual(self.stats("--since", "2026-12-01", entries=[e])["without"]["started"], 1)

    def test_the_text_of_the_hand_worked_history(self):
        out = self.text(entries=MAIN)
        lines = out.splitlines()
        rows = [l.split() for l in lines]
        self.assertEqual(lines[0], "13 suite runs of demo")
        self.assertEqual(rows[2], ["RESULT", "RUNS", "HOURS", "MEDIAN_S"])
        # 22850 s = 6.3 hours, 18350 = 5.1, 3900 = 1.1, 600 = 0.2
        self.assertEqual(rows[3:7], [["total", "13", "6.3", "1200"], ["pass", "7", "5.1", "1800"], ["fail", "3", "1.1", "1200"], ["interrupted", "3", "0.2", "200"]])
        self.assertEqual(lines[7], "queue wait: 0.1 hours (recorded for 12 runs)")
        self.assertEqual(lines[9], "by name:")
        self.assertEqual(rows[10], ["VERB", "NAME", "RUNS", "PASS", "FAIL", "INTERRUPTED", "HOURS"])
        self.assertEqual(rows[11:15], [["release", "verify", "1.0", "2", "2", "0", "0", "3.0"], ["feature", "verify", "alpha", "5", "3", "2", "0", "2.5"],
                                       ["feature", "verify", "beta", "5", "1", "1", "3", "0.8"], ["feature", "verify", "old", "1", "1", "0", "0", "0.0"]])
        self.assertIn("superseded passes: 3, 2.7 hours (a pass that a later pass of the same verb and name on another head follows: it cannot have been the last one)", lines)
        self.assertIn("reruns of a key that already had a fail: 4 by head, 1 of them passed; 5 by tree, 2 of them passed", lines)
        i = lines.index("heads with more than one interruption: 1")
        self.assertEqual(rows[i + 1], [head(4)[:8], "2"])
        j = [r[0] if r else "" for r in rows].index("PASSES")
        self.assertEqual(rows[j + 1], ["4", "1500", "3600", "1800,3600,1500", E1] + C1.split())
        self.assertEqual(rows[j + 2], ["2", "3600", "7200", "7200,3600", "-"] + C2.split())
        k = [r[0] if r else "" for r in rows].index("GATE")
        self.assertEqual(rows[k + 1:k + 3], [["lint", "7", "1", "10", "1", "700"], ["unit", "5", "2", "1480", "0", "0"]])
        self.assertIn("late fails: 1, with 0.2 hours spent before them", lines)
        self.assertIn("left out of a figure for a missing field: queue_wait_s 1, reruns_head 1, reruns_tree 1, commands 1, gates 1", lines)
        self.assertEqual(lines[-1], "1 line(s) with an id already counted were left out")

    def test_the_numbers_agree_with_a_plain_recount_of_the_fixture(self):
        """The same figures worked out again with plain loops and the statistics module, never with lib/history.py."""
        import statistics
        import math
        d = self.stats(entries=MAIN)
        seen, rows = set(), []
        for e in MAIN:
            if e["id"] not in seen:
                seen.add(e["id"])
                rows.append(e)
        self.assertEqual(len(rows), d["suite_entries"])
        for r in ("pass", "fail", "interrupted"):
            secs = [e["seconds"] for e in rows if e["result"] == r]
            self.assertEqual((d["results"][r]["runs"], d["results"][r]["seconds"], d["results"][r]["median_seconds"]), (len(secs), sum(secs), statistics.median_low(secs)))
        self.assertEqual(d["results"]["total"]["seconds"], sum(e["seconds"] for e in rows))
        self.assertEqual(d["results"]["total"]["median_seconds"], statistics.median_low([e["seconds"] for e in rows]))
        self.assertEqual(d["queue_wait"]["seconds"], sum(e["queue_wait_s"] for e in rows if "queue_wait_s" in e))
        # a pass is superseded when some later pass of its verb and name ran another head
        sup = [(i, a) for i, a in enumerate(rows) if a["result"] == "pass"
               and any(b["result"] == "pass" and (b["verb"], b["name"]) == (a["verb"], a["name"]) and b["head"] != a["head"] for b in rows[i + 1:])]
        self.assertEqual((d["superseded_passes"]["passes"], d["superseded_passes"]["seconds"]), (len(sup), sum(a["seconds"] for _, a in sup)))
        # a rerun is a run of a key that some earlier run of the key failed
        for fields, name in ((("head", "tree", "command", "environment_id"), "by_head"), (("tree", "command", "environment_id"), "by_tree")):
            full = [e for e in rows if all(f in e for f in fields)]
            runs = [e for i, e in enumerate(full) if any(p["result"] == "fail" and all(p[f] == e[f] for f in fields) for p in full[:i])]
            self.assertEqual((d["reruns"][name]["runs"], d["reruns"][name]["passed"]), (len(runs), sum(e["result"] == "pass" for e in runs)), name)
        for c in d["commands"]:
            secs = sorted(e["seconds"] for e in rows if e["result"] == "pass" and e.get("command") == c["command"] and e.get("environment_id", "-") == c["environment_id"])
            self.assertEqual((c["passes"], c["p90_seconds"]), (len(secs), secs[math.ceil(0.9 * len(secs)) - 1]))
        for g in d["gates"]:
            ran = [x for e in rows for x in e.get("gates", []) if x["name"] == g["name"] and x["result"] in ("pass", "fail")]
            self.assertEqual((g["passes"], g["fails"], g["median_seconds"]), (sum(x["result"] == "pass" for x in ran), sum(x["result"] == "fail" for x in ran),
                                                                              statistics.median_low([x["seconds"] for x in ran])))

    def test_no_history_is_one_line_and_a_complete_document(self):
        rc, out, err = self.run_cli("history", "stats", "--project", "demo")
        self.assertEqual((rc, out, err), (0, "no suite entries of demo\n", ""))
        d = self.stats()
        self.assertEqual((d["suite_entries"], d["results"]["total"], d["names"], d["commands"], d["gates"], d["interrupted_heads"]),
                         (0, {"runs": 0, "seconds": 0, "median_seconds": None}, [], [], [], []))
        self.assertEqual(set(d["without"].values()), {0})

    def test_a_history_of_reviews_only_has_no_suite_entries(self):
        review = {"schema": 1, "kind": "qargi-history-entry", "entry_kind": "review", "id": sid(1), "project": "demo", "time": "2026-12-01T10:00:00Z"}
        self.put([review])
        self.assertEqual(self.text(), "no suite entries of demo\n")
        self.assertEqual(self.stats()["suite_entries"], 0)

    def test_a_bound_that_leaves_nothing_says_so(self):
        self.put(MAIN)
        self.assertEqual(self.text("--since", "2027-01-01"), "no suite entries of demo since 2027-01-01T00:00:00Z\n")
        self.assertEqual(self.stats("--since", "2027-01-01")["suite_entries"], 0)

    def test_one_entry(self):
        d = self.stats(entries=[sfx(1, "solo", 1, 1, "pass", "2026-12-01T10:00:00Z", 5400, 3600, gates=[("unit", "pass", 5400)])])
        self.assertEqual(d["results"]["total"], {"runs": 1, "seconds": 5400, "median_seconds": 5400})
        self.assertEqual(d["results"]["fail"], {"runs": 0, "seconds": 0, "median_seconds": None})
        self.assertEqual(d["queue_wait"], {"seconds": 3600, "runs": 1})
        self.assertEqual((d["commands"][0]["median_seconds"], d["commands"][0]["p90_seconds"], d["commands"][0]["last_seconds"]), (5400, 5400, [5400]))
        self.assertEqual(d["superseded_passes"], {"passes": 0, "seconds": 0})
        rows = [l.split() for l in self.text().splitlines()]
        self.assertEqual(rows[3], ["total", "1", "1.5", "5400"])                 # 5400 s is 1.5 hours
        self.assertIn("queue wait: 1.0 hours (recorded for 1 runs)", self.text().splitlines())

    def test_an_id_that_repeats_counts_once_and_the_first_line_counts(self):
        entries = [sfx(1, "a", 1, 1, "pass", "2026-12-01T10:00:00Z", 100), sfx(1, "a", 1, 1, "fail", "2026-12-01T11:00:00Z", 900),
                   sfx(1, "a", 1, 1, "fail", "2026-12-01T12:00:00Z", 900), sfx(2, "a", 2, 2, "pass", "2026-12-01T13:00:00Z", 300)]
        d = self.stats(entries=entries)
        self.assertEqual((d["suite_entries"], d["duplicate_ids"], d["results"]["total"]["seconds"], d["results"]["fail"]["runs"]), (2, 2, 400, 0))

    def test_an_entry_lacking_the_field_a_figure_needs_is_counted_in_without(self):
        none = ("queue_wait_s", "gates", "tree", "environment_id")
        entries = [sfx(1, "a", 1, 1, "pass", "2026-12-01T10:00:00Z", 100, drop=none), sfx(2, "a", 2, 2, "fail", "2026-12-01T11:00:00Z", 100, drop=("seconds",)),
                   sfx(3, "a", 3, 3, "weird", "2026-12-01T12:00:00Z", 300), sfx(4, "a", 4, 4, "interrupted", "2026-12-01T13:00:00Z", 10, drop=("head", "verb")),
                   sfx(5, "a", 5, 5, "pass", "2026-12-01T14:00:00Z", 10, drop=("head", "name"), cmd="x")]
        d = self.stats(entries=entries)
        self.assertEqual(d["without"], {"started": 0, "seconds": 1, "queue_wait_s": 1, "result": 1, "names": 2, "superseded": 1, "reruns_head": 3, "reruns_tree": 1,
                                        "interruptions": 1, "commands": 1, "gates": 1, "gate_rows": 0, "gate_seconds": 0})
        # the entry without seconds is a run with no hours; the word `weird` is in the total only
        self.assertEqual((d["results"]["total"]["runs"], d["results"]["total"]["seconds"], d["results"]["fail"]["runs"], d["results"]["fail"]["seconds"]), (5, 420, 1, 0))
        left = self.text().splitlines()[-1]
        self.assertEqual(left, "left out of a figure for a missing field: seconds 1, queue_wait_s 1, result 1, names 2, superseded 1, reruns_head 3, reruns_tree 1, "
                               "interruptions 1, commands 1, gates 1")

    def test_a_line_that_cannot_be_read_is_counted_and_warned_about(self):
        self.put([sfx(1, "a", 1, 1, "pass", "2026-12-01T10:00:00Z", 100)], raw=[b"not json\n", b'{"kind": "qargi-history-entry", "entry_kind": "suite", "id": "x'])
        rc, out, err = self.run_cli("history", "stats", "--project", "demo", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual((json.loads(out)["skipped"], json.loads(out)["suite_entries"]), (2, 1))
        self.assertIn("skipped 2 line(s)", err)
        rc, out, err = self.run_cli("history", "stats", "--project", "demo")
        self.assertEqual((rc, out.splitlines()[0]), (0, "1 suite run of demo"))
        self.assertIn("skipped 2 line(s)", err)

    def test_the_text_keeps_the_ten_names_with_the_most_hours_and_the_json_all(self):
        entries = [sfx(i, "n%02d" % i, i, i, "pass", "2026-12-01T10:00:00Z", 100 * i) for i in range(1, 13)]
        d = self.stats(entries=entries)
        self.assertEqual([n["name"] for n in d["names"]], ["n%02d" % i for i in range(12, 0, -1)])
        lines = self.text().splitlines()
        k = lines.index("by name, the 10 with the most hours:")
        shown = [l.split()[2] for l in lines[k + 2:k + 12]]
        self.assertEqual(shown, ["n%02d" % i for i in range(12, 2, -1)])
        self.assertEqual(lines[k + 12], "(2 more with fewer hours are left out; --json has all)")

    def test_a_long_command_is_cut_in_the_text_and_whole_in_the_json(self):
        cmd = "bash tests/run.sh " + "--option-with-a-long-name " * 6 + "end"
        d = self.stats(entries=[sfx(1, "a", 1, 1, "pass", "2026-12-01T10:00:00Z", 100, cmd=cmd), sfx(2, "b", 2, 2, "pass", "2026-12-01T10:00:00Z", 100, cmd="\x1b[31mred")])
        self.assertEqual(sorted(c["command"] for c in d["commands"]), sorted([cmd, "\x1b[31mred"]))
        out = self.text()
        self.assertIn(cmd[:57] + "...", out)
        self.assertNotIn(cmd, out)
        self.assertIn("\\x1b[31mred", out)
        self.assertNotIn("\x1b", out)

    def test_options_that_belong_to_the_list_are_refused_as_show_refuses_them(self):
        self.put(MAIN)
        for args in (["--head", "abcd"], ["--base", "develop"], ["--limit", "5"], ["--kind", "suite"], ["--kind", "review"], ["abcd"], ["--since", "yesterday"], ["--since", "2026-13-01"], ["--since", "2026-02-30"],
                     ["--since", "2026-12-01T10:00:00"], ["--since", "2026-12-01T25:00:00Z"], ["--since", "2026-12-1"], ["--since", ""], ["--since"]):
            rc, out, err = self.run_cli("history", "stats", "--project", "demo", *args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertTrue(err.strip(), args)
        for args in (["--since", "2026-12-01"], ["show", sid(1), "--since", "2026-12-01"]):
            rc, out, err = self.run_cli("history", "--project", "demo", *args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertIn("--since belongs to stats", err)
        rc, out, err = self.run_cli("history", "show", sid(1), "--project", "demo", "--head", "abcd")
        self.assertEqual((rc, out), (2, ""))
        rc, out, err = self.run_cli("history", "stats", "--project", "demo", "--head", "abcd")
        self.assertIn("belong to the list, not to stats", err)

    def test_it_writes_nothing_at_all(self):
        """The state directory has the same names, bytes, modes and mtimes (and the directories too) before and after, for the text, the JSON and a failing call."""
        self.put(MAIN)
        os.makedirs(os.path.join(self.state, "suite-logs", "runs"), mode=0o700)
        with open(os.path.join(self.state, "suite-logs", "runs", sid(1) + ".log"), "w") as f:
            f.write("log\n")
        os.utime(self.path(), (1000000000, 1000000000))

        def snapshot():
            snap = {}
            for d, dirs, files in os.walk(self.state):
                for n in dirs + files:
                    p = os.path.join(d, n)
                    st = os.lstat(p)
                    body = None if stat.S_ISDIR(st.st_mode) else slurp(p)
                    snap[os.path.relpath(p, self.state)] = (stat.S_IMODE(st.st_mode), st.st_mtime_ns, st.st_size, st.st_ino, body)
            return snap
        before = snapshot()
        self.assertGreater(len(before), 3)
        for args in ([], ["--json"], ["--since", "2026-12-02"], ["--since", "2026-12-02T12:00:00Z", "--json"], ["--since", "bad"], ["--limit", "3"]):
            self.run_cli("history", "stats", "--project", "demo", *args)
        self.assertEqual(before, snapshot())
        # no project file for a project that has none: stats makes no history directory either
        os.unlink(self.path())
        os.rmdir(os.path.dirname(self.path()))
        empty = snapshot()
        self.run_cli("history", "stats", "--project", "other", "--json")
        self.assertEqual(empty, snapshot())

    def test_the_project_is_the_one_in_effect(self):
        self.put(MAIN)
        os.makedirs(os.path.join(os.environ["QARGI_CONF"], "projects"), exist_ok=True)
        rc, out, _ = self.run_cli("history", "stats", "--json", env=dict(os.environ, QARGI_PROJECT="demo"))
        self.assertEqual((rc, json.loads(out)["project"], json.loads(out)["suite_entries"]), (0, "demo", 13))
        rc, out, err = self.run_cli("history", "stats", cwd=self.tmp)
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("name a project with --project P", err)

    def test_a_history_that_cannot_be_read_is_exit_1(self):
        os.makedirs(os.path.dirname(self.path()))
        os.symlink(os.path.join(self.tmp, "nowhere"), self.path())          # a link where the file should be
        rc, out, err = self.run_cli("history", "stats", "--project", "demo")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("cannot read", err)

    def test_the_help_and_the_kind_name_stats(self):
        for args in (["history", "--help"], ["history", "stats", "--help"], ["help", "history"]):
            rc, out, _ = self.run_cli(*args)
            self.assertEqual(rc, 0, args)
            self.assertIn("stats", out)
            self.assertIn("--since", out)
            self.assertIn("nearest-rank", out)
            self.assertIn("cannot have been the last one", " ".join(out.split()))   # the help is wrapped: a phrase may span a line break
        rc, out, _ = self.run_cli("help", "json", "qargi-history-stats")
        self.assertEqual(rc, 0)
        self.assertIn("Printed by: qargi history stats --json on stdout.", out)


class Host(Base):
    """The optional member `host`: the principal of another host a run was made on."""

    def test_the_host_is_written_shown_and_listed_only_when_it_is_given(self):
        here = self.write_suite()
        there = self.write_suite(host="lead@second.example")
        self.assertNotIn("host", here)
        self.assertEqual(there["host"], "lead@second.example")
        rc, out, err = self.run_cli("history", "show", there["id"], "--project", "demo")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("\nhost: lead@second.example\n", out)
        rc, out, _ = self.run_cli("history", "--project", "demo", "--json")     # the document is checked against its registry file before it is printed
        self.assertEqual(rc, 0)
        self.assertEqual([e.get("host") for e in json.loads(out)["entries"]], ["lead@second.example", None])

    def test_a_run_of_another_host_has_the_end_it_had_there_and_no_load_of_this_host(self):
        e = self.write_suite(host="second.example", ended="2026-11-27T01:03:04Z")
        self.assertEqual((e["ended"], e["load_end"]), ("2026-11-27T01:03:04Z", None))
        self.assertGreater(e["time"], e["ended"])                            # the entry is of now
        self.assertIsNotNone(self.write_suite()["load_end"])

    def test_an_end_that_is_not_one_of_another_host_is_not_written(self):
        for more in (["--ended", "2026-11-27T01:03:04Z"], ["--host", "second.example", "--ended", "yesterday"]):
            args = ["suite", "--project", "demo", "--verb", "feature verify", "--name", "x", "--branch", "feature/x", "--head", HEAD, "--tree", TREE, "--command=" + CMD,
                    "--result", "pass", "--started", "2026-11-27T01:02:03Z", "--seconds", "7"] + more
            with redirect_stderr(io.StringIO()) as err:
                self.assertEqual(W.write_main(args), 1)
            self.assertIn("is not the time a run of another host ended", err.getvalue())
        self.assertFalse(os.path.exists(self.path()))

    def test_a_host_that_is_no_principal_is_not_written(self):
        for bad in ("two words", "-dash", "a\nb", "x" * 129):
            args = ["suite", "--project", "demo", "--verb", "feature verify", "--name", "x", "--branch", "feature/x", "--head", HEAD, "--tree", TREE, "--command=" + CMD,
                    "--result", "pass", "--started", "2026-11-27T01:02:03Z", "--seconds", "7", "--log", self.make_log(), "--host=" + bad]
            with redirect_stderr(io.StringIO()) as err:
                self.assertEqual(W.write_main(args), 1)
            self.assertIn("is not the principal of a host; no entry was written", err.getvalue())
        self.assertFalse(os.path.exists(self.path()))
        self.assertFalse(os.path.exists(H.runs_dir()))                       # nor is its log kept


class Expected(unittest.TestCase):
    """The expected length of the next run (H.expected), which the queue of the whole-suite runs shows: medians worked out by hand."""

    def runs(self, *rows):
        """Entries in file order from (seconds, command, environment id[, result])."""
        return [sfx(i + 1, "a", 1, 1, r[3] if len(r) > 3 else "pass", "2026-12-01T10:00:00Z", r[0], cmd=r[1], env=r[2]) for i, r in enumerate(rows)]

    def test_the_median_of_the_last_three_passes_of_the_identity(self):
        es = self.runs((9000, "make", None), (600, "make", None), (5, "make", None, "fail"), (900, "make", None), (7, "other", None), (8, "make", "e1"), (300, "make", None),
                       (6, "make", None, "interrupted"))
        # the last three passes of (make, off) are 600, 900 and 300: the first (9000), the fail, the interrupted run, the other command and the other environment are not in it
        self.assertEqual(H.expected(es, "make", None), (600, False))
        self.assertEqual(H.expected(es, "make", ""), (600, False), "the shell says off with an empty id")

    def test_fewer_than_three_passes_take_the_last_passes_of_any_identity_and_are_approximate(self):
        es = self.runs((100, "make", None), (700, "other", None), (50, "other", None, "fail"), (200, "make", "e1"), (400, "make", None))
        self.assertEqual(H.expected(es, "make", None), (400, True))         # two passes of the identity (100, 400): the last three of all are 700, 200, 400
        self.assertEqual(H.expected(es, "make", "e1"), (400, True))         # one pass under that environment
        self.assertEqual(H.expected(es, "new", None), (400, True))          # none
        self.assertEqual(H.expected(es[:2], "new", None), (100, True))      # two passes in all: the lower of the two
        self.assertEqual(H.expected(es[:1], "make", None), (100, True))     # one

    def test_a_run_of_another_host_is_left_out(self):
        es = self.runs((100, "make", None), (200, "make", None), (300, "make", None), (9000, "make", None), (9000, "make", None))
        there = es[:3] + [dict(e, host="second.example") for e in es[3:]]
        self.assertEqual(H.expected(es, "make", None), (9000, False))       # the same runs without the member count
        self.assertEqual(H.expected(there, "make", None), (200, False))
        self.assertEqual(H.expected(there, "new", None), (200, True))       # nor in the guess from any identity
        self.assertEqual(H.expected(there[3:], "make", None), (None, False))

    def test_no_pass_is_unknown_and_not_approximate(self):
        self.assertEqual(H.expected([], "make", None), (None, False))
        self.assertEqual(H.expected(self.runs((5, "make", None, "fail"), (6, "make", None, "interrupted")), "make", None), (None, False))

    def test_an_id_counts_once_and_a_pass_without_whole_seconds_does_not(self):
        es = self.runs((100, "make", None), (200, "make", None), (300, "make", None))
        self.assertEqual(H.expected(es + [es[0], es[0]], "make", None), (200, False))
        for odd in (None, "9", True, -1, 1.5):
            self.assertEqual(H.expected(es + [dict(es[0], id="f" * 16, seconds=odd)], "make", None), (200, False), odd)
        old = [dict(e) for e in es]
        for e in old:
            del e["environment_id"]                                          # an entry that does not say its environment has no identity: it is a pass of the project
        self.assertEqual(H.expected(old, "make", None), (200, True))


class Evidence(Base):
    """The entries of qargi suite run (lib/history_write.py check and hand): evidence, counted apart, never a run of a verify."""

    def write(self, kind, result="pass", status="0", project="demo", name="agent/x", command="make check", started="2026-12-02T10:00:00Z", seconds=30, log=True, names=None):
        args = [kind, "--project", project, "--name", name, "--command=" + command, "--result", result, "--status", status, "--started", started,
                "--seconds", str(seconds), "--queue-wait-s", "4", "--load-start", "0.25"]
        if kind == "check":
            args += ["--head", HEAD, "--tree", TREE, "--env-id=e1"]
            if log:
                args += ["--log", self.make_log("FAIL one\nok two\n")]
            if names is not None:
                n = os.path.join(self.tmp, "names")
                with open(n, "w") as f:
                    f.write("".join(x + "\n" for x in names))
                args += ["--names", n]
        self.assertEqual(W.write_main(args), 0)
        return H.read(project, warn=False)[0][-1]

    def test_a_check_entry_names_the_commit_the_tree_the_command_and_its_log(self):
        e = self.write("check", result="fail", status="1", names=["FAIL one"])
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history-entry"), H.dumps(e))), [])
        self.assertEqual((e["entry_kind"], e["name"], e["head"], e["tree"], e["command"], e["environment_id"], e["result"], e["status"], e["queue_wait_s"], e["load_start"]),
                         ("check", "agent/x", HEAD, TREE, "make check", "e1", "fail", 1, 4, "0.25"))
        self.assertEqual((e["failing_tests"], e["failing_total"]), (["FAIL one"], 1))
        self.assertEqual(slurp(e["log"]), "FAIL one\nok two\n")
        self.assertEqual(e["log"], os.path.join(self.state, "suite-logs", "runs", e["id"] + ".log"))
        for k in ("verb", "branch", "gates", "attempt", "host"):
            self.assertNotIn(k, e, "a check is no run of a verify")

    def test_a_hand_entry_has_no_commit_and_no_log(self):
        e = self.write("hand", result="interrupted", status="")
        self.assertEqual(errors(K.validate(K.registry_path("qargi-history-entry"), H.dumps(e))), [])
        self.assertEqual((e["entry_kind"], e["command"], e["result"], e["status"]), ("hand", "make check", "interrupted", None))
        for k in ("head", "tree", "log", "environment_id", "verb", "attempt"):
            self.assertNotIn(k, e)

    def test_a_status_that_is_no_exit_status_writes_nothing(self):
        for bad in ("256", "-1", "x", "1.0"):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                W.write_main(["hand", "--project", "demo", "--name", "n", "--command=c", "--result", "pass", "--status", bad, "--started", "2026-12-02T10:00:00Z", "--seconds", "1"])
        self.assertFalse(os.path.exists(self.path()))

    def test_a_check_is_no_attempt_of_a_verify(self):
        self.write("check")
        self.write("check", result="fail", status="2")
        self.assertEqual(self.write_suite(command="make check", env_id="e1")["attempt"], 1)

    def test_the_logs_of_checks_have_a_cap_of_their_own_and_are_never_protected(self):
        first = self.write("check")
        old = self.write_suite(result="fail")
        for _ in range(H.KEEP_LOGS):
            self.write_suite(result="fail")
        self.assertTrue(os.path.exists(first["log"]), "runs pushed out the log of a check")
        self.assertFalse(os.path.exists(old["log"]), "the log of the oldest run stays over the cap of the runs")
        failed = self.write_suite(result="fail")
        for _ in range(H.KEEP_LOGS):
            self.write("check")
        self.assertTrue(os.path.exists(failed["log"]), "checks pushed out the log of a failed run")
        self.assertFalse(os.path.exists(first["log"]), "the log of the oldest check stays over the cap of the checks")

    def test_the_list_shows_them_and_filters_by_their_kind(self):
        self.write_suite()
        c = self.write("check")
        h = self.write("hand", name="bash run.sh")
        rc, out, err = self.run_cli("history", "--project", "demo")
        self.assertEqual((rc, err), (0, ""))
        rows = [l.split() for l in out.splitlines()[1:]]
        self.assertEqual([(r[1], r[2]) for r in rows], [("hand", "bash"), ("check", "agent/x"), ("suite", "x")])
        self.assertEqual(rows[1][3:6], [HEAD[:8], TREE[:8], "pass"])
        for kind, want in (("check", c["id"]), ("hand", h["id"])):
            rc, out, _ = self.run_cli("history", "--project", "demo", "--kind", kind, "--json")
            doc = json.loads(out)
            self.assertEqual([e["id"] for e in doc["entries"]], [want], kind)
            self.assertEqual(errors(K.validate(K.registry_path("qargi-history"), out)), [])
        rc, out, _ = self.run_cli("history", "show", c["id"], "--project", "demo")
        self.assertIn("status: 0\n", out)

    def test_stats_counts_them_apart_and_the_figures_of_the_suite_entries_are_unchanged(self):
        Stats.put(self, MAIN)                                                  # the helpers of Stats, on this test's state
        before = Stats.stats(self)
        before_text = Stats.text(self)
        self.assertEqual(before["evidence"], {"check": H.by_result([]), "hand": H.by_result([]), "unplaced": 0})
        self.write("check", seconds=60)
        self.write("check", result="fail", status="1", seconds=120)
        self.write("hand", seconds=3600, started="2026-12-03T10:00:00Z")
        late = self.write("hand", result="interrupted", status="", seconds=600)
        H.append("demo", {k: v for k, v in dict(late, id="9" * 16).items() if k != "started"})    # an entry whose start cannot be read
        after = Stats.stats(self)
        self.assertEqual({k: v for k, v in after.items() if k != "evidence"}, {k: v for k, v in before.items() if k != "evidence"})
        ev = after["evidence"]
        self.assertEqual((ev["check"]["total"], ev["check"]["pass"]["runs"], ev["check"]["fail"]["runs"]), ({"runs": 2, "seconds": 180, "median_seconds": 60}, 1, 1))
        self.assertEqual((ev["hand"]["total"]["runs"], ev["hand"]["total"]["seconds"], ev["hand"]["interrupted"]["runs"], ev["unplaced"]), (3, 4800, 2, 0))
        text = Stats.text(self)
        self.assertTrue(text.startswith(before_text), "the lines of the suite figures are those before")
        self.assertEqual(text[len(before_text):], "\nruns of qargi suite run (evidence, no verdict: not in the figures above):\n"
                         "  check (--at REV): 2, 0.1 hours; pass 1, fail 1, interrupted 0\n  hand (without --at): 3, 1.3 hours; pass 1, fail 0, interrupted 2\n")
        since = Stats.stats(self, "--since", "2026-12-03")["evidence"]                      # the hand run of 12-03 only; the one with no start cannot be placed
        self.assertEqual((since["check"]["total"]["runs"], since["hand"]["total"]["runs"], since["unplaced"]), (0, 1, 1))
        self.assertIn("  1 left out: their start cannot be placed against --since\n", Stats.text(self, "--since", "2026-12-03"))

    def test_a_history_of_checks_only_has_no_suite_entries_and_says_what_it_has(self):
        self.write("check")
        rc, out, err = self.run_cli("history", "stats", "--project", "demo")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out, "no suite entries of demo\nruns of qargi suite run (evidence, no verdict: not in the figures above):\n"
                         "  check (--at REV): 1, 0.0 hours; pass 1, fail 0, interrupted 0\n  hand (without --at): 0, 0.0 hours; pass 0, fail 0, interrupted 0\n")


class Kinds(unittest.TestCase):
    def test_the_two_kinds_are_registered_drafts_of_schema_1(self):
        for k, verb in (("qargi-history-entry", "history show ID --json"), ("qargi-history", "history --json"), ("qargi-history-stats", "history stats --json")):
            reg = load(os.path.join(LIB, "kinds", k + ".json"))
            self.assertEqual((reg["status"], reg["schema"], reg["stream"], reg["verbs"]), ("draft", 1, "stdout", [verb]))
        self.assertEqual(K.check_dir(), [])

    def test_the_list_holds_the_entry_shape_of_the_entry_kind(self):
        entry = load(os.path.join(LIB, "kinds", "qargi-history-entry.json"))["document"]
        lst = load(os.path.join(LIB, "kinds", "qargi-history.json"))["document"]
        shape = dict(entry)
        defs = shape.pop("$defs")
        self.assertEqual(lst["$defs"]["entry"], shape)
        self.assertEqual(lst["$defs"]["gate"], defs["gate"])

    def test_a_review_and_a_suite_entry_both_validate_and_a_wrong_one_does_not(self):
        reg = K.registry_path("qargi-history-entry")
        base = {"schema": 1, "kind": "qargi-history-entry", "entry_kind": "review", "id": "0" * 16, "project": "demo", "time": "2026-11-27T01:02:03Z"}
        self.assertEqual(K.validate(reg, json.dumps(base)), [])
        self.assertNotEqual(K.validate(reg, json.dumps(dict(base, id="zz"))), [])
        self.assertNotEqual(K.validate(reg, json.dumps(dict(base, seconds=1.5, entry_kind="suite"))), [])


if __name__ == "__main__":
    unittest.main()

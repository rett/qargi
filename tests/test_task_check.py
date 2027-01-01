#!/usr/bin/env python3
"""lib/task_check.py: the DONE of a run on the tip of its task branch, in the step sandbox: the verdicts, the record, what a stop or a missing
sandbox leaves, and which runs a merge asks for."""
import os
REQUIRE = os.environ.get("QARGI_TEST_REQUIRE_SANDBOX") == "1"
import hermetic  # before anything else: scrubs the caller's environment
import argparse, json, shutil, signal, socket, subprocess, sys, tempfile, time, unittest, unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import done_words
import gate_sandbox as G
import task_check as T

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false"]


BOX = G.sha256(G.TERMINAL_BYTES)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="tcheck."))
        self.addCleanup(G.remove_tree, self.d)
        self.repo, self.state, self.conf = (os.path.join(self.d, n) for n in ("repo", "state", "conf"))
        for p in (self.repo, self.state, self.conf):
            os.mkdir(p, 0o700)
        self.env = dict(os.environ, QARGI_STATE=self.state, QARGI_CONF=self.conf, TMPDIR=self.d)
        self.git("init", "-q", "-b", "develop")
        self.base = self.commit("base", {"tracked.txt": "base\n"})
        self.git("checkout", "-q", "-b", "agent/x")
        self.tip = self.commit("work", {"tests/check.sh": "true\n", "tracked.txt": "work\n"})
        self.runs = {}

    def git(self, *args):
        return subprocess.run([*GIT, "-C", self.repo, *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, subject, files):
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(self.repo, name)), exist_ok=True)
            with open(os.path.join(self.repo, name), "w") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def run_line(self, name="qargi.aaaaaa", done="true", **more):
        """Registers the run NAME, as local prepare does. -> its directory"""
        d = os.path.join(self.d, "runs", name)
        os.makedirs(d, exist_ok=True)
        row = {"run": d, "slug": "x", "class": "write", "repo": self.repo, "scope": [], "task_block": False, **more}
        if done is not None:
            row["done"] = done
        self.runs[d] = {k: v for k, v in row.items() if v is not None}
        with open(os.path.join(self.state, "local-runs.jsonl"), "w") as f:
            f.writelines(json.dumps(r) + "\n" for r in self.runs.values())
        return d

    def argv(self, run, commit=None, *more):
        return [sys.executable, "-I", os.path.join(ROOT, "lib", "task_check.py"), "run", "--repo", self.repo, *(["--run", run] if run else []), "--commit", commit or self.tip,
                "--branch", "agent/x", "--base", self.base, *more]

    def check(self, run, commit=None, *more, **env):
        p = subprocess.run(self.argv(run, commit, *more), env={**self.env, **env}, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        self.said = p.stdout + p.stderr
        return p.returncode

    def record(self, done, commit=None, box=BOX):
        d = os.path.join(self.state, "task-checks", self.git("rev-parse", (commit or self.tip) + "^{tree}"))
        try:
            with open(os.path.join(d, "%s.%s.json" % (T.sha(done), box))) as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def profile(self, name, **more):
        """A profile file NAME: the built-in one with MORE. -> its sha256"""
        d = os.path.join(self.conf, "check-record", "profiles")
        os.makedirs(d, exist_ok=True)
        data = G.profile_bytes({**json.loads(G.TERMINAL_BYTES), "id": name, **more})
        with open(os.path.join(d, name + ".json"), "wb") as f:
            f.write(data)
        return G.sha256(data)

    @staticmethod
    def need_sandbox():
        ok, why = G.probe_namespaces(G.parse_profile(G.TERMINAL_BYTES))
        if not ok and not REQUIRE:
            raise unittest.SkipTest("the step sandbox cannot be set up on this host (probe: %s)" % why)
        assert ok, why

    def private_dirs(self):
        return [n for n in os.listdir(self.d) if n.startswith("qargi-task-check.")]


class Verdicts(Base):
    @classmethod
    def setUpClass(cls):
        cls.need_sandbox()

    def test_a_pass_is_recorded_for_the_tree(self):
        done = 'test "$(cat tracked.txt)" = work'
        run = self.run_line(done=done)
        self.assertEqual(self.check(run), 0, self.said)
        self.assertRegex(self.said.splitlines()[-1], r"^task check: pass \([0-9a-f]{12}, ")
        r = self.record(done)
        self.assertEqual((r["result"], r["exit"], r["commit"], r["branch"], r["run"], r["done"], r["done_from"], r["profile"]["id"], r["check_files_changed"]),
                         ("pass", 0, self.tip, "agent/x", run, done, "registry", "terminal", []))
        path = os.path.join(self.state, "task-checks", r["tree"], "%s.%s.json" % (r["done_sha256"], BOX))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(self.private_dirs(), [])

    def test_a_fail_is_final_and_a_second_run_starts_nothing(self):
        run = self.run_line(done="echo a-line-of-the-check; exit 7")
        self.assertEqual(self.check(run), 1)
        self.assertRegex(self.said.splitlines()[-1], r"^task check: FAIL \(exit 7, ")
        for text in ("  | a-line-of-the-check", "qargi review done " + run, os.path.join(self.conf, "check-record", "profiles", "NAME.json"),
                     os.path.join(ROOT, "docs/flow/task-check.md")):
            self.assertIn(text, self.said)
        first = self.record("echo a-line-of-the-check; exit 7")
        self.assertEqual(self.check(run, QARGI_BWRAP="/bin/false"), 1)  # a run would end in 3
        self.assertIn("a fail is final for this tree, so nothing was run", self.said)
        self.assertEqual(self.record("echo a-line-of-the-check; exit 7"), first)

    def test_the_tree_decides_and_not_the_commit(self):
        run = self.run_line(done="test -s tracked.txt")
        self.assertEqual(self.check(run), 0)
        self.git("commit", "-q", "--amend", "-m", "another message")
        self.assertEqual(self.check(run, self.git("rev-parse", "HEAD"), QARGI_BWRAP="/bin/false"), 0, self.said)
        new = self.commit("a fix", {"tracked.txt": "fixed\n"})
        self.assertEqual(self.check(run, new, QARGI_BWRAP="/bin/false"), 3, self.said)

    def test_a_program_that_is_not_there_is_named_and_is_a_fail(self):
        for done, text in (("no-such-program x", "exit 127: a program was not found"), ("./tracked.txt", "exit 126: a program was found and could not be run"), ("exit 3", None)):
            tip = self.commit("another", {"other.txt": done})
            self.assertEqual(self.check(self.run_line(done=done), tip), 1, self.said)
            self.assertEqual(self.record(done, tip)["result"], "fail")
            self.assertIn(text or "FAIL (exit 3", self.said)
            self.assertEqual("a program was" in self.said, bool(text), self.said)

    def test_a_check_named_for_a_branch_remembers_the_one_that_failed(self):
        def hand(done, commit, *more, branch="agent/x"):
            return self.check("", commit, "--done", done, "--branch", branch, *more)
        self.assertEqual(hand("false", self.tip), 1, self.said)
        new = self.commit("a fix", {"tracked.txt": "fixed\n"})
        for branch in ("agent/x", "agent/other"):  # by the name, and by the commit under another name
            self.assertEqual(hand("true", new, branch=branch), 3, self.said)
            self.assertIn("false failed on this branch before", self.said)
        self.assertIsNone(self.record("true", new))
        self.assertEqual(hand("true", new, "--why", "false never passes"), 0, self.said)
        self.assertEqual(self.record("true", new)["replaced"], [{"old": "false", "new": "true", "why": "false never passes"}])
        self.assertEqual(hand("true", new), 0, self.said)
        text = "check replaced by the lead: false -> true (false never passes)"
        repo, box = T.GA.Repo(self.repo), T.Box("")
        with unittest.mock.patch.dict(os.environ, self.env):
            for branch in ("agent/x", "feature/f"):
                self.assertEqual(T.problems(repo, self.base, new, branch, "app", box), [("replaced", "agent/x", "agent/x", text)])
        self.git("checkout", "-q", self.base)  # an old branch of the same name, whose work is in the base
        self.git("checkout", "-q", "-B", "later", new)
        later = self.commit("later", {"tracked.txt": "later\n"})
        self.assertEqual(self.check("", later, "--done", "test -s tracked.txt", "--base", new), 0, self.said)
        self.assertEqual(self.record("test -s tracked.txt", later)["replaced"], [])

    def test_the_network_is_off(self):
        srv = socket.socket()
        self.addCleanup(srv.close)
        srv.bind(("127.0.0.1", 0))
        srv.listen()
        done = "python3 -c 'import socket; socket.create_connection((\"127.0.0.1\", %d), 5)'" % srv.getsockname()[1]
        self.assertEqual(subprocess.run(["bash", "-c", done]).returncode, 0)
        self.assertEqual(self.check(self.run_line(done=done)), 1, self.said)

    def test_what_the_check_writes_is_gone_and_the_tree_is_writable(self):
        real = os.path.join(self.env["HOME"], "from-the-check")
        run = self.run_line(done='mkdir build && echo x > build/out && echo x > tracked.txt && echo x > ~/f && ! echo x 2>/dev/null > "%s"' % real)
        os.makedirs(self.env["HOME"], exist_ok=True)
        self.assertEqual(self.check(run), 0, self.said)
        self.assertFalse(os.path.lexists(real) or os.path.lexists(os.path.join(self.env["HOME"], "f")))
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_the_run_the_repository_and_the_state_are_hidden(self):
        run = self.run_line(done="true")
        with open(os.path.join(run, "from-the-member"), "w"):
            pass
        done = 'test ! -e "%s/from-the-member" && test ! -e "%s/tracked.txt" && test ! -e "%s/local-runs.jsonl"' % (run, self.repo, self.state)
        self.assertEqual(self.check(self.run_line(done=done)), 0, self.said)

    def test_a_linked_worktree_is_hidden_wherever_it_lies(self):
        linked, tree = os.path.join(self.d, "linked"), self.git("rev-parse", self.tip + "^{tree}")
        self.git("worktree", "add", "-q", "--detach", linked, self.base)
        a = argparse.Namespace(run="", commit=self.tip, base=self.base)
        with unittest.mock.patch.dict(os.environ, self.env), unittest.mock.patch.object(T.GS, "run_step", side_effect=T.NoVerdict("seen")) as step:
            with self.assertRaises(T.NoVerdict):
                T.execute(a, T.GA.Repo(self.repo), tree, "true", G.parse_profile(G.TERMINAL_BYTES), os.path.join(self.d, "log"))
        view = step.call_args.args[1]
        view.home = os.path.join(self.d, "home")
        with unittest.mock.patch.object(G, "SHARED_TMP", ()), unittest.mock.patch.object(G.pwd, "getpwuid", return_value=unittest.mock.Mock(pw_dir=view.home)):
            self.assertIn(linked, G.hidden_areas(view))

    def test_the_command_is_run_as_a_plain_bash_line(self):
        self.assertEqual(self.check(self.run_line(done="seq 200000 | head -n 1 | grep -q 1")), 0, self.said)
        self.assertEqual(self.check(self.run_line(done="false; true")), 0, self.said)

    def test_a_process_left_behind_is_killed_and_no_failure(self):
        nap = "4999.%d" % os.getpid()
        self.assertEqual(self.check(self.run_line(done="sleep %s >/dev/null 2>&1 &" % nap)), 0, self.said)
        self.assertIn("left processes running", self.said)
        self.assertNotEqual(subprocess.run(["pgrep", "-f", "^sleep " + nap], stdout=subprocess.DEVNULL).returncode, 0)

    def test_a_terminal_a_bind_and_a_value_in_one_profile(self):
        cache = os.path.join(self.d, "cache")
        os.mkdir(cache)
        with open(os.path.join(cache, "module"), "w") as f:
            f.write("cached\n")
        go = self.profile("go", binds=[{"mode": "ro", "path": cache}], env={"pass": [], "set": [{"name": "MODCACHE", "value": cache}]})
        done = 'grep -q cached "$MODCACHE/module" && ! touch "$MODCACHE/x" 2>/dev/null && python3 -c "import pty; pty.openpty()"'
        run = self.run_line(done=done)
        self.assertEqual(self.check(run, None, "--sandbox", "go@" + go), 0, self.said)
        self.assertEqual(self.record(done, box=go)["profile"], {"id": "go", "sha256": go})
        self.assertEqual(self.check(self.run_line(done="exit 1"), None, "--sandbox", "go@" + go), 1)
        self.assertIn("the sandbox profile it ran in is " + os.path.join(self.conf, "check-record", "profiles", "go.json"), self.said)

    def test_another_profile_voids_a_fail_and_a_pass(self):
        fail_, pass_ = 'test "$WANTED" = yes', 'test -z "$WANTED"'
        self.assertEqual(self.check(self.run_line(done=fail_)), 1)
        run, tip = self.run_line("qargi.bbbbbb", done=pass_), self.commit("another", {"other.txt": "x\n"})
        self.assertEqual(self.check(run, tip), 0)
        mine = "mine@" + self.profile("mine", env={"pass": [], "set": [{"name": "WANTED", "value": "yes"}]})
        self.assertEqual(self.check(self.run_line(done=fail_), None, "--sandbox", mine), 0, self.said)
        self.assertIn("a fail in another sandbox profile (terminal %s) is recorded and counts until this check passes in the present one" % BOX[:12], self.said)
        self.assertEqual(self.check(run, tip, "--sandbox", mine), 1, self.said)
        new = "mine@" + self.profile("mine", env={"pass": [], "set": [{"name": "WANTED", "value": "no"}]})  # the same name with other content
        self.assertEqual(self.check(self.run_line(done=fail_), None, "--sandbox", mine, QARGI_BWRAP="/bin/false"), 3, self.said)
        self.assertIn("is not the one the owner approved", self.said)
        self.assertEqual(self.check(self.run_line(done=fail_), None, "--sandbox", new, QARGI_BWRAP="/bin/false"), 3, self.said)
        self.assertNotIn("approved", self.said)
        self.assertEqual(self.check(run, tip, QARGI_BWRAP="/bin/false"), 1, self.said)  # back to the built-in one: the fail counts there too, against its pass
        self.assertIn("it failed in the sandbox profile mine: a change to a profile built into qargi (now terminal) gives no second run", self.said)

    def test_a_fail_stands_between_the_built_in_profiles(self):
        done = "! python3 -c 'import pty; pty.openpty()' 2>/dev/null"
        run = self.run_line(done=done)
        self.assertEqual(self.check(run), 1, self.said)
        status = lambda box: subprocess.run([*[x if x != "run" else "status" for x in self.argv(run)], "--sandbox", box], env=self.env, capture_output=True, text=True).returncode
        for spec, more in ((("--run", run), ()), (("--done", done), ("--branch", "agent/x"))):
            self.assertEqual(self.check(run if spec[0] == "--run" else "", None, "--sandbox", "default", *more, *(spec if spec[0] == "--done" else ()), QARGI_BWRAP="/bin/false"), 1, self.said)
            self.assertIn("it failed in the sandbox profile terminal: a change to a profile built into qargi (now default) gives no second run", self.said)
        self.assertEqual((status("default"), status("terminal")), (1, 1))
        repo, default = T.GA.Repo(self.repo), T.Box("default")
        gate = lambda: [f[0] for f in T.problems(repo, self.base, self.tip, "agent/x", "app", default)]
        own = "own@" + self.profile("own", env={"pass": [], "set": [{"name": "X", "value": "1"}]})
        with unittest.mock.patch.dict(os.environ, self.env):
            self.assertEqual(gate(), ["failed"])
            rec = self.record(done)  # a pass from before the fail
            T.store(dict(rec, result="pass", exit=0, profile={"id": "default", "sha256": default.sha}))
            self.assertEqual(gate(), ["failed"])
            self.assertEqual(T.failures(rec["tree"], default), [rec])
        self.assertEqual(self.check(run, None, "--sandbox", "default"), 1, self.said)
        self.assertEqual(self.check(run, None, "--sandbox", own, QARGI_BWRAP="/bin/false"), 3, self.said)  # the owner approved it: a run of its own
        self.assertEqual(self.check(run, self.commit("a fix", {"tracked.txt": "fixed\n"}), "--sandbox", "default"), 0, self.said)

    def test_a_fail_in_a_profile_of_your_own_stands_in_a_built_in_one(self):
        done = 'test -z "$WANTED"'
        own = "own@" + self.profile("own", env={"pass": [], "set": [{"name": "WANTED", "value": "yes"}]})
        run = self.run_line(done=done)
        self.assertEqual(self.check(run, None, "--sandbox", own), 1, self.said)
        repo = T.GA.Repo(self.repo)
        for name in ("terminal", "default"):
            self.assertEqual(self.check(run, None, "--sandbox", name), 1, self.said)
            self.assertIn("it failed in the sandbox profile own: a change to a profile built into qargi (now %s) gives no second run" % name, self.said)
            self.assertIsNone(self.record(done, box=T.Box(name).sha))
            with unittest.mock.patch.dict(os.environ, self.env):
                self.assertEqual([f[0] for f in T.problems(repo, self.base, self.tip, "agent/x", "app", T.Box(name))], ["failed"])
        self.assertEqual(self.check(run, self.commit("a fix", {"tracked.txt": "fixed\n"})), 0, self.said)

    def test_files_of_the_check_that_the_series_changed_are_named(self):
        self.assertEqual(self.check(self.run_line(done="bash ./tests/check.sh && test -s tracked.txt")), 0, self.said)
        self.assertIn("the check's own files changed in this series: tests/check.sh\n", self.said)
        self.assertIn("the check's own files changed in this series: tracked.txt\n", self.said)

    def test_a_changed_makefile_is_named_for_make(self):
        tip = self.commit("make", {"Makefile": "test:\n\t@true\n"})
        self.assertEqual(self.check(self.run_line(done="make test"), tip), 0, self.said)
        self.assertIn("the check's own files changed in this series: Makefile\n", self.said)

    def test_a_stop_leaves_no_verdict(self):
        nap = "4998.%d" % os.getpid()
        done = "sleep " + nap
        run = self.run_line(done=done)
        p = subprocess.Popen(self.argv(run), env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
        end = time.monotonic() + 60
        while subprocess.run(["pgrep", "-f", "^sleep " + nap], stdout=subprocess.DEVNULL).returncode and time.monotonic() < end:
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        said, _ = p.communicate(timeout=60)
        self.assertEqual(p.returncode, 3, said)
        self.assertIn("no verdict: stopped by signal 15; nothing was recorded", said)
        self.assertIsNone(self.record(done))
        self.assertEqual(self.private_dirs(), [])
        self.assertNotEqual(subprocess.run(["pgrep", "-f", "^sleep " + nap], stdout=subprocess.DEVNULL).returncode, 0)

    def test_a_replaced_check_does_not_turn_a_fail_round(self):
        run = self.run_line(done="exit 5")
        self.assertEqual(self.check(run), 1)
        self.run_line(done="true", done_from="lead", done_replaced=[{"old": "exit 5", "new": "true", "why": "easier"}])
        self.assertEqual(self.check(run), 1, self.said)
        self.assertIn("check replaced by the lead: exit 5 -> true (easier)", self.said)
        self.assertIn("task check: FAIL (exit 5, exit 5)", self.said)
        self.assertIsNone(self.record("true"))
        new = self.commit("a fix", {"tracked.txt": "fixed\n"})
        self.assertEqual(self.check(run, new), 0, self.said)
        r = self.record("true", new)
        self.assertEqual((r["done_from"], [e["old"] for e in r["replaced"]]), ("lead", ["exit 5"]))

    def test_a_branch_without_a_run(self):
        self.assertEqual(self.check("", None, "--done=test -s tracked.txt"), 0, self.said)
        r = self.record("test -s tracked.txt")
        self.assertEqual((r["done_from"], r["run"], r["branch"]), ("lead", "", "agent/x"))
        new = self.commit("broken", {"tracked.txt": "worse\n"})
        self.assertEqual(self.check("", new, "--done=grep -q work tracked.txt"), 1)
        self.assertIn("run qargi review done --branch agent/x --done 'grep -q work tracked.txt'", self.said)
        self.assertEqual(self.check("", new, "--done=true", QARGI_BWRAP="/bin/false"), 1, self.said)
        self.assertIn("another check of this tree failed before, and true does not stand in for it", self.said)

    def test_two_at_a_time_run_once(self):
        done = "date +%s%N; sleep 1"
        run = self.run_line(done=done)
        ps = [subprocess.Popen(self.argv(run), env=self.env, stdout=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL) for _ in range(2)]
        said = [p.communicate(timeout=60)[0] for p in ps]
        self.assertEqual([p.returncode for p in ps], [0, 0], said)
        self.assertEqual(sorted("as recorded" in s for s in said), [False, True], said)

    def test_the_history_gets_one_line_of_each_end(self):
        for done, status in (("true", 0), ("exit 4", 1)):
            self.assertEqual(self.check(self.run_line(done=done), None, "--project", "demo"), status)
        self.assertEqual(self.check(self.run_line(done="echo other"), self.base, "--project", "demo", QARGI_BWRAP="/bin/false"), 3)
        p = subprocess.run([os.path.join(ROOT, "bin", "qargi"), "history", "--project", "demo", "--kind", "check", "--json"], env=self.env, capture_output=True, text=True)
        got = json.loads(p.stdout)
        rows = got if isinstance(got, list) else got["entries"]
        self.assertEqual(sorted((r["command"], r["result"], r["status"]) for r in rows), [("echo other", "interrupted", None), ("exit 4", "fail", 4), ("true", "pass", 0)])


class NoVerdict(Base):
    def test_a_log_that_cannot_be_written_is_no_fail(self):
        def full(fd, data):
            raise OSError(28, "No space left on device")
        r, w = os.pipe()
        with G.StepOutput(w) as out:
            write, os.write = os.write, lambda fd, data: full(fd, data) if fd == w else write(fd, data)
            try:
                write(out.fd, b"text")
                end = time.monotonic() + 10
                while not out.error and time.monotonic() < end:
                    time.sleep(0.01)
            finally:
                os.write = write
        self.assertEqual(out.error, "No space left on device")
        os.close(r)
        os.close(w)
        run = self.run_line(done="false")
        code = ("import sys; sys.path.insert(0, %r)\nimport gate_sandbox as G, task_check as T\n"
                "G.check_available = lambda *a, **k: None\n"
                "G.run_step = lambda *a, **k: {'exit': 1, 'reason': 'exit', 'left': False, 'detail': 'the log is lost', 'log_error': 'No space left on device'}\n"
                "sys.exit(T.main(sys.argv[1:]))" % os.path.join(ROOT, "lib"))
        argv = self.argv(run)
        p = subprocess.run([argv[0], "-I", "-c", code, *argv[3:]], env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual((p.returncode, self.record("false")), (3, None), p.stdout + p.stderr)
        self.assertIn("no verdict: the log is lost; nothing was recorded", p.stderr)

    def test_a_host_without_a_sandbox_records_nothing(self):
        run = self.run_line(done="true")
        self.assertEqual(self.check(run, QARGI_BWRAP="/bin/false"), 3)
        self.assertIn("nothing was recorded", self.said)
        self.assertIn("qargi doctor", self.said)
        self.assertIsNone(self.record("true"))

    def test_none_and_an_unknown_profile_are_no_sandbox(self):
        run = self.run_line(done="true")
        for name in ("none", "nowhere", "nowhere@" + "0" * 64):
            self.assertEqual(self.check(run, None, "--sandbox", name), 3, self.said)
            self.assertIsNone(self.record("true"))

    def test_only_the_approved_bytes_are_the_profile(self):
        run = self.run_line(done="true")
        sha = self.profile("easy")
        for spec in ("easy", "easy@" + "0" * 64):
            self.assertEqual(self.check(run, None, "--sandbox", spec), 3, self.said)
            self.assertIn("is not the one the owner approved for this project (its sha256 is %s" % sha[:12], self.said)
        away = os.path.join(self.d, "elsewhere")  # the variable of the gate moves nothing here
        os.rename(os.path.join(self.conf, "check-record", "profiles"), away)
        self.assertEqual(self.check(run, None, "--sandbox", "easy@" + sha, CHECK_RECORD_PROFILES=away), 3, self.said)
        self.assertIn("no sandbox profile easy", self.said)
        for name in ("terminal", "default"):
            self.profile(name)
            self.assertEqual(self.check(run, None, "--sandbox", name), 3, self.said)
            self.assertIn("%s.json has the name of a profile that is built into qargi" % name, self.said)
        self.assertEqual(self.check(run), 3, self.said)  # terminal is what a project without the answer has

    def test_a_path_that_a_file_of_the_task_is_found_in(self):
        tip = self.commit("a shell", {"bash": "#!/bin/sh\nexit 0\n", "bin/bash": "#!/bin/sh\nexit 0\n"})
        self.git("update-index", "--chmod=+x", "bash", "bin/bash")
        self.git("commit", "-q", "-m", "it runs")
        tip = self.git("rev-parse", "HEAD").strip()
        run = self.run_line(done="exit 1")
        os.makedirs(os.path.join(run, "clone", "bin"))
        link = os.path.join(self.d, "link")
        os.symlink(os.path.join(self.repo, "bin"), link)
        os.makedirs(os.path.join(self.d, "apart"))
        cwd = os.path.join(self.d, "apart", "cwd")
        os.symlink("/proc/self/cwd/bin", cwd)
        for entry, why in (("", "'' (empty: "), (".", "'.' (relative: "), ("bin", "'bin' (relative: "), (self.repo + "/bin", "'%s/bin' (inside '%s', " % (self.repo, self.repo)),
                           (link, "'%s' (inside '%s', " % (link, self.repo)), (run + "/clone/bin", "'%s/clone/bin' (inside " % run),
                           ("/proc/self/cwd/bin", "'/proc/self/cwd/bin' (it leads through /proc, "), (cwd, "'%s' (it leads through /proc, " % cwd)):
            for path in (entry + ":/usr/bin:/bin", "/usr/bin:/bin:" + entry):
                self.assertEqual(self.check(run, tip, PATH=path), 2, (path, self.said))
                self.assertIn("PATH has " + why, self.said)
                self.assertFalse(os.path.exists(os.path.join(self.state, "task-checks")), path)
        own = "own@" + self.profile("own", env={"pass": [], "set": [{"name": "PATH", "value": ".:/usr/bin:/bin"}]})
        self.assertEqual(self.check(run, tip, "--sandbox", own), 2, self.said)
        self.need_sandbox()
        self.assertEqual(self.check(run, tip, PATH=os.path.join(self.d, "apart") + ":/usr/bin:/bin"), 1, self.said)

    def test_a_partial_clone_without_the_files_gives_no_verdict(self):
        self.need_sandbox()
        self.git("config", "uploadpack.allowFilter", "true")
        part = os.path.join(self.d, "part")
        subprocess.run([*GIT, "clone", "-q", "--filter=blob:none", "--no-checkout", "file://" + self.repo, part], check=True, capture_output=True)
        full, self.repo = self.repo, part
        run = self.run_line(done="! test -e tests/check.sh")
        self.assertEqual(self.check(run), 3, self.said)
        self.assertIn("object(s) of it are not in this repository, a partial or damaged clone: git -C %s fetch --refetch --no-filter REMOTE" % part, self.said)
        self.repo = full
        self.assertIsNone(self.record("! test -e tests/check.sh"))
        subprocess.run([*GIT, "-C", part, "fetch", "-q", "--refetch", "--no-filter", "origin"], check=True, capture_output=True)
        self.assertEqual(subprocess.run([*GIT, "-C", part, "rev-list", "--objects", "--missing=print", "--no-walk", self.tip], check=True, capture_output=True,
                                        text=True).stdout.count("?"), 0)  # the command that the text names brings them

    def test_the_profile_of_the_page_is_one(self):
        with open(os.path.join(ROOT, "docs/flow/task-check.md")) as f:
            code = f.read().split("<<'PY'\n")[1].split("\nPY\n")[0]
        for n in ("go/pkg/mod", "sdk/go"):
            os.makedirs(os.path.join(self.d, n))
        p = subprocess.run([sys.executable, "-I", "-c", code], env=dict(self.env, HOME=self.d), capture_output=True, check=True)
        with open(os.path.join(self.conf, "go.json"), "wb") as f:
            f.write(p.stdout)
        profile, _, _ = G.load_profile("go", self.conf)
        self.assertEqual((profile["terminal"], [b["path"] for b in profile["binds"]]), ("private", [self.d + "/go/pkg/mod", self.d + "/sdk/go"]))
        G.check_binds_exist(profile)

    def test_a_run_without_a_done_or_a_line(self):
        self.assertEqual(self.check(self.run_line(done=None)), 3)
        self.assertIn("no DONE", self.said)
        self.assertEqual(self.check(os.path.join(self.d, "runs", "qargi.zzzzzz")), 3)

    def test_a_file_that_is_no_record_is_no_pass_and_stays(self):
        run = self.run_line(done="true")
        base = os.path.join(self.state, "task-checks", self.git("rev-parse", self.tip + "^{tree}"), "%s.%s.json" % (T.sha("true"), BOX))
        os.makedirs(os.path.dirname(base))
        good = {"schema": T.SCHEMA, "result": "pass", "exit": 0, "tree": os.path.basename(os.path.dirname(base)), "commit": self.tip, "done": "true",
                "done_sha256": T.sha("true"), "profile": {"id": "terminal", "sha256": BOX}, "log": {"path": "/nowhere", "sha256": ""}}
        for bad in ({}, dict(good, done="false"), dict(good, done="false", done_sha256=T.sha("false")), dict(good, tree="0" * 40), dict(good, exit=1),
                    dict(good, result="ok"), dict(good, schema="other/1"), dict(good, profile={"id": "terminal", "sha256": "0" * 64})):
            with open(base, "w") as f:
                json.dump(bad, f)
            os.chmod(base, 0o600)
            self.assertEqual(self.check(run), 3, bad)
        os.unlink(base)
        with open(base + ".real", "w") as f:
            json.dump(good, f)
        os.chmod(base + ".real", 0o600)
        os.symlink(base + ".real", base)
        self.assertEqual(self.check(run), 3, self.said)
        os.rename(base + ".real", base)
        self.assertEqual(self.check(run), 0, self.said)  # the same bytes in a plain file


class Merge(Base):
    """Which runs `gate` names. The records are written by hand: no sandbox is needed."""

    def verdict(self, commit, done, result="pass", box=("terminal", BOX), **more):
        os.environ["QARGI_STATE"] = self.state
        self.addCleanup(os.environ.pop, "QARGI_STATE", None)
        tree = self.git("rev-parse", commit + "^{tree}")
        os.makedirs(os.path.dirname(T.record_base(tree, done, box[1])), exist_ok=True)
        T.store({"schema": T.SCHEMA, "result": result, "exit": int(result == "fail"), "tree": tree, "commit": commit, "done": done, "done_sha256": T.sha(done),
                 "profile": {"id": box[0], "sha256": box[1]}, "log": {"path": "/log", "sha256": ""}, **more})

    def gate(self, branch="agent/x", head="agent/x", target="develop", *more):
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "task_check.py"), "gate", "--repo", self.repo, "--target", target, "--head", head,
                            "--branch", branch, *more], env=self.env, capture_output=True, text=True)
        self.assertEqual(p.stderr, "")
        rows = [line.split("\t") for line in p.stdout.splitlines()]
        self.notes = [r[3] for r in rows if r[0] in T.SAID]
        rows = [r for r in rows if r[0] not in T.SAID]
        self.whys = [r[3] for r in rows]
        self.assertEqual(p.returncode, 1 if rows else 0)
        return [(r[0], os.path.basename(r[1]), r[2]) for r in rows]

    def applied(self, branch="agent/x", tip=None):
        return {"applied_tip": {"branch": branch, "base": self.base, "tip": tip or self.tip}}

    def test_the_task_branch_needs_a_pass_on_its_tip(self):
        run = self.run_line(done="make a", **self.applied())
        self.assertEqual(self.gate(), [("missing", os.path.basename(run), "agent/x")])
        self.verdict(self.tip, "make b")                                               # the pass of another check
        self.assertEqual(self.gate(), [("missing", os.path.basename(run), "agent/x")])
        self.verdict(self.tip, "make a")
        self.assertEqual(self.gate(), [])
        fix = self.commit("a fix", {"tracked.txt": "fixed\n"})
        self.assertEqual(self.gate(), [("missing", os.path.basename(run), "agent/x")])
        self.verdict(fix, "make a", "fail")
        self.assertEqual(self.gate(), [("failed", os.path.basename(run), "agent/x")])

    def test_a_verdict_of_another_profile_is_none(self):
        run = os.path.basename(self.run_line(done="make a", **self.applied()))
        self.verdict(self.tip, "make a")
        mine = self.profile("mine", binds=[{"mode": "ro", "path": "/opt"}])
        self.assertEqual(self.gate("agent/x", "agent/x", "develop", "--sandbox", "mine@" + mine), [("missing", run, "agent/x")])
        self.assertIn("a pass in another sandbox profile (terminal %s) is recorded and does not count: the profile of the project is now mine, %s" % (BOX[:12], mine[:12]),
                      self.whys[0])
        self.verdict(self.tip, "make a", "fail", ("mine", mine))
        self.assertEqual(self.gate("agent/x", "agent/x", "develop", "--sandbox", "mine@" + mine), [("failed", run, "agent/x")])
        self.assertEqual(self.gate(), [("failed", run, "agent/x")])

    def test_another_name_a_hand_merge_and_a_checked_fix(self):
        run = self.run_line(done="make a", cleaned="2026-01-01T00:00:00Z", **self.applied())
        self.git("branch", "mine")
        self.assertEqual(self.gate("mine", "mine"), [("missing", os.path.basename(run), "agent/x")])
        self.git("checkout", "-q", "-b", "feature/f", "develop")
        self.git("merge", "-q", "--no-ff", "-m", "by hand", "mine")
        self.assertEqual(self.gate("feature/f", "feature/f"), [("missing", os.path.basename(run), "agent/x")])
        self.verdict(self.tip, "make a", "fail")
        self.assertEqual(self.gate("feature/f", "feature/f"), [("failed", os.path.basename(run), "agent/x")])
        self.commit("elsewhere", {"other.txt": "x\n"})
        self.git("checkout", "-q", "mine")
        fix = self.commit("a fix", {"tracked.txt": "fixed\n"})
        self.verdict(fix, "make a")
        self.assertEqual(self.gate("feature/f", "feature/f"), [("failed", os.path.basename(run), "agent/x")])  # the fix is not in it
        self.assertEqual(self.gate("mine", "mine"), [])

    def test_the_tip_needs_the_pass_whatever_the_branch_is_called(self):
        run = os.path.basename(self.run_line(done="make a", project="demo", **self.applied("lead/x")))
        self.verdict(self.tip, "make a")
        self.git("branch", "-m", "agent/x", "lead/x")
        self.assertEqual(self.gate("lead/x", "lead/x"), [])
        bad = self.commit("on top", {"tracked.txt": "worse\n"})
        self.assertEqual(self.gate("lead/x", "lead/x"), [("missing", run, "lead/x")])
        for name in ("renamed", "agent/renamed"):
            self.git("branch", "-f", name, "lead/x")
            self.assertEqual(self.gate(name, name), [("missing", run, name)])
            self.assertTrue(self.whys[0].endswith("qargi review done %s --at %s" % (next(iter(self.runs)), name)), self.whys)
        self.git("checkout", "-q", "-b", "feature/f", "develop")
        self.git("merge", "-q", "--no-ff", "-m", "by hand", "lead/x")
        self.assertEqual(self.gate("feature/f", "feature/f"), [])  # what follows in a feature is covered by the suite
        self.verdict(bad, "make a", "fail")
        self.assertEqual(self.gate("renamed", "renamed"), [("failed", run, "renamed")])

    def test_a_repository_that_moved_is_still_the_runs(self):
        run = os.path.basename(self.run_line(done="make a", project="demo", repo=os.path.join(self.d, "before"), **self.applied()))
        self.verdict(self.tip, "make a")
        self.commit("on top", {"tracked.txt": "worse\n"})
        self.assertEqual(self.gate("agent/x", "agent/x", "develop", "--project", "demo"), [("missing", run, "agent/x")])

    def test_a_damaged_apply_record_stops_its_own_project_only(self):
        self.run_line(done="make a", project="demo", **self.applied())
        self.verdict(self.tip, "make a")
        other = self.run_line("qargi.bbbbbb", project="other", slug="y", repo=os.path.join(self.d, "elsewhere"))
        os.mkdir(os.path.join(self.state, "apply"))
        rec = os.path.join(self.state, "apply", os.path.basename(other) + ".json")
        for text in ("{", '{"status": "done"}'):
            with open(rec, "w") as f:
                f.write(text)
            self.assertEqual(self.gate("agent/x", "agent/x", "develop", "--project", "demo"), [])
        with open(rec, "w") as f:
            f.write("{")
        self.run_line("qargi.bbbbbb", project="demo", slug="y")
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "task_check.py"), "gate", "--repo", self.repo, "--target", "develop", "--head", "agent/x",
                            "--branch", "agent/x", "--project", "demo"], env=self.env, capture_output=True, text=True)
        self.assertEqual((p.returncode, rec in p.stderr), (3, True), p.stderr)

    def test_a_stacked_run_and_work_that_is_in_the_target(self):
        low = self.run_line("qargi.lowlow", "make low", slug="low", **self.applied("agent/low"))
        top = self.commit("stacked", {"top.txt": "x\n"})
        self.run_line("qargi.toptop", "make top", **self.applied(tip=top))
        self.verdict(top, "make top")
        self.assertEqual(self.gate(), [("missing", os.path.basename(low), "agent/low")])
        self.git("branch", "-f", "develop", self.tip)
        self.assertEqual(self.gate(), [])

    def test_a_run_applied_by_hand_or_before_the_upgrade(self):
        run = self.run_line(done="make a")
        self.assertEqual(self.gate(), [("missing", os.path.basename(run), "agent/x")])
        old = self.run_line(done=None, **self.applied())
        self.assertEqual(self.gate(), [("missing", os.path.basename(old), "agent/x")])
        self.assertIn("qargi review done %s --done 'COMMAND'" % old, self.whys[0])
        self.run_line(done="make a", done_from="lead", **self.applied())
        self.verdict(self.tip, "make a")
        self.assertEqual((self.gate(), self.notes), ([], ["check named by the lead: make a"]))

    def test_a_task_branch_without_a_run_needs_a_check_too(self):
        self.run_line(done="make a", **{"class": "read-only"})
        self.assertEqual(self.gate(), [("missing", "x", "agent/x")])
        self.assertIn("qargi review done --branch agent/x --done 'COMMAND'", self.whys[0])
        self.git("branch", "mine")
        self.assertEqual(self.gate("mine", "mine"), [])  # no run and no task branch: nothing says that it is a task
        self.assertEqual([n[:14] for n in self.notes], ["no task check:"])
        self.verdict(self.tip, "make a", done_from="lead")
        self.assertEqual((self.gate(), self.notes), ([], ["check named by the lead: make a"]))
        self.verdict(self.tip, "make b", "fail", done_from="lead")
        self.assertEqual(self.gate(), [("failed", "x", "agent/x")])

    def test_the_fail_of_a_replaced_check_counts_for_its_tree(self):
        run = os.path.basename(self.run_line(done="make b", done_replaced=[{"old": "make a", "new": "make b", "why": "a\tis gone"}], **self.applied()))
        self.verdict(self.tip, "make b")
        self.assertEqual((self.gate(), self.notes), ([], ["check replaced by the lead: make a -> make b (a is gone)"]))
        self.verdict(self.tip, "make a", "fail", ("mine", "0" * 64))
        self.assertEqual((self.gate(), self.notes), ([("failed", run, "agent/x")], []))
        self.verdict(self.commit("a fix", {"tracked.txt": "fixed\n"}), "make b")
        self.assertEqual(self.gate(), [])

    def test_the_failed_check_of_an_earlier_run_is_named(self):
        self.git("branch", "gone", self.tip)
        first = self.run_line("qargi.first1", done="make a", **self.applied("agent/x", self.git("rev-parse", "gone")))
        self.verdict(self.tip, "make a", "fail", run=first, ended="2026-01-01T00:00:00Z")
        self.git("checkout", "-q", "-B", "agent/x", "develop")
        tip = self.commit("again", {"tracked.txt": "again\n"})
        self.verdict(tip, "make b", run=self.run_line("qargi.second", done="make b", **self.applied(tip=tip)), ended="2026-01-02T00:00:00Z")
        for branch in ("agent/x", "feature/f"):
            self.assertEqual(self.gate(branch), [])
            self.assertEqual(self.notes, ["another check than the run of this task before it: make a failed for %s, log /log; this run has make b, which passed" % first])
        for change in ({"slug": "other"}, {"class": "read-only"}, {"repo": self.d}):
            self.run_line("qargi.first1", done="make a", **{**self.applied("agent/x", self.git("rev-parse", "gone")), **change})
            self.assertEqual((self.gate(), self.notes), ([], []), change)
        self.run_line("qargi.first1", done="make a", **self.applied("agent/x", self.git("rev-parse", "gone")))
        self.git("checkout", "-q", "gone")
        self.verdict(self.commit("older", {"tracked.txt": "older\n"}), "make a", run=first, ended="2025-12-31T00:00:00Z")
        self.gate()
        self.assertEqual([n[:14] for n in self.notes], ["another check "])  # a pass before the failure takes nothing back
        self.verdict(self.commit("worse", {"tracked.txt": "worse\n"}), "make a", "fail", run=first, ended="2026-01-01T06:00:00Z")
        self.verdict(self.commit("mended", {"tracked.txt": "mended\n"}), "make a", run=first, ended="2026-01-01T03:00:00Z")
        self.gate()
        self.assertEqual([n[:14] for n in self.notes], ["another check "])                  # nor one before the last failure
        self.verdict(self.commit("mended again", {"tracked.txt": "again mended\n"}), "make a", run=first, ended="2026-01-01T09:00:00Z")
        self.assertEqual((self.gate(), self.notes), ([], []))

    def test_a_release_branch_is_asked_what_a_feature_is(self):
        run = self.run_line(done="make a", **self.applied())
        self.verdict(self.tip, "make a")
        self.git("branch", "rel-1", self.commit("mine", {"mine.txt": "x\n"}))
        self.assertEqual(self.gate("rel-1", "rel-1"), [("missing", os.path.basename(run), "rel-1")])
        self.assertEqual((self.gate("rel-1", "rel-1", "develop", "--kind", "release"), self.notes), ([], []))
        self.verdict("rel-1", "make b", "fail", branch="rel-1")
        self.assertEqual([k for k, _, _ in self.gate("rel-1", "rel-1", "develop", "--kind", "release")], ["failed"])

    def test_a_feature_that_nothing_was_checked_on_is_named_when_it_is_merged(self):
        for kind, want in (("merge", ["no task check:"]), ("", []), ("release", [])):
            self.assertEqual((self.gate("feature/x", "agent/x", "develop", "--kind", kind), [n[:14] for n in self.notes]), ([], want))
        self.verdict(self.tip, "make a")
        self.assertEqual((self.gate("feature/x", "agent/x", "develop", "--kind", "merge"), self.notes), ([], []))

    def test_a_failure_of_the_content_stops_every_way_in(self):
        self.run_line(done="true", **self.applied())
        self.verdict(self.tip, "true")
        self.assertEqual(self.gate(), [])
        self.verdict(self.tip, "make a", "fail", run="/runs/first", branch="agent/first")
        for branch in ("agent/x", "agent/copy", "lead/copy", "feature/f"):
            self.git("branch", "-f", branch, self.tip) if branch != "agent/x" else None
            self.assertEqual([k for k, _, _ in self.gate(branch, branch)], ["failed"], branch)
        self.assertIn("make a", self.whys[0])
        after = self.commit("on top", {"other.txt": "x\n"})
        self.verdict(after, "true")
        self.assertEqual(self.gate(), [("failed", "first", "agent/first")])  # the pass of another command, which nobody named in its place
        self.assertIn("qargi review done --branch agent/x --done 'make a'", self.whys[0])
        self.verdict(after, "make b", branch="agent/x", replaced=[{"old": "make a", "new": "make b", "why": "gone"}])
        self.assertEqual((self.gate(), self.notes[-1]), ([], "check replaced by the lead: make a -> make b (gone)"))
        back = self.git("commit-tree", "-p", after, "-m", "back", self.tip + "^{tree}")
        self.git("checkout", "-q", "-B", "agent/x", back)
        self.assertEqual([k for k, _, _ in self.gate()], ["failed"])  # the content that failed, again

    def test_a_replaced_check_that_passes_later_is_replaced_no_more(self):
        self.verdict(self.tip, "make b", branch="agent/x", replaced=[{"old": "make a", "new": "make b", "why": "gone"}])
        self.verdict(self.commit("more", {"tracked.txt": "more\n"}), "make a", "fail")
        self.assertEqual([k for k, _, _ in self.gate("feature/f")], ["failed"])
        after = self.commit("a fix", {"tracked.txt": "fixed\n"})
        self.verdict(after, "make a", box=("mine", "0" * 64))
        self.gate("feature/f")
        self.assertEqual(self.notes, ["check replaced by the lead: make a -> make b (gone)"])  # a pass in another profile is none
        self.verdict(after, "make a")
        self.assertEqual((self.gate("feature/f"), self.notes), ([], []))

    def test_an_apply_record_stands_in_for_the_registry_line(self):
        run = self.run_line(done="make a", slug="other")
        os.mkdir(os.path.join(self.state, "apply"))
        with open(os.path.join(self.state, "apply", os.path.basename(run) + ".json"), "w") as f:
            json.dump({"status": "done", "branch": "agent/x", "base": self.base, "tip": self.tip}, f)
        self.assertEqual(self.gate(), [("missing", os.path.basename(run), "agent/x")])


class Words(unittest.TestCase):
    def test_a_pipe_that_loses_a_failure(self):
        for line, want in (("a | tail", True), ("a |& tail", True), ("a || b", False), ("set -o pipefail; a | b", False), ("echo 'a | b'", False), ("a && b", False)):
            self.assertEqual(done_words.piped(line), want, line)

    def test_a_line_that_loses_a_failure(self):
        for line, want in (("a; b", True), ("a & b", True), ("cd x; (make)", True), ("a && b", False), ("a | b", False), ("a;", False), ("set -e; a; b", False),
                           ("set -eu; a; b", False), ("if a; then b; fi", False), ("for i in 1 2; do a; done", False), ("echo 'a; b'", False)):
            self.assertEqual(done_words.joined(line), want, line)


if __name__ == "__main__":
    unittest.main()

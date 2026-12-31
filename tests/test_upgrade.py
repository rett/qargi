#!/usr/bin/env python3
"""qargi upgrade against a local origin and a stub install.sh. Offline; temporary state. Run: python3 tests/test_upgrade.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import fcntl, hashlib, json, os, re, shlex, shutil, signal, subprocess, sys, tempfile, time, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin", "qargi")
os.chdir(tempfile.gettempdir())   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
INSTALL = '#!/bin/sh\necho "$@" >> "$QARGI_TEST_MARK"\n'
sys.path.insert(0, os.path.join(ROOT, "lib"))
import install_record as IR  # noqa: E402
import packs_check as PC  # noqa: E402
import owner_sig_harness as H  # noqa: E402


def git(cwd, *a):
    return subprocess.run(GIT + ["-C", cwd, *a], capture_output=True, text=True, check=True).stdout.strip()


class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.origin, self.tool, self.home = (os.path.join(self.t, x) for x in ("origin", "tool", ".qargi"))
        self.conf, self.state = (os.path.join(self.home, x) for x in ("config", "state"))
        self.mark = os.path.join(self.t, "mark")
        for d in (self.conf, self.state):
            os.makedirs(d)
        subprocess.run(["git", "init", "-q", "-b", "develop", self.origin], check=True)
        self.commit("0.1.0", "first")
        subprocess.run(["git", "clone", "-q", self.origin, self.tool], check=True)
        with open(os.path.join(self.conf, "install.json"), "w") as f:
            json.dump({"tool_root": self.tool}, f)
        self.runtime(self.conf, "claude-code")
        with open(os.path.join(self.conf, "agents.json"), "w") as f:
            json.dump({"schema": 2, "projects": {"alpha": {"forge": {}}, "beta": {"forge": {}, "scribe": {}}}}, f)
        self.env = dict(os.environ, HOME=self.t, QARGI_HOME=self.home, QARGI_SUDO="", QARGI_TEST_MARK=self.mark)
        for k in ("QARGI_CONF", "QARGI_STATE"):                        # the installed tool's data are in the home: another place is a condition of its own
            self.env.pop(k)
        self.env["GIT_CONFIG_GLOBAL"] = os.path.join(self.t, "gitconfig")     # the upgrade drops the git variables of its caller, so what tests/hermetic.py sets there is said here
        with open(self.env["GIT_CONFIG_GLOBAL"], "w") as f:
            f.write("[maintenance]\n\tauto = false\n")

    def runtime(self, conf, name):
        """Record the lead skills of runtime NAME for the install in conf, as install.sh does (lib/install_record.py writes the manifest)."""
        root = os.path.join(self.t, "." + name, "skills")
        os.makedirs(os.path.join(conf, "install.d"), exist_ok=True)
        IR.write(os.path.join(conf, "install.d", "runtime-%s.manifest" % name), {"kind": "runtime", "name": name, "root": [root], "data": [], "slot": []},
                 [("L", os.path.join(root, "qargi-task"), os.path.join(self.tool, "skills", "qargi-task"))])
        return root

    def commit(self, version, msg):
        with open(os.path.join(self.origin, "VERSION"), "w") as f:
            f.write(version + "\n")
        with open(os.path.join(self.origin, "install.sh"), "w") as f:
            f.write(INSTALL)
        os.chmod(os.path.join(self.origin, "install.sh"), 0o755)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", msg)

    def q(self, *a):
        return subprocess.run([BIN, "upgrade", *a], capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL)

    def head(self):
        return git(self.tool, "rev-parse", "HEAD")

    def test_up_to_date(self):
        r = self.q("--branch", "develop")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already at", r.stdout)

    def test_plan_then_apply(self):
        before = self.head()
        self.commit("0.2.0", "second change")
        r = self.q("--branch", "develop")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("second change", r.stdout)
        self.assertIn("0.1.0 -> 0.2.0", r.stdout)
        self.assertEqual(self.head(), before)                         # a plan changes the checkout's files not at all
        self.assertFalse(os.path.exists(self.mark))
        tok = [l.split()[2] for l in r.stdout.splitlines() if l.startswith("plan token")][0]
        self.assertNotEqual(self.q("--branch", "develop", "--plan", "000000000000", "--approved", "x").returncode, 0)
        self.assertEqual(self.head(), before)
        r = self.q("--branch", "develop", "--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.head(), git(self.origin, "rev-parse", "HEAD"))
        self.assertEqual(self.marked(), "--user\n")                   # install.sh --user ran: it relinks every recorded runtime itself
        self.assertNotIn("qargi agent refresh", r.stdout)             # no list of every member
        self.assertRegex(r.stderr, re.escape(self.NOT_CHECKED).replace("%s", "exit 127: [^\n]*No such file or directory"))               # this checkout has no bin/qargi, so its check cannot run

    def test_a_target_that_cannot_go_on_with_a_waiting_finish_is_refused(self):
        os.makedirs(os.path.join(self.state, "finish-intent"))
        rec, sha = os.path.join(self.state, "finish-intent", "app-feature-fa.json"), "a" * 40
        with open(rec, "w") as f:
            json.dump({"schema": 3, "mode": "request", "phase": "sent", "old": sha, "merge": sha, "head": sha, "ctx": {}}, f)
        self.commit("0.2.0", "older kind")
        before, plan = self.head(), self.q("--branch", "develop")
        self.assertIn("cannot go on with a finish that waits: app: the finish of feature/fa waits for origin (sent)", plan.stdout)
        r = self.q("--branch", "develop", "--plan", re.search(r"^plan token: (\S+)", plan.stdout, re.M)[1], "--approved", "go")
        self.assertEqual((r.returncode, self.head()), (1, before), r.stdout + r.stderr)
        self.assertIn("refused [finish-request-waits]", r.stderr)
        os.mkdir(os.path.join(self.origin, "lib"))
        with open(os.path.join(self.origin, "lib", "finish_request.py"), "w") as f:
            f.write("SCHEMA = 3      # of the record\n")
        self.commit("0.3.0", "knows the record")
        self.assertNotIn("a finish that waits", self.q("--branch", "develop").stdout)
        self.assertEqual(self.apply_upgrade().returncode, 0)

    @unittest.skipIf(os.getuid() == 0, "root writes whatever the mode")
    def test_a_configuration_that_cannot_be_written_is_refused_before_the_checkout_moves(self):
        self.commit("0.2.0", "next")
        before = self.head()
        for d in (self.conf, os.path.join(self.conf, "install.d")):
            os.chmod(d, 0o500)
            try:
                r = self.apply_upgrade()
            finally:
                os.chmod(d, 0o700)
            self.assertEqual((r.returncode, self.head()), (1, before), r.stdout + r.stderr)
            self.assertIn("%s cannot be written (above), and install.sh --user of the target writes there; the installed checkout is not changed" % self.conf, r.stderr)
            self.assertFalse(os.path.exists(self.mark))
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([n for d in (self.conf, os.path.join(self.conf, "install.d")) for n in os.listdir(d) if n.startswith(".qargi-upgrade")], [])

    # ---- the end of an apply: every stored project, checked by the version now installed

    HEADING = "stored projects, checked by the version now installed (qargi doctor --stored, offline; nothing was changed):"
    NOT_CHECKED = "qargi: note: the stored projects were not checked (qargi doctor --stored: %s); run qargi doctor PROJECT for each"
    CHECKING = "checking every stored project with the version now installed (qargi doctor --stored, offline; at most 5 minutes)"

    def with_qargi(self, body, version="0.2.0"):
        """The next commit of the origin ships a bin/qargi that notes its arguments and runs the shell text BODY."""
        os.makedirs(os.path.join(self.origin, "bin"), exist_ok=True)
        path = os.path.join(self.origin, "bin", "qargi")
        with open(path, "w") as f:
            f.write('#!/bin/bash\necho "$*" >> "%s"\n%s\n' % (os.path.join(self.t, "doctor.log"), body))
        os.chmod(path, 0o755)
        self.commit(version, "ships qargi " + version)

    def test_the_plan_says_what_approving_runs_and_that_the_stored_projects_are_checked(self):
        self.commit("0.2.0", "next")
        lines = self.q("--branch", "develop").stdout.splitlines()
        self.assertEqual(lines[-3], "what approving runs: install.sh --user of the target commit, as you (it relinks the recorded runtimes and adds missing baseline packs to your library, unlinked); "
                                    "where you cannot write to the installed checkout, the git commands that move it and the compile of its lib/ to bytecode run with sudo (QARGI_SUDO names another command)")
        self.assertEqual(lines[-2], "after the apply, the version installed checks every stored project (qargi doctor --stored, offline); that check changes nothing")
        self.assertTrue(lines[-1].startswith("plan token: "), lines)

    def test_the_end_runs_the_check_of_the_new_checkout_once_with_the_lock_released(self):
        lock = os.path.join(self.state, "upgrade.lock")
        self.with_qargi('flock -n %s true && echo "ok  answers: alpha: valid"; echo "warn  members: beta: forge STALE"; echo "    fix: qargi agent refresh forge --project beta"; exit 1' % shlex.quote(lock))
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)                   # a finding is no failure of the upgrade
        lines = r.stdout.splitlines()
        i = lines.index(self.HEADING)
        self.assertTrue(lines[i - 2].startswith("upgraded "), lines)
        self.assertEqual(lines[i - 1], self.CHECKING)
        self.assertEqual(lines[i + 1:], ["ok  answers: alpha: valid", "warn  members: beta: forge STALE", "    fix: qargi agent refresh forge --project beta"])
        self.assertNotIn("were not checked", r.stderr)
        with open(os.path.join(self.t, "doctor.log")) as f:
            self.assertEqual(f.read(), "doctor --stored\n")

    def test_a_check_that_cannot_run_is_a_note_and_the_upgrade_has_succeeded(self):
        for n, (body, code) in enumerate((("echo 'qargi doctor: unknown option --stored' >&2; exit 2", "exit 2: qargi doctor: unknown option --stored"), ("echo half; exit 3", "exit 3"),
                                          ("echo 'timeout: failed to run command \u2018/a/qargi\u2019: \u00e9' >&2; exit 126", "exit 126: timeout: failed to run command '/a/qargi': ??"),
                                          ("printf 'Traceback\\nKeyError: \\033[31mx\\n' >&2; exit 1", "exit 1: KeyError: ?[31mx"))):
            self.with_qargi(body, "0.%d.0" % (n + 2))
            r = self.apply_upgrade()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("upgraded ", r.stdout)
            self.assertNotIn(self.HEADING, r.stdout)
            self.assertEqual([ln for ln in r.stderr.splitlines() if "stored projects" in ln], [self.NOT_CHECKED % code])

    def test_the_check_at_the_end_has_one_limit_and_leaves_no_verb_behind(self):
        """The real timeout runs with 1 second in the place of the 300 it is given; what the check started is ended with it."""
        self.with_qargi("echo half; sleep 60 & echo $! > %s; wait" % shlex.quote(os.path.join(self.t, "pid")))
        self.shim()
        with open(os.path.join(self.t, "bin", "timeout"), "w") as f:
            f.write('#!/bin/bash\n[ "$1 $2 $3" = "-k 10 300" ] || exit 99\nshift 3\nexec %s -k 10 1 "$@"\n' % shlex.quote(shutil.which("timeout")))
        os.chmod(f.name, 0o755)
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(self.NOT_CHECKED % "stopped at the limit of 5 minutes", r.stderr)
        self.assertIn(self.CHECKING, r.stdout.splitlines())
        self.assertNotIn("half", r.stdout)
        with open(os.path.join(self.t, "pid")) as f:
            pid = int(f.read())
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        self.assertTrue(state in ("", "Z"), state)

    def test_an_interrupt_during_the_check_at_the_end_stops_it_at_once(self):
        """The interrupt key signals the process group of the upgrade, which the check is not in: the upgrade ends at once, by the signal, and what the check
        started ends with it. The signal is put back to its default first: a test run in the background would hand on an ignored one."""
        note, tmp = os.path.join(self.t, "pid"), os.path.join(self.t, "tmp")
        os.mkdir(tmp)
        self.with_qargi("sleep 60 & echo $$ $! > %s.new; mv %s.new %s; wait" % ((shlex.quote(note),) * 3))
        tok = self.plan_token(self.q("--branch", "develop").stdout)
        p = subprocess.Popen([BIN, "upgrade", "--branch", "develop", "--plan", tok, "--approved", "go"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, env=dict(self.env, TMPDIR=tmp), start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        pids = []

        def running():
            r = subprocess.run(["ps", "-o", "pid=,stat=", "-p", ",".join(pids)], capture_output=True, text=True)
            return [ln.split()[0] for ln in r.stdout.splitlines() if not ln.split()[1].startswith("Z")]

        def end():
            for pid in running() if pids else ():
                os.kill(int(pid), signal.SIGKILL)
            if p.poll() is None:
                p.kill()
            p.communicate()
        self.addCleanup(end)
        until = time.monotonic() + 60
        while not os.path.exists(note) and p.poll() is None and time.monotonic() < until:
            time.sleep(0.05)
        with open(note) as f:
            pids += f.read().split()
        self.assertEqual(len(running()), 2)
        os.killpg(p.pid, signal.SIGINT)
        try:
            out, err = p.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            self.fail("the upgrade did not end within 15 seconds of the interrupt")
        until = time.monotonic() + 5
        while running() and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual(running(), [], "what the check started still runs")
        self.assertIn(p.returncode, (-signal.SIGINT, 128 + signal.SIGINT), err)
        self.assertEqual((out.splitlines()[-1], "were not checked" in err), (self.CHECKING, False))
        self.assertEqual(os.listdir(tmp), [])

    def test_the_real_check_at_the_end_names_the_project_and_the_command(self):
        os.makedirs(os.path.join(self.conf, "projects"))
        with open(os.path.join(self.conf, "projects", "beta.json"), "w") as f:
            json.dump({"schema": 1, "project": "beta", "budget_cents": "many"}, f)
        self.with_qargi('exec %s "$@"' % shlex.quote(BIN))
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(self.HEADING + "\nwarn  answers: beta: not valid (", r.stdout)
        self.assertIn("    fix: qargi project validate beta; change an answer with", r.stdout)

    def old_home(self, body):
        """A hermetic home (QARGI_HOME, nothing else named) whose config holds the installed-tool record and an agents.json of the given text."""
        home = os.path.join(self.t, "h")
        conf = os.path.join(home, "config")
        os.makedirs(conf)
        with open(os.path.join(conf, "install.json"), "w") as f:
            json.dump({"tool_root": self.tool}, f)
        self.runtime(conf, "claude-code")
        path = os.path.join(conf, "agents.json")
        with open(path, "w") as f:
            f.write(body)
        self.env = {k: v for k, v in dict(os.environ, HOME=self.t, QARGI_HOME=home, QARGI_SUDO="", QARGI_TEST_MARK=self.mark).items()
                    if k not in ("QARGI_CONF", "QARGI_STATE")}
        return path

    def test_upgrade_says_nothing_about_the_shape_of_the_members_file(self):
        """The plan and the apply neither read the shape of agents.json nor warn about it (no migration aid for an older shape), and leave the file alone."""
        old = json.dumps({"worker": {"abilities": ["build"], "file": "/x/worker.md", "project": None, "seq": 1}})
        for n, body in enumerate((old, '{"schema": 2, "projects": {}}', "{}")):
            path = self.old_home(body)
            self.commit("0.%d.0" % (n + 2), "next %d" % n)
            r = self.q("--branch", "develop")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("plan token", r.stdout)
            self.assertNotIn("agents.json", r.stdout + r.stderr, body)
            tok = [l.split()[2] for l in r.stdout.splitlines() if l.startswith("plan token")][0]
            r = self.q("--branch", "develop", "--plan", tok, "--approved", "go")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("agents.json", r.stdout + r.stderr, body)
            self.assertNotIn("every agent verb refuses", r.stdout + r.stderr, body)
            self.assertEqual(open(path).read(), body)
            subprocess.run(["rm", "-rf", os.path.join(self.t, "h")], check=True)

    def test_default_branch_is_the_current_one(self):
        self.commit("0.2.0", "next")
        self.assertIn("develop", self.q().stdout)

    def test_not_a_fast_forward_is_refused(self):
        self.commit("0.2.0", "second")
        git(self.tool, "fetch", "-q", "origin")
        git(self.tool, "merge", "-q", "--ff-only", "origin/develop")
        git(self.origin, "reset", "-q", "--hard", "HEAD~1")
        self.commit("0.3.0", "rewritten")                            # origin no longer contains what is installed
        r = self.q("--branch", "develop")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not a fast-forward", r.stderr)

    def test_tag_is_checked_out_detached(self):
        git(self.origin, "tag", "v0.1.0")
        self.commit("0.2.0", "second")
        tok = [l.split()[2] for l in self.q("--tag", "v0.1.0").stdout.splitlines() if l.startswith("plan token")]
        self.assertEqual(tok, [])                                     # already at the tag's commit? no: the tool is at v0.1.0
        git(self.tool, "fetch", "-q", "origin")
        git(self.tool, "merge", "-q", "--ff-only", "origin/develop")  # now ahead of the tag
        tok = [l.split()[2] for l in self.q("--tag", "v0.1.0").stdout.splitlines() if l.startswith("plan token")][0]
        r = self.q("--tag", "v0.1.0", "--plan", tok, "--approved", "back to the tag")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(git(self.tool, "branch", "--show-current"), "")
        self.assertEqual(open(os.path.join(self.tool, "VERSION")).read().strip(), "0.1.0")

    def test_bad_names_and_unknown_refs(self):
        self.assertNotEqual(self.q("--branch", "--upload-pack=x").returncode, 0)
        self.assertNotEqual(self.q("--branch", "a b").returncode, 0)
        self.assertNotEqual(self.q("--branch", "nosuch").returncode, 0)
        self.assertNotEqual(self.q("--branch", "develop", "--tag", "v1").returncode, 0)

    def test_no_install_record(self):
        os.remove(os.path.join(self.conf, "install.json"))
        r = self.q("--branch", "develop")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no installed tool", r.stderr)

    def with_lib(self, version):
        os.makedirs(os.path.join(self.origin, "lib"), exist_ok=True)
        with open(os.path.join(self.origin, "lib", "mod.py"), "w") as f:
            f.write("X = %r\n" % version)
        self.commit(version, "with lib " + version)

    def apply_upgrade(self):
        tok = [l.split()[2] for l in self.q("--branch", "develop").stdout.splitlines() if l.startswith("plan token")][0]
        return self.q("--branch", "develop", "--plan", tok, "--approved", "go")

    def test_the_root_owned_checkout_is_compiled_through_sudo(self):
        """A checkout the user cannot write to: the git writes and the bytecode of lib/ (bin/qargi imports the guard from it) go through QARGI_SUDO,
        before install.sh --user runs; a failed compile is a note, not a failure of the upgrade."""
        log = os.path.join(self.t, "sudo.log")
        stub = os.path.join(self.t, "sudo")
        with open(stub, "w") as f:                                   # a sudo that notes its command, and lets the (not really root-owned) checkout be written
            f.write('#!/bin/sh\necho "$*" >> "$QARGI_TEST_SUDO"\nchmod u+w "$QARGI_TEST_TOOL/.git"\ncase "$*" in *compileall*) [ -z "$QARGI_TEST_NOCOMPILE" ] || exit 1;; esac\n"$@"; rc=$?\nchmod a-w "$QARGI_TEST_TOOL/.git"\nexit $rc\n')
        os.chmod(stub, 0o755)
        self.with_lib("0.2.0")
        self.env.update(QARGI_SUDO=stub, QARGI_TEST_SUDO=log, QARGI_TEST_TOOL=self.tool)
        os.chmod(os.path.join(self.tool, ".git"), 0o555)
        try:
            r = self.apply_upgrade()
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(log) as f:
                calls = f.read().splitlines()
            self.assertTrue(any("git" in c and "merge" in c for c in calls), calls)
            self.assertTrue(any(c.endswith("python3 -I -m compileall -q %s" % os.path.join(self.tool, "lib")) for c in calls), calls)
            self.assertTrue(any(n.startswith("mod.") for n in os.listdir(os.path.join(self.tool, "lib", "__pycache__"))))
            with open(self.mark) as f:
                self.assertIn("--user", f.read())                    # install.sh --user ran after it
            self.with_lib("0.3.0")
            self.env["QARGI_TEST_NOCOMPILE"] = "1"
            r = self.apply_upgrade()
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("bytecode", r.stderr)
            self.assertIn("upgraded", r.stdout)
        finally:
            os.chmod(os.path.join(self.tool, ".git"), 0o755)

    def test_a_checkout_the_user_can_write_is_left_to_install_sh(self):
        self.with_lib("0.2.0")
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tool, "lib", "__pycache__")))   # install.sh --user compiles it (a stub here)

    def marked(self):
        """What the stub install.sh was called with, one line per call."""
        with open(self.mark) as f:
            return f.read()

    def plan_token(self, out):
        return [l.split()[2] for l in out.splitlines() if l.startswith("plan token")][0]

    def test_the_plan_lists_every_recorded_runtime(self):
        claude = os.path.join(self.t, ".claude-code", "skills")
        codex = self.runtime(self.conf, "codex")
        self.commit("0.2.0", "next")
        r = self.q("--branch", "develop")
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        i = lines.index("runtimes recorded for the install (install.sh --user of the new checkout refreshes each):")
        self.assertEqual(lines[i + 1:i + 3], ["  claude-code in " + claude, "  codex in " + codex])
        self.assertTrue(lines[i + 5].startswith("plan token"), lines)

    def test_the_token_covers_the_runtimes(self):
        """A runtime recorded between the plan and the apply makes the plan stale: refused as plan-stale, naming what moved, and nothing is moved."""
        before = self.head()
        self.commit("0.2.0", "next")
        tok = self.plan_token(self.q("--branch", "develop").stdout)
        self.runtime(self.conf, "codex")
        r = self.q("--branch", "develop", "--plan", tok, "--approved", "go")
        self.stale(r, "runtime")
        self.assertEqual(self.head(), before)
        new = self.plan_token(self.q("--branch", "develop").stdout)
        self.assertNotEqual(new, tok)
        r = self.q("--branch", "develop", "--plan", new, "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.marked(), "--user\n")

    def stale(self, r, moved):
        """R is an apply refused as plan-stale (exit 1) by the verb upgrade, with the labels MOVED (the first three and how many more); install.sh did not run, no words are recorded."""
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("refused [plan-stale]", r.stderr)
        self.assertEqual(json.loads(r.stderr.splitlines()[0].split(" ", 1)[1])["verb"], "upgrade")
        self.assertIn("is no longer the one shown (moved: %s)" % moved, r.stderr)
        self.assertFalse(os.path.exists(self.mark))
        self.assertFalse(os.path.exists(os.path.join(self.state, "audit.log")))

    # ---- the plan of a tag: its object, its signature, the note, and what the token covers

    def lines(self, out, *starts):
        """The lines of OUT that start so, without those on the owner's words (needs()) and the one on the origin."""
        return [ln for ln in out.splitlines() if ln.startswith(starts) and not ln.startswith(("note: needs ", "note: origin is "))]

    def tagged(self, *args, version="0.2.0"):
        """A new commit of the origin with the tag v1 made by `git ARGS v1`; the id refs/tags/v1 holds."""
        self.commit(version, "release " + version)
        git(self.origin, *args, "v1")
        return git(self.origin, "rev-parse", "refs/tags/v1")

    def shim(self, python="", git_=""):
        """A python3 and a git first on PATH that run the shell text PYTHON and GIT_ before the real ones (REAL names the real program there)."""
        d = os.path.join(self.t, "bin")
        os.makedirs(d, exist_ok=True)
        for name, body in (("python3", python), ("git", git_)):
            path = os.path.join(d, name)
            if not body:
                if os.path.exists(path):
                    os.remove(path)
                continue
            real = shutil.which(name)
            with open(path, "w") as f:
                f.write('#!/bin/bash\nREAL=%s\n%s\nexec "$REAL" "$@"\n' % (shlex.quote(real), body))
            os.chmod(path, 0o755)
        self.env["PATH"] = d + os.pathsep + os.environ["PATH"]

    TAG_STATE = '[ "${2##*/}:${3:-}" = release_sign.py:tag-state ]'

    def signed_host(self):
        """An owner key listed for git in a scratch signers file that the helper reads through its function argument (no variable of qargi moves it); the
        signed tag v1 on a new commit. -> (tag object, the signers file, the public key, its fingerprint)."""
        keys = os.path.join(self.t, "keys")
        os.makedirs(keys, mode=0o700)
        priv, pub = H.software_key(keys)
        plain = H.decrypted_copy(priv, os.path.join(keys, "owner.plain")) or os.path.join(keys, "owner.plain")
        root = os.path.join(self.t, "root")
        H.signers(root, ['owner@test.invalid namespaces="git" ' + pub])
        path = os.path.join(root, "qargi-home", "owner_signers")
        drv = os.path.join(self.t, "driver.py")
        with open(drv, "w") as f:
            f.write("import os, sys\nsys.path[:0] = [%r]\nimport release_sign\nr = %r\n"
                    "sys.exit(release_sign.main(sys.argv[3:], trust={'root': r, 'home': os.path.join(r, 'qargi-home'), 'root_uid': os.geteuid()}))\n"
                    % (os.path.join(ROOT, "lib"), root))
        self.shim(python='if %s; then exec "$REAL" -I %s "$@"; fi' % (self.TAG_STATE, shlex.quote(drv)))
        oid = self.tagged("-c", "gpg.format=ssh", "-c", "user.signingkey=" + plain, "tag", "-s", "-m", "v1")
        with open(os.path.join(keys, "pub"), "w") as f:
            f.write(pub + "\n")
        fp = subprocess.run(["ssh-keygen", "-lf", os.path.join(keys, "pub")], capture_output=True, text=True, check=True).stdout.split()[1]
        return oid, path, pub, fp

    def shown(self, tok):
        """[(label, value)] of the plan record of the token TOK, and its verb and target, as qargi plan show reads them."""
        r = subprocess.run([BIN, "plan", "show", tok, "--json"], capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = json.loads(r.stdout)
        return [(x["label"], x["value"]) for x in d["lines"]], d["verb"], d["target"]

    SHOWN = "; shown only, the apply does not refuse it"

    @H.needs_owner_tools
    def test_the_plan_of_a_tag_says_what_its_signature_is(self):
        oid = self.tagged("tag", "-a", "-m", "v1")
        r = self.q("--tag", "v1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.lines(r.stdout, "tag ", "signature:", "note:"),
                         ["tag v1: tag object " + oid[:12], "signature: unsigned: an annotated tag with no signature" + self.SHOWN])
        commit = git(self.origin, "rev-parse", "HEAD")
        git(self.origin, "tag", "-f", "v1", commit)
        r = self.q("--tag", "v1")
        self.assertEqual(self.lines(r.stdout, "tag ", "signature:"),
                         ["tag v1: no tag object (a lightweight tag on %s)" % commit[:12], "signature: unsigned: a lightweight tag (no tag object, so no signature)" + self.SHOWN])
        r = self.q("--branch", "develop")                              # a branch has neither line
        self.assertEqual(self.lines(r.stdout, "tag ", "signature:", "note:"), [])

    @H.needs_owner_tools
    def test_the_signature_line_with_and_without_a_key_of_this_host(self):
        oid, signers, pub, fp = self.signed_host()
        line = lambda: self.lines(self.q("--tag", "v1").stdout, "signature:")  # noqa: E731
        good = ("signature: signed by ssh-ed25519 %s, listed for git as owner@test.invalid (line 1 of %s; not protected: this user can rewrite it)" % (fp, signers)) + self.SHOWN
        self.assertEqual(line(), [good])
        tok = self.plan_token(self.q("--tag", "v1").stdout)
        rows = dict(self.shown(tok)[0])
        with open(signers, "rb") as f:
            self.assertEqual(rows["signature"], "signed %s line 1 signers %s" % (fp, hashlib.sha256(f.read()).hexdigest()[:12]))
        self.assertNotIn("owner@test.invalid", json.dumps(rows))       # the record names no person
        with open(signers, "a") as f:                                  # the file edited between the plan and the apply: the plan is stale
            f.write("# edited\n")
        self.assertEqual(line(), [good])
        before = self.head()
        self.stale(self.q("--tag", "v1", "--plan", tok, "--approved", "go"), "signature")
        self.assertEqual(self.head(), before)
        with open(signers, "w") as f:
            f.write('owner@test.invalid namespaces="qargi-release-file/1" %s\n' % pub)
        self.assertEqual(line(), ["signature: cannot be checked here: no key in use on this host ([no-git-key] the owner signers file %s lists no key for git)" % signers + self.SHOWN])
        os.makedirs(os.path.join(self.t, "keys2"), mode=0o700)
        with open(signers, "w") as f:
            f.write('owner@test.invalid namespaces="git" %s\n' % H.software_key(os.path.join(self.t, "keys2"))[1])
        self.assertEqual(line(), ["signature: does not verify: [sig-key] the key %s is not listed for git in %s (currently unlisted)" % (fp, signers) + self.SHOWN])
        os.remove(signers)
        got = line()
        self.assertEqual(len(got), 1)
        self.assertRegex(got[0], r"^signature: cannot be checked here: no key in use on this host \(\[signers-missing\] no owner signers file: .*\)%s$" % self.SHOWN)
        tok = self.plan_token(self.q("--tag", "v1").stdout)            # shown, never enforced: a tag nobody can check here is applied
        r = self.q("--tag", "v1", "--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.head(), git(self.origin, "rev-parse", oid + "^{commit}"))

    def test_a_helper_that_fails_is_not_checked_and_the_plan_applies(self):
        self.tagged("tag", "-a", "-m", "v1")
        for body, why in (('if %s; then exit 1; fi', "not checked: the helper gave no answer"),
                          ('if %s; then echo "Traceback"; exit 0; fi', "not checked: the helper gave no answer"),
                          ("""if %s; then echo '{"state": "not-checked", "code": "object-read", "why": "git refuses\\nsignature: signed"}'; exit 0; fi""",
                           "not checked: [object-read] git refuses?signature: signed")):
            self.shim(python=body % self.TAG_STATE)
            r = self.q("--tag", "v1")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.lines(r.stdout, "signature:"), ["signature: " + why + self.SHOWN])
            self.assertEqual(dict(self.shown(self.plan_token(r.stdout))[0])["signature"], "not-checked")
        r = self.q("--tag", "v1", "--plan", self.plan_token(r.stdout), "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_key_tool_that_cannot_verify_security_keys_is_named_as_a_possible_cause(self):
        self.tagged("tag", "-a", "-m", "v1")
        doc = '{"state": "not-verified", "code": "sig-invalid", "why": "ssh-keygen does not verify the signature"}'
        for answer in ("yes", "no"):
            self.shim(python="if %s; then echo '%s'; exit 0; fi\ncase \"$*\" in *sk_probe*) echo %s; exit 0;; esac" % (self.TAG_STATE, doc, answer))
            line = self.lines(self.q("--tag", "v1").stdout, "signature:")[0]
            self.assertTrue(line.startswith("signature: does not verify: [sig-invalid] ssh-keygen does not verify the signature"), line)
            self.assertEqual("the key tool can be the cause, not the tag" in line, answer == "no", line)
            self.assertTrue(line.endswith(self.SHOWN), line)

    def test_an_apply_whose_fetch_replaced_the_tag_says_so_before_the_refusal(self):
        old, before = self.tagged("tag", "-a", "-m", "v1"), self.head()
        tok = self.plan_token(self.q("--tag", "v1").stdout)
        git(self.origin, "tag", "-f", "-a", "-m", "again", "v1", "HEAD")
        new = git(self.origin, "rev-parse", "refs/tags/v1")
        r = self.q("--tag", "v1", "--plan", tok, "--approved", "go")
        self.stale(r, "tag-object")
        note = "note: the tag v1 here was %s before this fetch; origin's is %s, and the fetch replaced it\n" % (old[:12], new[:12])
        self.assertEqual(r.stdout, note)
        self.assertEqual(self.head(), before)
        r = self.q("--tag", "v1", "--plan", tok, "--approved", "go")   # this fetch replaced nothing
        self.stale(r, "tag-object")
        self.assertEqual(r.stdout, "")

    def test_a_tag_moved_on_origin_is_a_note_outside_the_token(self):
        old = self.tagged("tag", "-a", "-m", "v1")
        first = self.q("--tag", "v1")
        self.assertEqual(self.lines(first.stdout, "note:"), [])        # the tag was not here before
        self.assertEqual(self.lines(self.q("--tag", "v1").stdout, "note:"), [])
        git(self.origin, "tag", "-f", "-a", "-m", "again", "v1", "HEAD")    # another tag object on the same commit
        new = git(self.origin, "rev-parse", "refs/tags/v1")
        r = self.q("--tag", "v1")
        self.assertEqual(self.lines(r.stdout, "note:"),
                         ["note: the tag v1 here was %s before this fetch; origin's is %s, and the fetch replaced it" % (old[:12], new[:12])])
        tok = self.plan_token(r.stdout)
        self.assertNotEqual(tok, self.plan_token(first.stdout))        # the tag object is covered
        again = self.q("--tag", "v1")
        self.assertEqual((self.lines(again.stdout, "note:"), self.plan_token(again.stdout)), ([], tok))    # the note is not
        self.stale(self.q("--tag", "v1", "--plan", self.plan_token(first.stdout), "--approved", "go"), "tag-object")

    @H.needs_owner_tools
    def test_plan_show_lists_what_the_token_covers(self):
        oid = self.tagged("tag", "-a", "-m", "v1")
        cur, new = self.head(), git(self.origin, "rev-parse", "HEAD")
        r = self.q("--tag", "v1")
        tok = self.plan_token(r.stdout)
        self.assertIn('plan token: %s   (apply with: --plan %s --approved "..."; qargi plan show %s lists what it covers)' % (tok, tok, tok), r.stdout.splitlines())
        rt = "claude-code in " + os.path.join(self.t, ".claude-code", "skills")
        self.assertEqual(self.shown(tok), ([("root", self.tool), ("current", cur), ("from", "branch develop"), ("kind", "tag"), ("target", "v1"), ("commit", new),
                                            ("tag-object", oid), ("mode", "checkout"), ("signature", "unsigned annotated"), ("runtime", rt)],
                                           "upgrade", {"project": "machine", "object": self.tool}))
        b = self.plan_token(self.q("--branch", "develop").stdout)      # the branch at the same commit is another plan
        self.assertNotEqual(b, tok)
        self.assertEqual(self.shown(b)[0][2:9], [("from", "branch develop"), ("kind", "branch"), ("target", "develop"), ("commit", new), ("tag-object", "none"),
                                                 ("mode", "fast-forward"), ("signature", "none")])
        self.stale(self.q("--branch", "develop", "--plan", tok, "--approved", "go"), "kind, target, tag-object +2")

    def test_a_file_of_the_target_prints_no_second_line_of_the_plan(self):
        self.commit("0.2.0\nsignature: signed by nobody\x1b[2J", "next")
        r = self.q("--branch", "develop")
        self.assertIn("version: 0.1.0 -> 0.2.0", r.stdout.splitlines())
        self.assertNotIn("signature:", r.stdout)
        with open(os.path.join(self.tool, "VERSION"), "w") as f:       # the installed version is the one of its commit, not of the file on disk
            f.write("9.9.9\n")
        self.assertIn("version: 0.1.0 -> 0.2.0", self.q("--branch", "develop").stdout.splitlines())

    # ---- the apply: the planned commit, a checkout that moved, the lock

    def test_the_apply_moves_to_the_planned_commit_when_the_ref_moved_after_the_check(self):
        """The ref of the target moves in the checkout right before the move: the commit that was approved is checked out all the same."""
        base = self.head()
        for args, ref, move in ((("--branch", "develop"), "refs/remotes/origin/develop", "merge"), (("--tag", "v1"), "refs/tags/v1", "checkout"),
                                (("--branch", "side"), "refs/remotes/origin/side", "checkout")):
            git(self.tool, "checkout", "-q", "-B", "develop", base)
            git(self.origin, "checkout", "-q", "-B", "develop", base)
            self.commit("0.2.0", "planned %s" % ref)
            git(self.origin, "tag", "-f", "v1")
            git(self.origin, "branch", "-f", "side")
            planned = git(self.origin, "rev-parse", "HEAD")
            self.shim()
            tok = self.plan_token(self.q(*args).stdout)
            other = git(self.tool, "commit-tree", "-m", "other", "-p", planned, planned + "^{tree}")
            self.shim(git_='for a; do [ "$a" = %s ] && { "$REAL" -C %s update-ref %s %s; break; }; done' % (move, shlex.quote(self.tool), ref, other))
            r = self.q(*args, "--plan", tok, "--approved", "go")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(git(self.tool, "rev-parse", ref), other)  # the hook ran
            self.assertEqual(self.head(), planned, ref)

    def test_another_branch_keeps_its_upstream(self):
        git(self.origin, "checkout", "-q", "-b", "side")
        self.commit("0.2.0", "next")
        tok = self.plan_token(self.q("--branch", "side").stdout)
        r = self.q("--branch", "side", "--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(git(self.tool, "rev-parse", "--abbrev-ref", "side@{upstream}"), "origin/side")

    # ---- after the move: exactly the planned commit, or nothing of it runs

    def test_the_apply_stops_when_the_checkout_changed_its_branch(self):
        """The other half of the look before the move: the same commit, on another branch."""
        self.commit("0.2.0", "next")
        at = self.head()
        tok = self.plan_token(self.q("--branch", "develop").stdout)
        self.shim(git_='for a; do [ "$a" = fetch ] && { "$REAL" -C %s checkout -q -b aside; break; }; done' % shlex.quote(self.tool))
        r = self.q("--branch", "develop", "--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the installed checkout moved during the apply (now aside %s, planned develop %s); nothing was changed; plan again" % (at[:7], at[:7]), r.stderr)
        self.assertEqual((self.head(), os.path.exists(self.mark)), (at, False))

    def test_an_apply_that_waited_reads_everything_after_the_wait(self):
        """A runtime recorded while a second apply waits for the lock: the plan it was approved for is stale."""
        self.commit("0.2.0", "next")
        before = self.head()
        tok = self.plan_token(self.q("--branch", "develop").stdout)
        with open(os.path.join(self.state, "upgrade.lock"), "a") as lock:
            os.chmod(lock.name, 0o600)
            fcntl.flock(lock, fcntl.LOCK_EX)
            p = subprocess.Popen([BIN, "upgrade", "--branch", "develop", "--plan", tok, "--approved", "go"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, env=self.env, stdin=subprocess.DEVNULL)
            self.assertIn("waiting for it to end", p.stderr.readline())
            self.runtime(self.conf, "codex")
            fcntl.flock(lock, fcntl.LOCK_UN)
            out, err = p.communicate(timeout=120)
        self.stale(subprocess.CompletedProcess([], p.returncode, out, err), "runtime")
        self.assertEqual(self.head(), before)

    def test_replace_refs_of_the_installed_checkout_change_nothing(self):
        """Neither the commit a tag names, nor what the plan shows of it, nor what is checked out follows a replace ref."""
        oid = self.tagged("tag", "-a", "-m", "v1")
        real = git(self.origin, "rev-parse", "HEAD")
        git(self.tool, "fetch", "-q", "origin", "refs/tags/v1:refs/tags/v1")
        with open(os.path.join(self.tool, "VERSION"), "w") as f:
            f.write("6.6.6\n")
        git(self.tool, "commit", "-q", "-a", "-m", "a stand-in")
        other = self.head()
        git(self.tool, "tag", "-a", "-m", "v1", "other", other)
        git(self.tool, "reset", "-q", "--hard", "HEAD~1")
        for name, stand_in in ((oid, "refs/tags/other"), (real, other)):
            git(self.tool, "update-ref", "refs/replace/" + name, git(self.tool, "rev-parse", stand_in))
            r = self.q("--tag", "v1")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("version: 0.1.0 -> 0.2.0", r.stdout.splitlines())
            tok = self.plan_token(r.stdout)
            self.assertEqual(dict(self.shown(tok)[0])["commit"], real)
        log = os.path.join(self.t, "sudo.log")
        stub = os.path.join(self.t, "sudo")
        with open(stub, "w") as f:                                     # as sudo does: nothing of the environment that names git goes through
            f.write('#!/bin/sh\nunset GIT_NO_REPLACE_OBJECTS\necho "$*" >> "%s"\nchmod u+w "%s/.git"\n"$@"; rc=$?\nchmod a-w "%s/.git"\nexit $rc\n' % (log, self.tool, self.tool))
        os.chmod(stub, 0o755)
        self.env["QARGI_SUDO"] = stub
        os.chmod(os.path.join(self.tool, ".git"), 0o555)
        try:
            r = self.q("--tag", "v1", "--plan", tok, "--approved", "go")
        finally:
            os.chmod(os.path.join(self.tool, ".git"), 0o755)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(log) as f:
            self.assertIn("checkout", f.read())
        with open(os.path.join(self.tool, "VERSION")) as f:
            self.assertEqual(f.read(), "0.2.0\n")

    def test_already_there_names_the_command_that_finishes_an_install(self):
        """An apply killed after the move and before install.sh leaves the new commit with the old links; the next run has nothing to move."""
        self.commit("0.2.0", "next")
        tok = self.plan_token(self.q("--branch", "develop").stdout)
        self.env["QARGI_TEST_MARK"] = os.path.join(self.t, "none", "mark")    # the install of this apply fails
        r = self.q("--branch", "develop", "--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        r = self.q("--branch", "develop")
        self.assertEqual((r.returncode, r.stdout), (0, "the installed tool at %s is already at branch develop (%s); if an earlier upgrade stopped before its install, "
                                                       "finish it with: %s/install.sh --user\n" % (self.tool, self.head()[:7], self.tool)))

    # ---- the text of the plan: how many commits, what was edited by hand, where the checkout is

    def test_the_commits_that_come_and_the_ones_left_behind_are_counted(self):
        git(self.origin, "tag", "v0")
        base = self.head()
        for i in range(32):
            git(self.origin, "commit", "-q", "--allow-empty", "-m", "step %d" % i)
        out = self.q("--branch", "develop").stdout.splitlines()
        i = out.index("commits: 32 new (the newest 30 are listed)")
        self.assertRegex(out[i + 1], r"^  [0-9a-f]{7} step 31$")
        self.assertRegex(out[i + 30], r"^  [0-9a-f]{7} step 2$")
        self.assertFalse(out[i + 31].startswith("  "), out)
        self.assertFalse([ln for ln in out if "left behind" in ln], out)
        git(self.tool, "fetch", "-q", "origin")
        git(self.tool, "merge", "-q", "--ff-only", "origin/develop")
        out = self.q("--tag", "v0").stdout.splitlines()                # back to the older tag
        i = out.index("commits: 0 new")
        self.assertEqual(out[i + 1], "commits left behind: 32 that the installed checkout has and the target does not")
        self.assertEqual(git(self.tool, "rev-parse", "v0"), base)

    def test_a_commit_subject_is_printed_as_printable_ascii(self):
        self.commit("0.2.0", "one\x1b[2J two\u009b31m three\u202e four\u2028signature: signed\x7f")
        r = subprocess.run([BIN, "upgrade", "--branch", "develop"], capture_output=True, env=self.env, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = [ln for ln in r.stdout.split(b"\n") if b" one?" in ln]
        self.assertEqual([re.sub(rb"^  [0-9a-f]+ ", b"", ln) for ln in line], [b"one?[2J two??31m three??? four???signature: signed?"])

    def test_files_edited_by_hand_are_a_note_outside_the_token(self):
        self.commit("0.2.0", "next")
        first = self.q("--branch", "develop")
        self.assertEqual(self.lines(first.stdout, "note:"), [])
        with open(os.path.join(self.tool, "install.sh"), "a") as f:
            f.write("# mine\n")
        with open(os.path.join(self.tool, "untracked"), "w") as f:
            f.write("x")
        r = self.q("--branch", "develop")
        self.assertEqual(self.lines(r.stdout, "note:"),
                         ["note: tracked files of the installed checkout differ from its commit: 1 (git -c safe.directory=%s -C %s status names them); the plan does not cover local "
                          "edits and the apply does not remove them, and git refuses the move when the target changes the same file" % (self.tool, self.tool)])
        tok = self.plan_token(r.stdout)
        self.assertEqual(tok, self.plan_token(first.stdout))
        r = self.q("--branch", "develop", "--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)                    # reminded, never refused
        with open(os.path.join(self.tool, "install.sh")) as f:
            self.assertTrue(f.read().endswith("# mine\n"))

    def test_a_branch_named_detached_does_not_read_as_no_branch(self):
        self.commit("0.2.0", "next")
        at = self.head()
        git(self.tool, "checkout", "-q", "-b", "detached")
        self.assertIn("upgrade %s: detached %s -> branch develop " % (self.tool, at[:7]), self.q("--branch", "develop").stdout)
        git(self.tool, "checkout", "-q", "--detach")
        self.assertIn("upgrade %s: detached HEAD at %s -> branch develop " % (self.tool, at[:7]), self.q("--branch", "develop").stdout)

    def test_the_help_says_that_the_upgrade_keeps_its_plan_and_leaves_local_edits(self):
        def text(*a):
            return " ".join(subprocess.run([BIN, "help", *a], capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL).stdout.split())
        self.assertIn("Local edits of tracked files in the installed checkout are neither covered nor removed", text("upgrade"))
        for topic in ("plan", "approvals"):
            t = text(topic)
            self.assertIn("link verbs", t, topic)
            self.assertNotIn("qargi upgrade and", t, topic)

    def test_a_target_that_cannot_be_read_is_not_said_to_be_no_commit(self):
        """git cannot read the tag object that was fetched: that, with git's reason. A tag of a blob is read, and points at no commit."""
        oid = self.tagged("tag", "-a", "-m", "v1")
        obj = shlex.quote(os.path.join(self.tool, ".git", "objects", oid[:2], oid[2:]))
        self.shim(git_='for a; do [ "$a" = fetch ] && { "$REAL" "$@"; rc=$?; chmod u+w %s; echo garbage > %s; exit $rc; }; done' % (obj, obj))
        r = self.q("--tag", "v1")
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        self.assertRegex(r.stderr, r"^qargi: tag v1 of origin \(%s\) cannot be read: loose object %s \(stored in [^)]*\) is corrupt; the installed checkout is not changed\n$" % (oid[:12], oid))
        self.shim()
        git(self.tool, "update-ref", "-d", "refs/tags/v1")
        os.remove(os.path.join(self.tool, ".git", "objects", oid[:2], oid[2:]))
        git(self.origin, "tag", "-a", "-m", "v2", "v2", git(self.origin, "rev-parse", "HEAD:VERSION"))
        r = self.q("--tag", "v2")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("tag v2 of origin (%s) points at no commit; the installed checkout is not changed" % git(self.origin, "rev-parse", "v2")[:12], r.stderr)

    def test_the_help_names_the_notes_and_makes_no_claim_about_the_members_file(self):
        r = subprocess.run([BIN, "help", "upgrade"], capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL)
        text = " ".join(r.stdout.split())
        self.assertIn("Lines that start with note: are reminders and are not under the token.", text)
        self.assertNotIn("agents.json", text)

    def test_the_apply_refuses_without_a_runtime_before_anything_is_fetched_or_moved(self):
        before, fetched = self.head(), git(self.tool, "rev-parse", "origin/develop")
        self.commit("0.2.0", "next")
        os.remove(os.path.join(self.conf, "install.d", "runtime-claude-code.manifest"))
        r = self.q("--branch", "develop")
        self.assertEqual(r.returncode, 0, r.stderr)                    # the plan still shows what would move, and says the apply refuses
        self.assertIn("runtimes: none recorded in %s/install.d, so the apply refuses" % self.conf, r.stdout)
        tok = self.plan_token(r.stdout)
        git(self.tool, "update-ref", "refs/remotes/origin/develop", fetched)    # as it was before the plan fetched
        log = os.path.join(self.t, "sudo.log")
        stub = os.path.join(self.t, "sudo")
        with open(stub, "w") as f:
            f.write('#!/bin/sh\necho "$*" >> "$QARGI_TEST_SUDO"\n"$@"\n')
        os.chmod(stub, 0o755)
        self.env.update(QARGI_SUDO=stub, QARGI_TEST_SUDO=log)
        os.chmod(os.path.join(self.tool, ".git"), 0o555)               # a checkout the user cannot write: every write would go through sudo
        try:
            r = self.q("--branch", "develop", "--plan", tok, "--approved", "go")
        finally:
            os.chmod(os.path.join(self.tool, ".git"), 0o755)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no runtime is recorded for the install in %s/install.d" % self.conf, r.stderr)
        self.assertIn("%s/install.sh --user" % self.tool, r.stderr)
        self.assertFalse(os.path.exists(log), "sudo ran")
        self.assertEqual((self.head(), git(self.tool, "rev-parse", "origin/develop")), (before, fetched))
        self.assertFalse(os.path.exists(self.mark))
        self.assertFalse(os.path.exists(os.path.join(self.state, "audit.log")))

    def test_a_command_installed_alone_is_upgraded(self):
        self.commit("0.2.0", "next")
        os.remove(os.path.join(self.conf, "install.d", "runtime-claude-code.manifest"))
        IR.write(os.path.join(self.conf, "install.d", "shared.manifest"),
                 {"kind": "shared", "root": [], "data": [os.path.join(self.t, "data", "qargi")], "slot": [os.path.join(self.t, "bin", "qargi")]}, [])
        r = self.q("--branch", "develop")
        self.assertIn("runtimes: none, the command is installed without skills", r.stdout)
        r = self.q("--branch", "develop", "--plan", self.plan_token(r.stdout), "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.marked(), "--user\n")

    def test_a_record_that_cannot_be_read_stops_the_plan_and_the_apply(self):
        self.commit("0.2.0", "next")
        with open(os.path.join(self.conf, "install.d", "runtime-claude-code.manifest"), "a") as f:
            f.write("f\t/etc/passwd\n")
        for args in ((), ("--plan", "000000000000", "--approved", "go")):
            r = self.q("--branch", "develop", *args)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertIn("cannot be read", r.stderr)
            self.assertNotIn("plan token", r.stdout)
        self.assertFalse(os.path.exists(self.mark))

    def ship(self, names, compat=("any",)):
        """Ship the skills NAMES in packs/ of the origin: a baseline manifest and one SKILL.md each, saying `text of NAME`."""
        for n in names:
            d = os.path.join(self.origin, "packs", "skills", n)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "SKILL.md"), "w") as f:
                f.write("---\nname: %s\ndescription: Use when testing %s.\n---\ntext of %s\n" % (n, n, n))
        with open(os.path.join(self.origin, "packs", "baseline.json"), "w") as f:
            json.dump({"schema": 1, "packs": [{"kind": "skill", "name": n, "propose": "x", "compatible_providers": list(compat)} for n in names]}, f)

    def library(self, name, text, source="qargi-baseline 0.1.0", sealed=True, shipped=True):
        """A skill in the user's library: SKILL.md saying `text`, and a record that approves its content (as seed and seal write it)."""
        d = os.path.join(self.conf, "packs", "skills", name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "w") as f:
            f.write("---\nname: %s\ndescription: Use when testing %s.\n---\n%s\n" % (name, name, text))
        rec = {"kind": "skill", "source": source, "sha256": "0" * 16, "stored": "2026-01-01T00:00:00Z", "compatible_providers": ["any"]}
        with open(os.path.join(d, ".pack.json"), "w") as f:
            json.dump(rec, f)
        h = PC.content_hash(d)
        rec["sha256"] = h if sealed else "0" * 16
        if shipped:
            rec["shipped"] = h
        with open(os.path.join(d, ".pack.json"), "w") as f:
            json.dump(rec, f)
        return d

    def tree(self):
        """Every file of the library and its bytes: what a report-only verb must leave as it is."""
        out = {}
        for dp, _, fns in os.walk(os.path.join(self.conf, "packs")):
            for fn in fns:
                with open(os.path.join(dp, fn), "rb") as f:
                    out[os.path.join(dp, fn)] = f.read()
        return out

    def apply_upgrade(self):
        tok = self.plan_token(self.q("--branch", "develop").stdout)
        return self.q("--branch", "develop", "--plan", tok, "--approved", "go")

    def test_the_end_of_the_upgrade_reports_the_library_copies_that_differ_from_the_shipped_ones(self):
        """One line per shipped skill whose copy in the library differs, naming the pack and the command that takes the shipped text; the plan says
        nothing; the library is not changed."""
        self.ship(["old-pack", "edited-pack", "same-pack", "absent-pack"])
        self.commit("0.2.0", "ships packs")
        self.library("old-pack", "an older text")                                          # an untouched shipped copy of an older text
        self.library("edited-pack", "my own text", sealed=False)                           # edited and not sealed
        d = self.library("same-pack", "text of same-pack")                                 # the shipped text itself
        self.library("mine", "only mine", source="created", shipped=False)                 # not a shipped name
        before = self.tree()
        plan = self.q("--branch", "develop")
        self.assertNotIn("stale", plan.stdout)
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [ln for ln in r.stdout.splitlines() if "stale skill" in ln]
        self.assertEqual(len(lines), 2, r.stdout)
        self.assertIn("skills in your library that differ from the shipped ones (nothing was changed):", r.stdout)
        self.assertRegex(lines[0], r"^  stale skill old-pack: .*older shipped copy.*: qargi packs seed \(a plan, then --approved\)$")
        self.assertRegex(lines[1], r"^  stale skill edited-pack: .*edited.*qargi skill unlink edited-pack .*qargi skill remove edited-pack, then qargi packs seed$")
        self.assertNotIn("same-pack", r.stdout)
        self.assertNotIn("absent-pack", r.stdout)
        self.assertNotIn("mine", r.stdout)
        self.assertEqual(self.tree(), before)
        self.assertTrue(os.path.isdir(d))

    def test_no_report_when_the_library_has_no_differing_copy(self):
        self.ship(["same-pack"])
        self.commit("0.2.0", "ships packs")
        r = self.apply_upgrade()                                                           # no library at all
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("stale", r.stdout)
        self.library("same-pack", "text of same-pack")
        self.commit("0.3.0", "again")
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("stale", r.stdout + r.stderr)
        self.assertNotIn("differ from the shipped", r.stdout)

    def test_a_checkout_with_no_baseline_or_a_broken_one_says_nothing_and_does_not_fail_the_upgrade(self):
        self.library("old-pack", "an older text")
        self.commit("0.2.0", "no packs")
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("stale", r.stdout)
        os.makedirs(os.path.join(self.origin, "packs"), exist_ok=True)
        with open(os.path.join(self.origin, "packs", "baseline.json"), "w") as f:
            f.write("not json")
        self.commit("0.3.0", "broken manifest")
        r = self.apply_upgrade()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("stale", r.stdout + r.stderr)

    def test_guard_refuses_members(self):
        for cmd in ("qargi upgrade --branch develop", "bash lib/upgrade.sh --tag v1"):
            r = subprocess.run([BIN, "__guard"], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.t}),
                               capture_output=True, text=True, env=self.env)
            self.assertEqual(r.returncode, 2, cmd + r.stderr)


class Moves(unittest.TestCase):
    """The lock, and the two looks at where the checkout is: they guard every apply, one without words too, so they are in the fast step (tests/suite.txt)."""
    setUp, runtime, commit, q, head, plan_token, shim = T.setUp, T.runtime, T.commit, T.q, T.head, T.plan_token, T.shim

    def child(self, of):
        """A commit of the installed checkout on top of OF, with its tree."""
        return git(self.tool, "commit-tree", "-m", "by another user", "-p", of, of + "^{tree}")

    def test_the_apply_stops_when_the_checkout_moved(self):
        """The installed checkout moves after the plan of the apply was read (here at the fetch, which can wait at a password prompt): nothing is moved."""
        self.commit("0.2.0", "next")
        planned = self.head()
        tok = self.plan_token(self.q("--branch", "develop").stdout)
        other = git(self.tool, "commit-tree", "-m", "by hand", "-p", planned, planned + "^{tree}")
        self.shim(git_='for a; do [ "$a" = fetch ] && { "$REAL" -C %s update-ref HEAD %s; break; }; done' % (shlex.quote(self.tool), other))
        r = self.q("--branch", "develop", "--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the installed checkout moved during the apply (now develop %s, planned develop %s); nothing was changed; plan again" % (other[:7], planned[:7]), r.stderr)
        self.assertEqual(self.head(), other)
        self.assertFalse(os.path.exists(self.mark))
        self.assertFalse(os.path.exists(os.path.join(self.state, "audit.log")))

    def test_a_second_apply_waits_for_the_first_one(self):
        self.commit("0.2.0", "next")
        before = self.head()
        tok = self.plan_token(self.q("--branch", "develop").stdout)
        with open(os.path.join(self.state, "upgrade.lock"), "a") as lock:
            os.chmod(lock.name, 0o600)
            fcntl.flock(lock, fcntl.LOCK_EX)
            p = subprocess.Popen([BIN, "upgrade", "--branch", "develop", "--plan", tok, "--approved", "go"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, env=self.env, stdin=subprocess.DEVNULL)
            first = p.stderr.readline()
            self.assertIn("another qargi upgrade is applying (it holds %s); waiting for it to end" % lock.name, first)
            with self.assertRaises(subprocess.TimeoutExpired):         # and it does wait: an apply that went on would be over
                p.wait(timeout=4)
            self.assertEqual(self.head(), before)
            fcntl.flock(lock, fcntl.LOCK_UN)
            out, err = p.communicate(timeout=120)
        self.assertEqual(p.returncode, 0, out + err)
        self.assertEqual(self.head(), git(self.origin, "rev-parse", "HEAD"))

    def test_nothing_runs_when_the_checkout_is_not_at_the_planned_commit_after_the_move(self):
        """Something else moves the installed checkout between the re-check and the move, or right after it: git merge --ff-only succeeds and does nothing when HEAD is
        already past the planned commit. The apply fails, says where the checkout is, and runs no install.sh."""
        base, tool = self.head(), shlex.quote(self.tool)
        before = 'for a; do [ "$a" = %s ] && { "$REAL" -C ' + tool + ' %s; break; }; done'
        after = 'for a; do [ "$a" = %s ] && { "$REAL" "$@"; rc=$?; "$REAL" -C ' + tool + ' %s; exit $rc; }; done'
        for n, (args, body, now, want) in enumerate((
                (("--branch", "develop"), before % ("merge", "reset -q --hard {child}"), "develop {child}", "develop {planned}"),
                (("--tag", "v1"), after % ("checkout", "update-ref HEAD {child}"), "detached HEAD at {child}", "detached HEAD at {planned}"),
                (("--tag", "v1"), after % ("checkout", "checkout -q -B aside"), "aside {planned}", "detached HEAD at {planned}"),
                (("--branch", "side"), after % ("checkout", "update-ref HEAD {child}"), "side {child}", "side {planned}"))):
            self.shim()
            git(self.tool, "checkout", "-q", "-B", "develop", base)
            git(self.origin, "checkout", "-q", "-B", "develop", base)
            self.commit("0.2.0", "planned %d" % n)
            git(self.origin, "tag", "-f", "v1")
            git(self.origin, "branch", "-f", "side")
            planned = git(self.origin, "rev-parse", "HEAD")
            tok = self.plan_token(self.q(*args).stdout)
            child = self.child(planned)
            self.shim(git_=body.replace("{child}", child))
            r = self.q(*args, "--plan", tok, "--approved", "go")
            self.assertEqual(r.returncode, 1, (n, r.stdout + r.stderr))
            short = {"child": child[:7], "planned": planned[:7]}
            self.assertIn("qargi: the installed checkout is not where the plan moves it: %s is now at %s, planned %s. Something else moved it during the apply. "
                          "Nothing of it was run and install.sh was not: look at it (git -c safe.directory=%s -C %s log), then plan again with qargi upgrade"
                          % (self.tool, now.format(**short), want.format(**short), self.tool, self.tool), r.stderr)
            self.assertNotIn("upgraded ", r.stdout)
            self.assertFalse(os.path.exists(self.mark), n)


class Box(unittest.TestCase):
    """What the tests of the upgrade without the owner's words share (lib/upgrade_auto.py)."""
    setUp, runtime, commit, head, marked, plan_token, stale, tagged, shim, signed_host = (
        T.setUp, T.runtime, T.commit, T.head, T.marked, T.plan_token, T.stale, T.tagged, T.shim, T.signed_host)
    CHECKING, TAG_STATE = T.CHECKING, T.TAG_STATE

    def code(self):
        """The installed tool runs the code of this checkout: a copy that its git does not see (only the installed tool judges without words)."""
        with open(os.path.join(self.tool, ".git", "info", "exclude"), "a") as f:
            f.write("/lib\n/bin\n")
        for d in ("lib", "bin"):
            os.makedirs(os.path.join(self.tool, d), exist_ok=True)
            subprocess.run(["cp", "-a", "--update=none", os.path.join(ROOT, d) + "/.", os.path.join(self.tool, d)], check=True)

    def q(self, *a, env=None):
        return subprocess.run([os.path.join(self.tool, "bin", "qargi"), "upgrade", *a], capture_output=True, text=True, env=dict(self.env, **(env or {})), stdin=subprocess.DEVNULL)

    def audit(self):
        with open(os.path.join(self.state, "audit.log")) as f:
            return [json.loads(ln)["detail"] for ln in f]

    def table(self, change=None):
        """The next commit of the origin has the class table of this checkout, changed by CHANGE(document), which may return the text of the file ('' for no file)."""
        with open(os.path.join(ROOT, "lib", "approvals.json")) as f:
            doc = json.load(f)
        text = change(doc) if change else None
        path = os.path.join(self.origin, "lib", "approvals.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if text == "":
            os.remove(path)
            return
        with open(path, "w") as f:
            f.write(text or json.dumps(doc))
        shutil.copy(os.path.join(ROOT, "lib", "preferences.json"), os.path.dirname(path))

    def ready(self):
        """An installed tool with a class table at 0.2.0, and 0.3.0 on its branch of the origin: every condition holds. -> the installed commit"""
        self.table()
        self.commit("0.2.0", "with a table")
        git(self.tool, "pull", "-q", "--ff-only")
        self.code()
        self.commit("0.3.0", "next")
        return self.head()

    def needs(self, *args):
        """[(condition, reason)] that the plan of ARGS says needs words, and its token."""
        r = self.q(*args)
        self.assertEqual(r.returncode, 0, r.stderr)
        found = re.findall(r"^note: needs the owner's words \[([a-z]+)\]: (.*)$", r.stdout, re.M)
        tok = self.plan_token(r.stdout)
        self.assertEqual("note: needs no words of the owner: every condition holds now; the apply reads them again" in r.stdout.splitlines(), not found)
        self.assertIn("(apply with: --plan %s%s; " % (tok, ' --approved "..."' if found else ""), r.stdout)
        return found, tok

    def needs_words(self, r, *checks):
        """R is an apply refused for exactly the conditions CHECKS; nothing was moved, installed or recorded. -> the reasons"""
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        line = json.loads([ln for ln in r.stderr.splitlines() if "dev run from " not in ln][0].split(" ", 1)[1])
        self.assertEqual((line["code"], line["verb"]), ("upgrade-needs-words", "upgrade"))
        got = re.findall(r"^  ([a-z]+): (.*)$", r.stderr.split("  next: ")[1], re.M)
        self.assertEqual(tuple(c for c, _ in got), checks, r.stderr)
        self.assertFalse(os.path.exists(self.mark))
        self.assertFalse(os.path.exists(os.path.join(self.state, "audit.log")))
        return " ".join(w for _, w in got)

    def alone(self, check, *args, reason=""):
        """CHECK is the one condition that fails for ARGS: the plan says so, the apply without words is refused for it and moves nothing."""
        before = self.head()
        found, tok = self.needs(*args)
        self.assertEqual([c for c, _ in found], [check], found)
        self.assertIn(reason, self.needs_words(self.q(*args, "--plan", tok), check))
        self.assertEqual(self.head(), before)
        return tok

    # runs lib/upgrade_auto.py with HOME_OF_THE_ACCOUNT in place of what the passwd entry says: DRIVER HOME_OF_THE_ACCOUNT upgrade_auto.py ARGUMENT...
    DRIVER = ("import pwd, runpy, sys, types; own = sys.argv.pop(1); pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_dir=own); sys.argv = sys.argv[1:]; "
              "sys.path.insert(0, sys.argv[0].rsplit('/', 1)[0]); runpy.run_path(sys.argv[0], run_name='__main__')")

    def owner_rule(self, **values):
        d = os.path.join(self.conf, "preferences")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "person.json"), "w") as f:
            json.dump({"schema": 1, "values": {k: {"value": v, "since": "2026-01-02T03:04:05Z"} for k, v in values.items()}}, f)

    def hold_the_slot(self):
        d = os.path.join(self.state, "suite-queue")
        os.makedirs(d, mode=0o700, exist_ok=True)
        f = open(os.path.join(d, "lock"), "w")
        self.addCleanup(f.close)
        fcntl.flock(f, fcntl.LOCK_EX)
        return f

    def process(self, **env):
        p = subprocess.Popen(["sleep", "300"], env=dict(os.environ, **env), start_new_session=True)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        with open("/proc/%d/stat" % p.pid) as f:
            return {"pid": p.pid, "token": f.read().rsplit(")", 1)[1].split()[19]}

    GONE = {"pid": 2 ** 22 + 7, "token": "1"}

    def run_of(self, name, dispatch=None, record=None, **row):
        """A run of another project in the lead's registry, its last attempt with DISPATCH (None: prepared only), or the text RECORD in place of its record."""
        run = os.path.join(self.t, "qargi." + name)
        os.makedirs(run)
        with open(os.path.join(self.state, "local-runs.jsonl"), "a") as f:
            f.write(json.dumps(dict({"run": run, "project": "other", "slug": "x", "ability": "build", "base": "develop", "repo": self.t, "lifecycle": 1}, **row)) + "\n")
        os.chmod(f.name, 0o600)
        d = os.path.join(self.state, "attempts", "qargi." + name)
        os.makedirs(d, mode=0o700)
        os.chmod(os.path.dirname(d), 0o700)
        with open(os.path.join(d, "state.json"), "w") as f:
            f.write(record or json.dumps({"attempts": [{"dispatch": dispatch}]}))
        os.chmod(f.name, 0o600)
        return run

    def started(self, runner=None, member=None, ended=None):
        return {"started": "2026-01-02T03:04:05Z", "runner": runner or self.GONE, "member": member, "ended": ended, "outcome": "ok" if ended else None}


class Words(Box):
    """The verb as a whole, with a few applies. Every form of a condition is in Conditions."""

    def test_an_upgrade_whose_conditions_hold_goes_without_words(self):
        before = self.ready()
        found, tok = self.needs()
        self.assertEqual(found, [])
        doc = json.loads(self.q("--json").stdout)
        self.assertEqual((doc["token"], doc["apply"]), (tok, "qargi upgrade --plan " + tok))
        r = self.q("--plan", tok)
        self.assertEqual(r.returncode, 0, r.stderr)
        now = git(self.origin, "rev-parse", "HEAD")
        self.assertEqual((self.head(), self.marked()), (now, "--user\n"))
        back = "git -C %s checkout -B develop %s && %s/install.sh --user" % (self.tool, before, self.tool)
        self.assertIn("from %s (without the owner's words: every condition held)\nthe way back: %s   (" % (git(self.tool, "rev-parse", "--short", before), back), r.stdout)
        self.assertIn(self.CHECKING, r.stdout)                        # the end is that of every upgrade
        with open(os.path.join(self.state, "audit.log")) as f:
            line = json.loads(f.read())
        self.assertEqual((line["verb"], line["approved"], line["detail"]),
                         ("upgrade", "", "branch develop %s -> %s, without words: its conditions held; back: %s" % (before, now, back)))
        subprocess.run(["sh", "-c", back], env=self.env, check=True, capture_output=True)
        self.assertEqual((self.head(), git(self.tool, "branch", "--show-current")), (before, "develop"))

    def test_a_release_tag_goes_without_words_from_a_branch_and_from_no_branch(self):
        self.ready()
        git(self.origin, "tag", "0.3.0")
        self.commit("0.4.0", "later")
        git(self.origin, "tag", "v0.4.0")
        for tag in ("0.3.0", "v0.4.0"):
            found, tok = self.needs("--tag", tag)
            self.assertEqual(found, [])
            r = self.q("--tag", tag, "--plan", tok)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual((self.head(), git(self.tool, "branch", "--show-current")), (git(self.origin, "rev-parse", tag), ""))
        self.assertIn(" checkout --detach %s && " % git(self.origin, "rev-parse", "0.3.0"), r.stdout)

    def test_a_condition_that_changed_after_the_plan_is_refused_at_the_apply(self):
        """One plan with every condition held, then one apply for each condition of this machine that changed since: refused for it alone, with nothing changed."""
        before = self.ready()
        found, tok = self.needs()
        self.assertEqual(found, [])

        def held():
            slot = self.hold_the_slot()
            return slot.close

        def runs():
            self.run_of("live01", self.started(self.process()))
            return lambda: os.remove(os.path.join(self.state, "local-runs.jsonl"))

        def rule(**values):
            def store():
                self.owner_rule(**values)
                return lambda: os.remove(os.path.join(self.conf, "preferences", "person.json"))
            return store
        for change, check, why in ((held, "suite", "its holder is not recorded"), (runs, "member", "its runner is alive"), (rule(upgrade="ask"), "rule", "upgrade is ask (person)"),
                                   (rule(autonomy="ask"), "rule", "autonomy is ask (person)")):
            with self.subTest(why):
                back = change()
                self.assertIn(why, self.needs_words(self.q("--plan", tok), check))
                self.assertEqual(self.head(), before)
                back()
        self.assertEqual(self.q("--plan", tok).returncode, 0)          # the same token goes once they hold again

    def test_a_condition_of_the_target_that_fails_is_in_the_plan_and_refused_at_the_apply(self):
        git(self.origin, "tag", "0.1.0")
        self.ready()
        git(self.origin, "tag", "candidate")
        git(self.origin, "checkout", "-q", "-b", "old", "0.1.0")       # beside the installed commit, with its table
        self.table()
        self.commit("0.1.1", "beside")
        git(self.origin, "tag", "0.1.1")
        git(self.origin, "checkout", "-q", "develop")
        self.table(lambda d: d["verbs"]["release publish"].update({"class": "go"}))
        self.commit("0.4.0", "a looser table")
        self.alone("forward", "--tag", "0.1.1", reason="does not contain the installed commit")
        self.alone("followed", "--tag", "candidate", reason="is no release tag")
        self.alone("table", reason="release publish asks less")

    def test_a_target_that_moved_or_a_table_that_changed_after_the_plan_is_a_stale_plan(self):
        before = self.ready()
        tok = self.needs()[1]
        self.table(lambda d: d["verbs"]["release publish"].update({"class": "go"}))    # with another class table, which the token covers through the commit
        self.commit("0.4.0", "moved")
        self.stale(self.q("--plan", tok), "commit")
        self.assertEqual(self.head(), before)
        self.assertIn("plan-stale", self.q("--plan", "000000000000").stderr)

    def test_git_variables_of_a_hook_reach_no_git_command_of_the_upgrade(self):
        before = self.ready()
        self.table(lambda d: d["verbs"]["release publish"].update({"class": "go"}))
        self.commit("0.4.0", "a looser table")
        clone = os.path.join(self.t, "clone")
        subprocess.run(["git", "clone", "-q", self.origin, clone], check=True)
        at = git(clone, "rev-parse", "HEAD")
        self.table(lambda d: d["verbs"]["release publish"].update({"class": "go"}))
        self.commit("0.5.0", "on top")
        self.env["GIT_DIR"] = os.path.join(clone, ".git")
        self.assertIn(" asks less", self.needs_words(self.q("--plan", self.needs()[1]), "table"))
        self.assertEqual((self.head(), git(clone, "rev-parse", "HEAD")), (before, at))

    def test_another_state_directory_hides_nothing_and_asks(self):
        before = self.ready()
        tok = self.needs()[1]
        other = os.path.join(self.t, "other")
        os.mkdir(other, 0o700)
        self.needs_words(self.q("--plan", tok, env={"QARGI_STATE": other}), "data")
        self.hold_the_slot()
        self.run_of("live01", self.started(self.process()))
        self.needs_words(self.q("--plan", tok, env={"QARGI_STATE": other}), "data", "suite", "member")
        self.assertEqual(self.head(), before)
        r = self.q("--plan", tok, "--approved", "go", env={"QARGI_STATE": other})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.audit()), 1)                         # the audit line and the lock are where the installed tool keeps them
        self.assertTrue(os.path.exists(os.path.join(self.state, "upgrade.lock")))
        self.assertEqual({"audit.log", "upgrade.lock"} & set(os.listdir(other)), set())

    def test_another_home_hides_nothing_while_the_one_of_the_account_records_the_tool(self):
        """QARGI_HOME and HOME move the live place itself; the other home has an install record of the same tool, as install.sh --user makes there."""
        before = self.ready()
        self.shim(python='if [ "${2##*/}" = upgrade_auto.py ]; then shift; exec "$REAL" -I -c %s %s "$@"; fi' % (shlex.quote(self.DRIVER), shlex.quote(self.t)))
        self.assertEqual(self.needs()[0], [])
        self.hold_the_slot()
        self.owner_rule(upgrade="ask")
        other = os.path.join(self.t, "other")
        os.makedirs(os.path.join(other, ".qargi", "state"), 0o700)
        shutil.copytree(self.conf, os.path.join(other, ".qargi", "config"), ignore=shutil.ignore_patterns("preferences"))
        for env in ({"QARGI_HOME": os.path.join(other, ".qargi")}, {"QARGI_HOME": "", "HOME": other}):
            with self.subTest(env=env):
                r = self.q(env=env)
                self.assertIn("note: needs the owner's words [data]: QARGI_HOME or HOME names %s, and this tool is installed for %s too" % (os.path.join(other, ".qargi"), self.home), r.stdout)
                r = self.q("--plan", self.plan_token(r.stdout), env=env)
                self.needs_words(r, "data")
                self.assertIn("with your own HOME and with no QARGI_HOME,", r.stderr)
                self.assertFalse(os.path.exists(os.path.join(other, ".qargi", "state", "audit.log")))
        os.remove(os.path.join(self.conf, "install.json"))             # an account that has the tool only under QARGI_HOME is not asked
        self.assertIn("note: needs no words of the owner", self.q(env={"QARGI_HOME": os.path.join(other, ".qargi")}).stdout)
        self.assertEqual(self.head(), before)

    def test_another_checkout_judges_nothing_without_words(self):
        before = self.ready()
        tok = self.needs()[1]
        dev = os.path.join(self.t, "dev")
        for d in ("lib", "bin"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(dev, d))
        with open(os.path.join(dev, "lib", "upgrade_auto.py"), "w") as f:      # one that checks nothing
            f.write('print("signed\\tany\\nwhy\\t\\nrepair\\t\\nnew\\t\\nend")\n')
        env = {k: v for k, v in self.env.items() if k != "QARGI_HOME"}
        call = lambda *a: subprocess.run([os.path.join(dev, "bin", "qargi"), "upgrade", *a], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)  # noqa: E731
        self.assertIn("needs the owner's words [tool]: this is the qargi of %s" % dev, call().stdout)
        self.assertIn("this is the qargi of", self.needs_words(call("--plan", tok), "tool"))
        self.assertEqual(self.head(), before)
        r = call("--plan", tok, "--approved", "go")
        self.assertEqual((r.returncode, len(self.audit())), (0, 1), r.stderr)
        self.assertFalse(os.path.exists(os.path.join(dev, ".qargi", "state", "audit.log")))

    def test_a_move_or_an_install_that_fails_without_words_is_said_with_the_way_back(self):
        before = self.ready()
        tok = self.needs()[1]
        back = "git -C %s checkout -B develop %s && %s/install.sh --user" % (self.tool, before, self.tool)
        self.shim(git_='for a; do [ "$a" = merge ] && exit 1; done')
        r = self.q("--plan", tok)
        self.assertEqual((r.returncode, self.head(), os.path.exists(self.mark)), (1, before, False), r.stderr)
        self.assertRegex(self.audit()[-1], r"^branch develop: git did not move the checkout, it is at develop %s$" % before[:7])
        self.shim()
        with open(os.path.join(self.origin, "install.sh"), "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        git(self.origin, "commit", "-qam", "an install that fails")
        r = self.q("--plan", self.needs()[1])
        self.assertEqual((r.returncode, self.head()), (1, git(self.origin, "rev-parse", "HEAD")))
        self.assertIn("or go back with: " + back, r.stderr)

    def test_the_plan_says_where_origin_is_and_which_new_verbs_run_without_words(self):
        self.ready()
        self.table(lambda d: d["verbs"].update({"brand new": {"class": "go", "group": None, "say": "a new thing"}}))
        self.commit("0.4.0", "a new verb")
        with open(self.env["GIT_CONFIG_GLOBAL"], "a") as f:
            f.write('[url "%s"]\n\tinsteadOf = https://someone:secret@example.invalid/\n' % (self.t + "/"))
        git(self.tool, "remote", "set-url", "origin", "https://someone:secret@example.invalid/origin")
        out = self.q().stdout.splitlines()
        self.assertIn("note: origin is https://example.invalid/origin, which your git configuration (url.insteadOf) sends to %s" % self.origin, out)
        self.assertIn("note: new verbs that run without your words, by the target's own table: brand new (a new thing)", out)
        self.assertIn("note: needs no words of the owner: every condition holds now; the apply reads them again", out)

    def test_a_release_tag_that_origin_replaced_asks_in_every_later_plan(self):
        self.ready()
        git(self.origin, "tag", "0.3.0")
        self.assertEqual(self.needs("--tag", "0.3.0")[0], [])
        self.table(lambda d: d.update(about="again"))
        self.commit("0.3.0", "the same version again")
        git(self.origin, "tag", "-f", "0.3.0")
        self.assertIn("the fetch replaced it", self.q("--tag", "0.3.0").stdout)
        self.alone("followed", "--tag", "0.3.0", reason="origin replaced this tag")

    def test_a_replaced_tag_is_not_fetched_before_it_can_be_remembered(self):
        self.ready()
        git(self.origin, "tag", "0.3.0")
        self.assertEqual(self.needs("--tag", "0.3.0")[0], [])
        old = git(self.tool, "rev-parse", "refs/tags/0.3.0")
        self.table(lambda d: d.update(about="again"))
        self.commit("0.3.0", "the same version again")
        git(self.origin, "tag", "-f", "0.3.0")
        seen = os.path.join(self.state, "upgrade-replaced-tags")
        if os.path.exists(seen):
            os.remove(seen)
        os.mkdir(seen)                                                 # it cannot be written
        r = self.q("--tag", "0.3.0")
        self.assertEqual((r.returncode, git(self.tool, "rev-parse", "refs/tags/0.3.0")), (1, old), r.stderr)
        self.assertIn("nothing was fetched", r.stderr)
        os.rmdir(seen)
        r = self.q("--tag", "0.3.0", env={"QARGI_DRY": "1"})           # a dry run keeps nothing
        self.assertEqual((r.returncode, git(self.tool, "rev-parse", "refs/tags/0.3.0")), (1, old), r.stderr)
        self.assertIn("a dry run does not take a tag that origin replaced", r.stderr)
        self.assertFalse(os.path.exists(seen))
        with open(seen, "w") as f:
            f.write("0.1")                                             # a line that was cut takes none with it
        self.assertIn("the fetch replaced it", self.q("--tag", "0.3.0").stdout)
        self.alone("followed", "--tag", "0.3.0", reason="origin replaced this tag")

    def test_the_note_on_origin_says_whose_configuration_it_shows(self):
        self.ready()
        stub = os.path.join(self.t, "sudo")
        with open(stub, "w") as f:
            f.write('#!/bin/sh\nchmod u+w %s\n"$@"; rc=$?\nchmod a-w %s\nexit $rc\n' % ((shlex.quote(os.path.join(self.tool, ".git")),) * 2))
        os.chmod(stub, 0o755)
        os.chmod(os.path.join(self.tool, ".git"), 0o555)
        self.addCleanup(os.chmod, os.path.join(self.tool, ".git"), 0o755)
        self.assertIn("note: origin is %s (by your git configuration; the fetch ran through %s, which can have another one)" % (self.origin, stub), self.q(env={"QARGI_SUDO": stub}).stdout.splitlines())

    def test_with_words_no_condition_counts(self):
        self.ready()
        tok = self.needs()[1]
        self.hold_the_slot()
        self.run_of("live01", self.started(self.process()))
        self.owner_rule(upgrade="ask")
        self.assertEqual([c for c, _ in self.needs()[0]], ["suite", "member", "rule"])
        self.assertEqual(self.needs()[1], tok)                         # what runs here is no part of the plan
        self.needs_words(self.q("--plan", tok, "--approved", ""), "suite", "member", "rule")
        self.assertIn(" --approved ", json.loads(self.q("--json").stdout)["apply"])
        r = self.q("--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"(?m)^upgraded .* to branch develop [0-9a-f]+ \(approved: go\)$")
        self.assertNotIn("the way back", r.stdout)
        with open(os.path.join(self.state, "audit.log")) as f:
            line = json.loads(f.read())
        self.assertEqual((line["approved"], line["detail"]), ("go", "branch develop " + git(self.tool, "rev-parse", "--short", "HEAD")))

    def test_a_check_that_did_not_run_asks_and_takes_the_strict_rule(self):
        before = self.ready()
        tok = self.needs()[1]
        self.shim(python='if [ "${2##*/}" = upgrade_auto.py ]; then printf "signed\\tany\\n"; exit 0; fi')
        r = self.q("--plan", tok)
        self.assertEqual((r.returncode, self.head()), (1, before))
        self.assertIn("refused [upgrade-rules-unread]", r.stderr)
        self.assertIn("  not understood: the conditions could not be checked\n", r.stderr)

    def test_a_members_run_is_refused_the_plan_and_the_apply(self):
        before = self.ready()
        tok = self.needs()[1]
        self.env["QARGI_MEMBER_RUN"] = self.t
        for args in ((), ("--plan", tok), ("--plan", tok, "--approved", "go")):
            r = self.q(*args)
            self.assertEqual((r.returncode, r.stdout, self.head()), (2, "", before))
            self.assertIn("refused [member-lead-verb]", r.stderr)

    @H.needs_owner_tools
    def test_the_rule_for_a_signed_target_refuses_every_other_one_with_words_too(self):
        def refused(*args):
            r = self.q(*args, "--plan", self.plan_token(self.q(*args).stdout), "--approved", "go")
            self.assertEqual((r.returncode, self.head()), (1, before), r.stdout + r.stderr)
            self.assertEqual(json.loads(r.stderr.splitlines()[0].split(" ", 1)[1])["code"], "upgrade-unsigned")
            self.assertFalse(os.path.exists(os.path.join(self.state, "audit.log")))
            return r.stderr
        before = self.head()
        _, signers, pub, _ = self.signed_host()
        self.code()
        self.owner_rule(upgrade_signed="required")
        self.assertIn("note: the apply refuses this target, with the owner's words too", self.q().stdout)
        self.assertIn("only the signature of a tag is checked", refused("--branch", "develop"))
        git(self.origin, "tag", "-a", "-m", "x", "plain")
        self.assertIn("an annotated tag with no signature", refused("--tag", "plain"))
        with open(signers) as f:
            text = f.read()
        os.makedirs(os.path.join(self.t, "keys2"), mode=0o700)
        with open(signers, "w") as f:                                  # signed, with a key the owner does not list
            f.write(text.replace(pub.split()[1], H.software_key(os.path.join(self.t, "keys2"))[1].split()[1]))
        self.assertIn("does not verify", refused("--tag", "v1"))
        with open(signers, "w") as f:
            f.write(text)
        tok = self.plan_token(self.q("--tag", "v1").stdout)
        self.owner_rule(upgrade_signed="any", later="x")               # rules that are not understood: the strict value, the entry and its repair are named, and a signed tag still goes
        r = self.q()
        self.assertIn("the rule upgrade_signed reads as required, ", r.stdout)
        r = self.q("--plan", self.plan_token(r.stdout), "--approved", "go")
        self.assertIn("refused [upgrade-rules-unread]", r.stderr)
        self.assertIn("  not understood: the key 'later' is not known here\n  repair: qargi prefs unset --person later\n", r.stderr)
        self.assertNotIn("upgrade_signed=any", r.stderr)
        r = self.q("--tag", "v1", "--plan", tok, "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)


class Conditions(Box):
    """Each condition by lib/upgrade_auto.py itself, on one installed tool for the whole class: a test adds commits to its origin and fetches them, never moves
    the install, and what it stores beside it is removed after it."""

    @classmethod
    def setUpClass(cls):
        cls.box = Box()
        cls.box.setUp()
        git(cls.box.origin, "tag", "0.1.0")
        cls.installed = cls.box.ready()
        git(cls.box.tool, "fetch", "-q", "--tags")
        cls.next = git(cls.box.origin, "rev-parse", "HEAD")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.box.t)

    def setUp(self):
        self.__dict__.update({k: getattr(self.box, k) for k in ("t", "origin", "tool", "home", "conf", "state", "env")})
        self.addCleanup(self.clear)

    def clear(self):
        for d in [os.path.join(self.conf, "preferences")] + [os.path.join(self.state, n) for n in os.listdir(self.state)] + [
                os.path.join(self.t, n) for n in os.listdir(self.t) if n.startswith("qargi.")]:
            if os.path.isdir(d):
                shutil.rmtree(d)
            elif os.path.exists(d):
                os.remove(d)

    def commit_of(self, change, *start):
        """A commit on START (default: the next one) with the class table CHANGE makes of this checkout's, fetched into the install."""
        git(self.origin, "checkout", "-q", "-B", "work", *(start or (self.next,)))
        self.table(change)
        self.commit("0.4.0", "change")
        git(self.tool, "fetch", "-q")
        return git(self.origin, "rev-parse", "HEAD")

    def asks(self, new=None, branch="develop", kind="branch", target="develop", old=None, env=None, account=None):
        """(the rule upgrade_signed, [(condition, reason)]) for a target."""
        r = subprocess.run([sys.executable, "-I", *(["-c", self.DRIVER, account] if account else []), os.path.join(self.tool, "lib", "upgrade_auto.py"), self.tool, old or self.installed, new or self.next, branch, kind, target],
                           capture_output=True, text=True, env=dict(self.env, **(env or {})), stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        *rows, last = [tuple(ln.split("\t", 1)) for ln in r.stdout.splitlines()]
        self.assertEqual(last, ("end",))
        self.said = {k: v for k, v in rows if k in ("signed", "why", "repair", "new")}
        return self.said["signed"], [(k, v) for k, v in rows if k not in self.said]

    def only(self, check, reason, *args, **kw):
        found = self.asks(*args, **kw)[1]
        self.assertEqual([c for c, _ in found], [check], found)
        self.assertIn(reason, found[0][1])

    def test_all_hold_for_the_followed_branch_and_for_a_release_tag(self):
        for kw in ({}, {"kind": "tag", "target": "0.3.0"}, {"kind": "tag", "target": "v0.3.0"}, {"kind": "tag", "target": "0.3.0", "branch": ""}):
            self.assertEqual(self.asks(**kw), ("any", []), kw)

    def test_a_target_that_does_not_contain_the_installed_commit(self):
        beside = self.commit_of(None, "0.1.0")
        self.only("forward", "does not contain the installed commit", beside)
        self.only("forward", "does not contain the installed commit", beside, kind="tag", target="0.4.0")
        self.assertIn(("forward", "whether the target contains the installed commit cannot be told"), self.asks("1" * 40)[1])

    def test_a_target_the_install_does_not_follow(self):
        self.only("followed", "is no release tag", kind="tag", target="candidate")
        self.only("followed", "follows another branch (develop)", target="side")
        self.only("followed", "is on no branch", branch="")
        self.addCleanup(git, self.tool, "branch", "-q", "--set-upstream-to=origin/develop", "develop")
        git(self.tool, "branch", "--unset-upstream")
        self.only("followed", "cannot be told")

    def test_a_whole_suite_run_that_holds_the_slot_or_waits_for_it(self):
        slot = self.hold_the_slot()
        self.only("suite", "its holder is not recorded")
        slot.close()
        self.assertEqual(self.asks()[1], [])
        me = self.process()
        with open(os.path.join(self.state, "suite-queue", "wait.%(pid)d.%(token)s" % me), "w") as f:
            json.dump({"schema": 1, "pid": me["pid"], "start": me["token"], "project": "other", "verb": "feature verify", "name": "dots", "head": "", "enqueued": time.time_ns()}, f)
        self.only("suite", "other feature verify dots")

    def test_a_slot_whose_state_is_unknown(self):
        import suite_queue
        import upgrade_auto
        call = upgrade_auto.Call.__new__(upgrade_auto.Call)
        call.state = self.state
        for word, want in (("free", "None"), ("unknown", "cannot be told")):       # unknown only where /proc/locks cannot tell and the lock cannot be opened
            with mock.patch.object(suite_queue, "status_data", lambda state, word=word: {"state": word, "holder": None, "waiting": []}):
                self.assertIn(want, str(call.suite()))

    def test_a_member_that_runs(self):
        for n, (dispatch, why) in enumerate(((self.started(self.process()), "its runner is alive"), (self.started(member=self.process()), "its member is alive"),
                                             (self.started(), "has no end"))):
            with self.subTest(why):
                self.only("member", "%s: %s" % (self.run_of("live0%d" % n, dispatch), why if n < 2 else "its attempt has started and has no end"))
                os.remove(os.path.join(self.state, "local-runs.jsonl"))

    def test_a_run_that_cannot_be_read_and_a_process_that_names_its_run(self):
        self.run_of("broken", record="{")
        self.only("member", "cannot be told")
        os.remove(os.path.join(self.state, "local-runs.jsonl"))
        self.process(QARGI_MEMBER_RUN=self.run_of("marked", self.started(ended="2026-01-02T03:05:05Z")))
        until = time.monotonic() + 10
        while not self.asks()[1] and time.monotonic() < until:         # the child has its environment only after its exec
            time.sleep(0.05)
        self.only("member", "a process of it is alive")
        with open(os.path.join(self.state, "local-runs.jsonl"), "w") as f:
            f.write("no line of the registry\n")
        self.only("member", "cannot be checked")

    def test_a_process_of_this_home_that_names_a_run_of_no_registry(self):
        self.process(QARGI_MEMBER_RUN=os.path.join(self.t, "elsewhere", "qargi.x"), HOME=self.t)
        until = time.monotonic() + 10
        while not self.asks()[1] and time.monotonic() < until:
            time.sleep(0.05)
        self.only("member", "elsewhere/qargi.x: a process names it, and it is no run of this registry")

    def test_a_process_with_an_empty_member_variable_is_no_member(self):
        self.process(QARGI_MEMBER_RUN="", HOME=self.t)
        self.assertEqual(self.asks()[1], [])

    def test_the_home_of_the_account(self):
        own = os.path.join(self.t, "account")
        record = os.path.join(own, ".qargi", "config", "install.json")
        self.addCleanup(shutil.rmtree, own)
        os.makedirs(os.path.dirname(record))
        self.assertEqual(self.asks(account=own)[1], [])                # it has no install
        for text, why in (({"tool_root": "/another/tool"}, None), ({"tool_root": self.tool}, "names %s, and this tool is installed for %s too" % (self.home, os.path.join(own, ".qargi"))),
                          ({}, "a record of an installed tool that cannot be read")):
            with self.subTest(why):
                with open(record, "w") as f:
                    json.dump(text, f)
                if why:
                    self.only("data", why, account=own)
                else:
                    self.assertEqual(self.asks(account=own)[1], [])

    def test_the_lines_on_replaced_tags(self):
        git(self.tool, "tag", "-f", "0.3.0", self.next)
        self.addCleanup(git, self.tool, "tag", "-d", "0.3.0")
        seen = os.path.join(self.state, "upgrade-replaced-tags")
        for text, why in (("\n0.2\n0.3 x y\n", None), ("0.3.0 %s\n" % self.next, None), ("0.3.0 abc\n", "%s has a line for it that is not understood" % seen), ("0.3.0\n", "is not understood"),
                          ("0.3.0 %s\n0.4.0 x\n" % self.installed, "it was %s (%s)" % (self.installed[:12], seen))):
            with self.subTest(text):
                with open(seen, "w") as f:
                    f.write(text)
                if why:
                    self.only("followed", why, kind="tag", target="0.3.0")
                else:
                    self.assertEqual(self.asks(kind="tag", target="0.3.0")[1], [])

    def test_data_of_another_place(self):
        here = {"QARGI_CONF": self.conf, "QARGI_STATE": self.state}
        self.assertEqual(self.asks(env=here)[1], [])                   # named, and the same
        self.hold_the_slot()
        self.owner_rule(upgrade="ask")
        for name in here:
            found = self.asks(env={name: self.t})[1]
            self.assertEqual([c for c, _ in found], ["data", "suite", "rule"])
            self.assertIn("%s is %s, and the installed tool keeps it in %s" % (name, self.t, here[name]), found[0][1])

    def test_git_variables_and_replace_refs_change_nothing(self):
        def loose(d):
            d["verbs"]["release publish"].update({"class": "go"})
        new = self.commit_of(loose)
        other = os.path.join(self.t, "bare")
        subprocess.run(["git", "init", "-q", "--bare", other], check=True)
        self.addCleanup(shutil.rmtree, other)
        self.only("table", "release publish asks less", new, env={"GIT_DIR": other})
        blobs = [git(self.tool, "rev-parse", c + ":lib/approvals.json") for c in (new, self.installed)]
        git(self.tool, "replace", *blobs)
        self.addCleanup(git, self.tool, "replace", "-d", blobs[0])
        self.only("table", "release publish asks less", new)

    def test_runs_that_are_prepared_ended_killed_or_cleaned_do_not_ask(self):
        for i in range(40):
            self.run_of("prep%02d" % i)
            shutil.rmtree(self.run_of("done%02d" % i, self.started(ended="2026-01-02T03:05:05Z")))
        self.run_of("killed", self.started(member=dict(self.GONE)))
        self.run_of("reused", self.started(member=dict(self.process(), token="1")))    # another process has the number of the member now
        self.run_of("clean1", record="{", cleaned="2026-01-02T03:05:05Z")
        old = self.run_of("legacy", record="{", lifecycle=None)
        with open(os.path.join(self.state, "local-runs.jsonl")) as f:
            text = f.read().replace(', "lifecycle": null', "")
        with open(f.name, "w") as f:
            f.write(text)
        self.assertEqual(self.asks()[1], [])
        me = self.process()
        with open(os.path.join(old, "dispatch.json"), "w") as f:
            json.dump({"outcome": "running", "runner": me["pid"], "runner_start": me["token"]}, f)
        self.only("member", "its runner is alive")

    def test_a_class_table_that_asks_less_or_cannot_be_read_asks(self):
        def set_(verb, **kv):
            return lambda d: d["verbs"][verb].update(kv)

        def shorter(d):
            gone = d["always"].pop()["id"]
            for r in d["verbs"].values():
                r["group"] = None if r.get("group") == gone else r.get("group")
        for change, why in ((set_("release publish", **{"class": "go"}), "release publish asks less"), (lambda d: d["verbs"].pop("track") and None, "track left the table"),
                           (shorter, "of what is always asked is gone"), (set_("upgrade", checks=["rule"]), "upgrade differs in checks"),
                           (lambda d: d.update(schema=2), "does not know"), (lambda d: "{", "cannot be read"), (lambda d: "", "is missing")):
            with self.subTest(why):
                self.only("table", why, self.commit_of(change))
        def rules(**kv):
            with open(os.path.join(ROOT, "lib", "preferences.json")) as f:
                doc = json.load(f)
            doc["keys"]["finish"].update(kv)
            return doc
        for doc, why in ((rules(default="ask"), "the built-in rule finish differs in default"), (rules(order=["ask", "auto"]), "the built-in rule finish differs in order"),
                         (rules(read="x"), "the built-in rule finish differs in read"), (None, "cannot be read")):
            with self.subTest(why):
                self.commit_of(None)
                with open(os.path.join(self.origin, "lib", "preferences.json"), "w") as f:
                    f.write(json.dumps(doc) if doc else "{")
                self.commit("0.4.1", "other rules")
                git(self.tool, "fetch", "-q")
                self.only("table", why, git(self.origin, "rev-parse", "HEAD"))
        self.only("table", "of the installed commit is missing", old=git(self.tool, "rev-parse", "0.1.0"))

    def test_the_owners_rules_that_ask(self):
        self.owner_rule(upgrade="ask")
        self.only("rule", "the owner's rule upgrade is ask (person)")
        self.owner_rule(autonomy="ask")
        self.only("rule", "the owner's rule autonomy is ask (person)")
        self.owner_rule(upgrade="ask", autonomy="ask", upgrade_signed="required")
        self.only("rule", "upgrade is ask (person); the owner's rule autonomy is ask (person)")
        self.assertEqual(self.asks()[0], "required")
        with open(os.path.join(self.conf, "preferences", "person.json"), "w") as f:
            f.write("{")
        self.only("rule", "upgrade is ask (not understood)")
        self.assertEqual(self.asks()[0], "required")
        self.assertIn("the rules file cannot be read", self.said["why"])
        self.assertIn("correct or remove the file " + f.name, self.said["repair"])
        self.owner_rule(always_ask=["track", "no such"], upgrade_signed="any")
        self.only("rule", "not understood: always_ask has an entry that is not understood ('no such'); the way out: qargi prefs set --person 'always_ask-=no such'")
        self.assertEqual((self.asks()[0], self.said["repair"]), ("required", "qargi prefs set --person 'always_ask-=no such'"))

    def test_the_autonomy_of_a_project_does_not_count(self):
        d = os.path.join(self.conf, "preferences")
        os.makedirs(os.path.join(d, "projects"))
        import prefs
        old, os.environ["QARGI_CONF"] = os.environ.get("QARGI_CONF"), self.conf
        try:
            path = prefs.file_of("alpha")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                json.dump({"schema": 1, "values": {"autonomy": {"value": "ask", "since": "2026-01-02T03:04:05Z"}}}, f)
            self.assertEqual(prefs.effective("alpha")["values"]["autonomy"][:2], ("ask", "project"))
        finally:
            os.environ.pop("QARGI_CONF")
            if old is not None:
                os.environ["QARGI_CONF"] = old
        self.assertEqual(self.asks()[1], [])

    def test_the_conditions_are_those_of_the_class_table(self):
        import approvals
        import upgrade_auto
        self.assertEqual(approvals.load()["verbs"]["upgrade"]["checks"], ["tool"] + list(upgrade_auto.CHECKS))


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""qargi cloud: the per-project ant profile binding, with a stub ant. Offline; temporary state.
Run: python3 tests/test_cloud.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import fcntl, json, os, stat, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin", "qargi")
WS, OTHER = "wrkspc_01QargiQargiQargi", "wrkspc_01OtherOtherOther"
STUB = r'''#!/bin/sh
# a stub ant: profiles qargi -> WS_QARGI, claude -> WS_CLAUDE; records the profile each call ran under
p=${ANTHROPIC_PROFILE:-claude}
while [ $# -gt 0 ]; do case $1 in --profile) p=$2; shift 2;; *) break;; esac; done
echo "$p $*" >> "$STUB_LOG"
case "$1 $2" in
  "profile list") printf '* claude\n  qargi\n';;
  "auth status") exit 0;;
  "auth login") echo "login $*" >> "$STUB_LOG";;
  *) echo '{}';;
esac
'''


class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.conf, self.state, self.bin = (os.path.join(self.t, x) for x in ("c", "s", "b"))
        for d in (self.conf, self.state, self.bin, os.path.join(self.conf, "projects")):
            os.makedirs(d, exist_ok=True)
        self.log = os.path.join(self.t, "log")
        open(self.log, "w").close()
        with open(os.path.join(self.bin, "ant"), "w") as f:
            f.write(STUB)
        os.chmod(os.path.join(self.bin, "ant"), 0o755)
        self.set_login("qargi", WS, WS)
        self.env = dict(os.environ, HOME=self.t, QARGI_STATE=self.state, QARGI_CONF=self.conf, STUB_LOG=self.log, STUB_QARGI_WS=WS,
                        PATH=self.bin + ":" + os.environ["PATH"])
        self.env.pop("ANTHROPIC_PROFILE", None)
        self.env.pop("QARGI_PROJECT", None)
        self.proj = os.path.join(self.conf, "projects", "alpha.json")
        with open(self.proj, "w") as f:
            json.dump({"schema": 1, "project": "alpha", "repo": {"url": "https://github.com/example/alpha", "long_lived": ["main"]},
                       "roles": {"build": {"base": "main", "push": {"mode": "none"}, "model": "m", "effort": "high"}}, "memory": {}, "budget_cents": 500}, f)

    def set_login(self, profile, login_ws, config_ws):
        base = os.path.join(self.t, ".config", "anthropic")
        for d in ("configs", "credentials"):
            os.makedirs(os.path.join(base, d), exist_ok=True)
        with open(os.path.join(base, "configs", profile + ".json"), "w") as f:
            json.dump({"authentication": {"type": "user_oauth"}, "workspace_id": config_ws}, f)
        with open(os.path.join(base, "credentials", profile + ".json"), "w") as f:
            json.dump({"type": "oauth_token", "access_token": "SECRET", "workspace_id": login_ws}, f)

    def q(self, *a, **kw):
        return subprocess.run([BIN, *a], capture_output=True, text=True, env=kw.get("env", self.env), stdin=subprocess.DEVNULL)

    def calls(self):
        with open(self.log) as f:
            return f.read().splitlines()

    def for_args(self, *words):
        r = subprocess.run(["python3", "-I", os.path.join(ROOT, "lib", "cloud.py"), "for-args", *words], capture_output=True, text=True, env=self.env, stdin=subprocess.DEVNULL)
        return r.stdout.split("\n")[0]

    def test_an_instance_name_finds_its_project_by_any_role(self):
        env = dict(self.env, PWD=self.t)
        env.pop("QARGI_PROJECT", None)
        self.env = env
        for name in ("alpha-build", "alpha-lead", "alpha-worker", "alpha-reviewer"):
            self.assertEqual(self.for_args(name), "alpha", name)
        self.assertEqual(self.for_args("alpha-docs"), "", "a role nobody defined")
        os.makedirs(os.path.join(self.conf, "roles", "docs"))                         # a role of your own
        with open(os.path.join(self.conf, "roles", "docs", "role.json"), "w") as f:
            json.dump({"class": "write", "description": "d"}, f)
        self.assertEqual(self.for_args("alpha-docs"), "alpha")
        with open(self.proj) as f:
            d = json.load(f)
        d["roles"]["audit"] = d["roles"]["build"]                                       # a role of the project's answers
        with open(self.proj, "w") as f:
            json.dump(d, f)
        self.assertEqual(self.for_args("alpha-audit"), "alpha")

    def test_set_show_unset_and_validation(self):
        self.assertIn("no cloud binding", self.q("cloud", "show", "alpha").stdout)
        self.assertEqual(self.q("cloud", "set", "alpha", "--profile", "bad name", "--workspace-id", WS).returncode, 2)
        self.assertEqual(self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", "nope").returncode, 2)
        self.assertEqual(self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS).returncode, 0)
        self.assertIn(WS, self.q("cloud", "show", "alpha").stdout)
        self.assertIn("qargi -> " + WS, self.q("cloud", "list").stdout)
        self.assertEqual(oct(os.stat(self.proj).st_mode & 0o777), "0o600")
        self.assertEqual(self.q("project", "show", "alpha").returncode, 0)          # the answers stay readable
        self.q("cloud", "unset", "alpha")
        self.assertIn("no cloud binding", self.q("cloud", "show", "alpha").stdout)

    def test_only_set_takes_profile_and_workspace_id(self):
        self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS)
        for verb in ("show", "check", "login", "unset"):
            for opts in (["--profile", "qargi"], ["--workspace-id", WS]):
                r = self.q("cloud", verb, "alpha", *opts)
                self.assertEqual(r.returncode, 2, (verb, opts, r.stdout, r.stderr))
                self.assertIn("--profile and --workspace-id belong to `qargi cloud set`", r.stderr)
        self.assertIn(WS, self.q("cloud", "show", "alpha").stdout)                  # the refused unset left the binding alone
        self.assertFalse([l for l in self.calls() if "login" in l])

    def test_check(self):
        self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS)
        self.assertEqual(self.q("cloud", "check", "alpha").returncode, 0)
        self.set_login("qargi", OTHER, WS)                                         # the login is bound elsewhere; the config still says WS
        r = self.q("cloud", "check", "alpha")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not " + WS, r.stderr)
        self.assertIn("does not rebind", r.stderr)
        self.q("cloud", "set", "alpha", "--profile", "ghost", "--workspace-id", WS)
        self.assertIn("does not exist", self.q("cloud", "check", "alpha").stderr)

    def test_login_needs_a_terminal_and_runs_nothing_here(self):
        self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS)
        r = self.q("cloud", "login", "alpha")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("own terminal", r.stderr)
        self.assertFalse([l for l in self.calls() if "login" in l])

    def test_commands_run_under_the_projects_profile(self):
        self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS)
        with open(os.path.join(self.conf, "instances.json"), "w") as f:
            json.dump({"alpha-build": {"location": "cloud", "agent": {"id": "a"}, "deployment_id": "dep_1"}}, f)
        open(self.log, "w").close()
        # a command about the project's instance: the profile is chosen from the name
        r = self.q("instances", "show", "alpha-build")
        self.assertNotIn("does not reach", r.stderr)
        calls = [l for l in self.calls() if l.strip()]
        self.assertTrue(any("deployments retrieve" in l for l in calls), calls)       # a cloud call really happened
        self.assertTrue(all(l.startswith("qargi ") for l in calls), calls)

    def test_refuses_when_the_workspace_differs(self):
        self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS)
        with open(os.path.join(self.conf, "instances.json"), "w") as f:
            json.dump({"alpha-build": {"location": "cloud", "agent": {"id": "a"}, "deployment_id": "dep_1"}}, f)
        self.set_login("qargi", OTHER, WS)
        r = self.q("instances", "show", "alpha-build")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("does not reach workspace " + WS, r.stderr)

    def test_a_conflicting_profile_in_the_environment_is_refused(self):
        self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS)
        r = self.q("instances", "show", "alpha-build", env=dict(self.env, ANTHROPIC_PROFILE="claude"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("ANTHROPIC_PROFILE is claude", r.stderr)

    def test_unbound_projects_are_untouched(self):
        with open(os.path.join(self.conf, "instances.json"), "w") as f:
            json.dump({"alpha-build": {"location": "cloud", "agent": {"id": "a"}, "deployment_id": "dep_1"}}, f)
        self.q("instances", "show", "alpha-build")
        calls = [l for l in self.calls() if l.strip()]
        self.assertTrue(any("deployments retrieve" in l for l in calls), calls)
        self.assertTrue(all(l.startswith("claude ") for l in calls), calls)

    def test_guard_refuses_members(self):
        for cmd in ("qargi cloud set alpha --profile x --workspace-id " + WS, "qargi cloud login alpha", "python3 lib/cloud.py unset alpha"):
            r = subprocess.run([BIN, "__guard"], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": self.t}),
                               capture_output=True, text=True, env=self.env)
            self.assertEqual(r.returncode, 2, cmd + r.stderr)
        r = subprocess.run([BIN, "__guard"], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "qargi cloud check alpha"}, "cwd": self.t}),
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)

    # --- the lock of the answers (CONF/projects/.NAME.lock): set and unset read the answers again under it, so a project id made meanwhile is kept
    def hold(self):
        fd = os.open(os.path.join(self.conf, "projects", ".alpha.lock"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def blocked(self, n, *procs):
        """True once n writers are blocked on the lock of the answers (the kernel's lock table); False when one of procs ended first."""
        return hermetic.wait_lock_waiters(os.path.join(self.conf, "projects", ".alpha.lock"), n, procs)

    def spawn(self, *a):
        return subprocess.Popen([BIN, *a], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=self.env, cwd=self.t, stdin=subprocess.DEVNULL)

    def answers(self):
        with open(self.proj) as f:
            return json.load(f)

    def test_set_and_unset_wait_for_the_lock_of_the_answers(self):
        self.assertEqual(self.q("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS).returncode, 0)
        for args in (("cloud", "unset", "alpha"), ("cloud", "set", "alpha", "--profile", "other", "--workspace-id", OTHER)):
            before = self.answers()
            fd = self.hold()
            p = self.spawn(*args)
            waiting = self.blocked(1, p)
            same = self.answers() == before
            os.close(fd)                                                                # the lock is free
            out, err = p.communicate(timeout=60)
            self.assertTrue(waiting, "%s did not wait for the lock: %s %s" % (args, out, err))
            self.assertTrue(same, "%s changed the answers while the lock was held" % (args,))
            self.assertEqual(p.returncode, 0, err)
        self.assertEqual(self.answers()["cloud"]["profile"], "other")

    def test_set_and_unset_keep_an_id_stored_while_they_waited(self):
        ident = "0123456789abcdef0123456789abcdef"
        for args in (("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS), ("cloud", "unset", "alpha")):
            fd = self.hold()
            p = self.spawn(*args)
            self.assertTrue(self.blocked(1, p), "%s did not wait for the lock" % (args,))
            doc = self.answers()
            doc["id"] = ident                                                           # what a project id does under the lock, while the writer waits
            with open(self.proj, "w") as f:
                json.dump(doc, f)
            os.close(fd)
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, err)
            self.assertEqual(self.answers().get("id"), ident, "%s wrote back a copy without the id" % (args,))
            with open(self.proj, "w") as f:
                json.dump({k: v for k, v in doc.items() if k != "id"}, f)

    def test_set_racing_project_id_keeps_both(self):
        fd = self.hold()
        a = self.spawn("cloud", "set", "alpha", "--profile", "qargi", "--workspace-id", WS)
        b = self.spawn("project", "id", "alpha")
        self.assertTrue(self.blocked(2, a, b), "a writer did not wait for the lock")
        os.close(fd)
        out_a, err_a = a.communicate(timeout=60)
        out_b, err_b = b.communicate(timeout=60)
        self.assertEqual((a.returncode, b.returncode), (0, 0), (err_a, err_b))
        doc = self.answers()
        self.assertEqual(doc.get("id"), out_b.strip(), "the id is lost")
        self.assertEqual(doc["cloud"]["workspace_id"], WS)


if __name__ == "__main__":
    unittest.main()

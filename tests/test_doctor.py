#!/usr/bin/env python3
"""qargi doctor, lib/doctor.py: the read-only check of the host. logind and loginctl are fakes (QARGI_BUSCTL, QARGI_LOGINCTL) that record what they
were asked; the run temporary parent is a directory of the test (QARGI_RUN_TMP), never the real one; the project is invented. Nothing waits for a
fixed time. Offline. Run: python3 tests/test_doctor.py"""
import hermetic  # (first: scrubs the caller's environment)
import copy, hashlib, json, os, re, shutil, stat, subprocess, sys, tempfile, threading, time, unittest
from concurrent import futures
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANAGED = os.path.join(hermetic.ROOT, "managed")   # where the copy of the tool that BIN runs looks for the administrator's settings; a test puts them there
TOOL = hermetic.copy_tool(os.path.join(hermetic.ROOT, "tool"))
hermetic.managed_settings_below(TOOL, MANAGED)
BIN = os.path.join(TOOL, "bin", "qargi")
sys.path.insert(0, os.path.join(ROOT, "lib"))
import doctor as D  # noqa: E402
import member_sandbox as MS  # noqa: E402
import owner_sig as OS  # noqa: E402
os.chdir(tempfile.gettempdir())   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse

BUSCTL = """#!/bin/sh
echo "busctl $*" >> "$FAKE_LOG"
case "$FAKE_IPC" in
  fail) echo "Failed to connect to bus: No such file or directory" >&2; exit 1;;
  garbage) echo "s hello";;
  *) echo "b $FAKE_IPC";;
esac
"""
LOGINCTL = """#!/bin/sh
echo "loginctl $*" >> "$FAKE_LOG"
case "$FAKE_LINGER" in
  fail) echo "Failed to get user: User ID 1 is not logged in or lingering" >&2; exit 1;;
  garbage) echo "Linger=perhaps";;
  *) echo "Linger=$FAKE_LINGER";;
esac
"""
GITLEAKS = '#!/bin/sh\necho "gitleaks version 8.30.1"\n'
WORKING_BWRAP = r"""#!/usr/bin/env python3
import os, sys
if sys.argv[1:] == ["--version"]:
    print("bubblewrap 0.9.0")
elif "--overlay" in sys.argv:
    # The overlay probe expects its new file in the upper directory only.
    upper = sys.argv[sys.argv.index("--overlay") + 1]
    with open(os.path.join(upper, "new"), "w") as f:
        f.write("new\n")
else:
    # Member leak checks also consume a JSON list of leaked ids on stdout.
    import json
    with os.fdopen(int(sys.argv[-1])) as source:
        command = json.load(source).get("argv") or []
    if command[1:4] == ["-I", "-S", "-c"]:
        print("[]")
    # The namespace probe passes the helper's report and spec descriptors last.
    os.write(int(sys.argv[-2]), b'{"phase":"contained"}\n{"phase":"done","exit":0,"left":false}\n')
"""
SYSTEMD_RUN = """#!/bin/sh
echo "systemd-run $*" >> "$FAKE_LOG"
echo "systemd $FAKE_SYSTEMD ($FAKE_SYSTEMD.4-1)"
echo "+PAM +AUDIT"
"""
# A user namespace can make root's key tool look unsafe. Only OwnerSk needs the
# host's verdict. The key tool ignores PATH, so give the doctor an empty list
# of candidates at its Python entry point, leaving other commands alone.
NO_KEYGEN = """#!/bin/sh
if [ "$2" = "$DOCTOR_ENTRY" ]; then
    shift
    exec "$TEST_PYTHON" -B -I -c '
import functools, os, runpy, sys
sys.argv.pop(0)
sys.path.insert(0, os.path.dirname(sys.argv[0]))
import owner_sig
owner_sig.system_keygen = functools.partial(owner_sig.system_keygen, candidates=())
runpy.run_path(sys.argv[0], run_name="__main__")' "$@"
fi
exec "$TEST_PYTHON" -B "$@"
"""
ALLOW_ALL_GUARD = "#!/bin/sh\ncat >/dev/null\nexit 0\n"
ROW = "app  worker  build,write  m/high  /x/worker.md (STALE, DRIFT: qargi agent refresh worker --project app)\napp  reviewer  review  m/high  /x/reviewer.md\n"
VERB_STUB = r"""#!/bin/sh
echo "$*" >> "$VERB_LOG"
echo "$DA_NOSETUP" >> "$VERB_LOG.setup"
case "$1 $2" in
  "agent list") cat "$VERB_OUT/agent"; exit "$(cat "$VERB_OUT/agent.rc" 2>/dev/null || echo 0)";;
  "instances list") cat "$VERB_OUT/instances";;
  "project validate") f=$VERB_OUT/validate.$(basename "$3" .json); [ -f "$f" ] || { echo ok; exit 0; }; cat "$f"; exit "$(cat "$f.rc" 2>/dev/null || echo 1)";;
esac
"""


def script(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)
    return path


def tree(path):
    """Everything below path with its type and modification time, to see that nothing changed."""
    out = {}
    for d, ds, fs in os.walk(path):
        for n in ds + fs:
            p = os.path.join(d, n)
            out[p] = (os.path.islink(p), os.lstat(p).st_mtime_ns)
    return out


def snapshot(*paths):
    """Everything below each path (and the path itself, or its absence) with type, mode, size and modification time: what must be the same after a read."""
    out = {}
    for top in paths:
        if not os.path.lexists(top):
            out[top] = None
            continue
        for d, ds, fs in os.walk(top):
            for n in [""] + ds + fs:
                p = os.path.join(d, n) if n else d
                st = os.lstat(p)
                out[p] = (stat.S_IFMT(st.st_mode), stat.S_IMODE(st.st_mode), st.st_size, st.st_mtime_ns)
    return out


class Base(unittest.TestCase):
    default_gitleaks = True
    real_owner_probe = False

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="doctor.")
        self.fakes = os.path.join(self.t, "fakes")
        self.shm = os.path.join(self.t, "shm")
        self.sd = os.path.join(self.t, "sd")
        for d in (self.fakes, self.shm, self.sd, os.environ["QARGI_CONF"] + "/projects"):
            os.makedirs(d, exist_ok=True)
        self.log = os.path.join(self.t, "calls.log")
        open(self.log, "w").close()
        script(os.path.join(self.fakes, "busctl"), BUSCTL)
        script(os.path.join(self.fakes, "loginctl"), LOGINCTL)
        bwrap = script(os.path.join(self.fakes, "bwrap"), WORKING_BWRAP)
        script(os.path.join(self.sd, "systemd-run"), SYSTEMD_RUN)
        if self.default_gitleaks:
            # The restricted PATHs below omit tools installed in /usr/local/bin.
            script(os.path.join(self.fakes, "gitleaks"), GITLEAKS)
        os.symlink(BIN, os.path.join(self.fakes, "qargi"))                    # the guard a member calls from PATH is this tool's
        self.env = dict(os.environ, PATH=os.pathsep.join((self.fakes, self.sd, os.environ["PATH"])), FAKE_LOG=self.log, FAKE_IPC="false", FAKE_LINGER="no",
                        QARGI_BWRAP=bwrap, FAKE_SYSTEMD="255",
                        QARGI_BUSCTL=os.path.join(self.fakes, "busctl"), QARGI_LOGINCTL=os.path.join(self.fakes, "loginctl"),
                        QARGI_RUN_TMP=self.shm, QARGI_DOCTOR_MIN_FREE="0")
        if OS.KEYGEN_REFUSAL and not self.real_owner_probe:
            script(os.path.join(self.fakes, "python3"), NO_KEYGEN)
            self.env.update(TEST_PYTHON=sys.executable, DOCTOR_ENTRY=os.path.join(TOOL, "lib", "doctor.py"))

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)
        p = os.path.join(os.environ["QARGI_CONF"], "projects", "app.json")
        if os.path.exists(p):
            os.remove(p)

    def farm(self, leave_out):
        """A PATH of links to every program of the usual bin directories except those named, so the doctor can run without them."""
        leave_out = leave_out | {"codex"}  # these paths omit the hermetic client stubs
        d = os.path.join(self.t, "farm-" + "-".join(sorted(leave_out)))
        os.makedirs(d, exist_ok=True)
        for bindir in ("/usr/bin", "/bin"):
            if os.path.isdir(bindir):
                for n in os.listdir(bindir):
                    if n not in leave_out and not os.path.lexists(os.path.join(d, n)):
                        os.symlink(os.path.join(bindir, n), os.path.join(d, n))
        return d

    def doctor(self, *args, **env):
        e = dict(self.env, **env)
        r = subprocess.run([BIN, "doctor", *args], capture_output=True, text=True, env=e, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr

    def lines(self, out):
        """{check name: (status, whole text of the check with its fix lines)}"""
        found, cur = {}, None
        for line in out.splitlines():
            if line.startswith("    "):
                found[cur] = (found[cur][0], found[cur][1] + "\n" + line)
                continue
            status, rest = line.split("  ", 1)
            cur = rest.split(":", 1)[0]
            found[cur] = (status, line)
        return found

    def project(self, **answers):
        """Store the answers of app. What a test does not name is valid, so that the answers row warns only where a test means it to (--strict)."""
        a = {"schema": 1, "project": "app", "repo": {"url": "https://example.net/acme/app", "path": "", "long_lived": ["main"]}, "models": {"provider": {"local": "claude-code"}},
             "roles": {"build": {}}, "memory": {}, "budget_cents": 500}
        a.update(answers)
        a["roles"] = {r: dict({"base": "main", "effort": "high", "push": {"mode": "none"}}, **v) for r, v in a["roles"].items()}
        with open(os.path.join(os.environ["QARGI_CONF"], "projects", "app.json"), "w") as f:
            json.dump(a, f)

    def orphan(self, name, days_old, link=False):
        p = os.path.join(self.shm, "qargi-run." + name)
        if link:
            os.symlink(self.t, p)
            return p
        os.makedirs(p)
        with open(os.path.join(p, "f"), "w") as f:
            f.write("x")
        subprocess.run(["touch", "-d", "%d days ago" % days_old, os.path.join(p, "f"), p], check=True)
        return p


class RemoveIpc(Base):
    def test_the_matrix(self):
        for ipc, linger, status in (("false", "no", "ok"), ("true", "yes", "ok"), ("true", "no", "warn")):
            rc, out, _ = self.doctor(FAKE_IPC=ipc, FAKE_LINGER=linger)
            self.assertEqual(rc, 0, out)
            self.assertEqual(self.lines(out)["remove-ipc"][0], status, "%s %s: %s" % (ipc, linger, out))

    def test_a_warning_prints_the_fix_and_runs_nothing(self):
        rc, out, _ = self.doctor(FAKE_IPC="true", FAKE_LINGER="no")
        text = self.lines(out)["remove-ipc"][1]
        for want in ("/etc/systemd/logind.conf.d/remove-ipc.conf", "[Login]", "RemoveIPC=no", "sudo systemctl reload systemd-logind", "loginctl enable-linger"):
            self.assertIn(want, text)
        with open(self.log) as f:
            calls = f.read().splitlines()
        user = D.user_name()
        self.assertEqual(calls, ["busctl get-property org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager RemoveIPC",
                                 "loginctl show-user %s -p Linger" % user])

    def test_loginctl_is_asked_only_when_remove_ipc_is_on(self):
        self.doctor(FAKE_IPC="false")
        with open(self.log) as f:
            self.assertEqual(len(f.read().splitlines()), 1)

    def test_what_cannot_be_read_is_unknown_never_a_warning(self):
        cases = [dict(FAKE_IPC="fail"), dict(FAKE_IPC="garbage"), dict(FAKE_IPC="true", FAKE_LINGER="fail"), dict(FAKE_IPC="true", FAKE_LINGER="garbage"),
                 dict(QARGI_BUSCTL=os.path.join(self.t, "no-such-busctl")), dict(FAKE_IPC="true", QARGI_LOGINCTL=os.path.join(self.t, "no-such-loginctl"))]
        for env in cases:
            rc, out, _ = self.doctor("--strict", **env)
            self.assertEqual(self.lines(out)["remove-ipc"][0], "unknown", "%s: %s" % (env, out))
            self.assertEqual(rc, 0, "%s: an unknown check does not make --strict fail: %s" % (env, out))


class Guard(Base):
    def test_the_guard_of_this_checkout_answers(self):
        rc, out, _ = self.doctor()
        self.assertEqual(self.lines(out)["guard"][0], "ok", out)
        self.assertIn("refuses git push", out)

    def test_qargi_missing_from_path_warns_with_the_fix(self):
        with mock.patch.object(D.shutil, "which", return_value=None):
            c = D.check_guard()
        self.assertEqual(c["status"], "warn")
        self.assertIn("not on PATH", c["detail"])
        self.assertTrue(c["fix"])

    def test_a_hook_that_allows_everything_warns(self):
        d = os.path.join(self.t, "lax")
        os.makedirs(d)
        script(os.path.join(d, "qargi"), ALLOW_ALL_GUARD)
        with mock.patch.dict(os.environ, {"PATH": d}):
            c = D.check_guard()
        self.assertEqual(c["status"], "warn", c)
        self.assertIn("git push: exit status 0, wanted 2", c["detail"])

    def test_the_guard_row_says_nothing_of_the_members(self):
        self.project()
        rc, out, _ = self.doctor("app")
        self.assertEqual(self.lines(out)["guard"], ("ok", "ok  guard: %s __guard allows a harmless call and refuses git push" % os.path.join(self.fakes, "qargi")), out)


class Stored(Base):
    """The rows answers, members and instances, and --stored. The first tests put a stub in the place of the qargi that the rows call (D.HERE), which writes down each
    call; the others run the real command over a configuration of their own, with a client of the cloud on PATH that must never be called."""

    def setUp(self):
        super().setUp()
        self.conf, self.state = os.path.join(self.t, "c"), os.path.join(self.t, "s")
        os.makedirs(os.path.join(self.conf, "projects"))
        os.makedirs(self.state)
        os.chmod(self.conf, 0o700)
        os.chmod(self.state, 0o700)
        self.ant = os.path.join(self.t, "ant.log")
        script(os.path.join(self.fakes, "ant"), '#!/bin/sh\necho "$*" >> "%s"\necho "{}"\n' % self.ant)
        self.env.update(QARGI_CONF=self.conf, QARGI_STATE=self.state)
        self.out = os.path.join(self.t, "verbs")
        os.makedirs(self.out)
        self.vlog = os.path.join(self.t, "verb.log")

    def put(self, path, body):
        with open(path, "w") as f:
            f.write(body if isinstance(body, str) else json.dumps(body))
        return path

    def store(self, name, **answers):
        a = {"schema": 1, "project": name, "repo": {"url": "https://example.net/acme/" + name, "path": "", "long_lived": ["main"]},
             "roles": {"build": {"effort": "high", "base": "main", "push": {"mode": "none"}}}, "models": {"provider": {"local": "claude-code", "cloud": "claude-platform"}}, "memory": {}, "budget_cents": 500}
        a.update(answers)
        self.put(os.path.join(self.conf, "projects", name + ".json"), a)

    def cloud(self, **prompts):
        """A registry with one cloud instance for each keyword (beta_build is beta-build) and the prompt hash given (None: none recorded)."""
        self.put(os.path.join(self.conf, "instances.json"),
                 {n.replace("_", "-"): dict({"location": "cloud", "environment_id": "env_1", "agent": {"id": "agent_1", "version_pinned": 1, "model": "m", "effort": "high"}},
                                            **({"prompt": {"sha": sha, "skill": sha}} if sha else {})) for n, sha in prompts.items()})

    def stubbed(self, agent="", instances="", validate=None):
        """What D's rows see while the qargi they call is the stub."""
        os.makedirs(os.path.join(self.t, "tool", "bin"), exist_ok=True)
        script(os.path.join(self.t, "tool", "bin", "qargi"), VERB_STUB)
        self.put(os.path.join(self.out, "agent"), agent)
        self.put(os.path.join(self.out, "instances"), instances)
        for n, text in (validate or {}).items():
            self.put(os.path.join(self.out, "validate." + n), text)
        env = mock.patch.dict(os.environ, dict(self.env, VERB_LOG=self.vlog, VERB_OUT=self.out))
        here = mock.patch.object(D, "HERE", os.path.join(self.t, "tool", "lib"))
        for m in (env, here):
            m.start()
            self.addCleanup(m.stop)

    def calls(self):
        if not os.path.exists(self.vlog):
            return []
        with open(self.vlog) as f:
            return f.read().splitlines()

    def row(self, c):
        return D.render([c]).splitlines()

    def members(self, **projects):
        """A members file with the names given for each project."""
        self.put(os.path.join(self.conf, "agents.json"), {"schema": 2, "projects": {p: {n: {"roles": ["build"], "file": "/x"} for n in ns} for p, ns in projects.items()}})

    def test_members_that_are_stale_or_edited_warn_and_name_the_fix(self):
        self.members(app=["worker", "reviewer"])
        self.stubbed(agent=ROW)
        self.assertEqual(self.row(D.check_members("app")), ["warn  members: app: worker STALE+DRIFT", "    fix: qargi agent refresh worker --project app"])
        self.assertEqual(self.calls(), ["agent list --project app"])
        self.assertEqual(self.row(D.check_members("no")), ["ok  members: no: no member"])

    def test_members_that_are_current_and_a_list_that_fails(self):
        self.members(app=["worker", "scribe"], other=["worker"])
        self.stubbed(agent="app  worker  build  m/high  /x/w.md\napp  scribe  write  m/high  /x/s.md\nother  worker  build  m/high  /x/w.md (MISSING: qargi agent refresh worker --project other)\n")
        self.assertEqual(self.row(D.check_members("app")), ["ok  members: app: 2 current"])
        self.put(os.path.join(self.out, "agent"), "no members in project no yet: qargi agent add NAME\n")
        self.assertEqual(self.row(D.check_members("no")), ["ok  members: no: no member"])
        self.put(os.path.join(self.out, "agent.rc"), "2")
        self.assertEqual(self.row(D.check_members("app")), ["unknown  members: app: not checked, qargi agent list could not read the members (exit 2)"])

    def test_members_are_ok_only_when_the_list_accounts_for_each_recorded_one(self):
        self.members(app=["worker", "scribe"])
        unread = "unknown  members: app: not checked, qargi agent list could not read the members (%s)"
        self.stubbed(agent="")
        self.assertEqual(self.row(D.check_members("app")), [unread % "its output is empty"])
        self.put(os.path.join(self.out, "agent"), "something else\n")
        self.assertEqual(self.row(D.check_members("app")), [unread % "its output is not a list"])
        line = "app  %s  build  m/high  /x/w.md\n"
        blind = "not checked (qargi agent list does not give it one line)"
        for text, want in (("no members in project app yet: qargi agent add NAME\n", "worker %s, scribe %s" % (blind, blind)), (line % "worker", "scribe " + blind),
                           (line % "worker" + line % "scribe" * 2, "scribe " + blind),
                           (line % "worker" + line % "scribe" + line % "ghost", "ghost not checked (listed, but not recorded in agents.json)")):
            self.put(os.path.join(self.out, "agent"), text)
            self.assertEqual(self.row(D.check_members("app")), ["unknown  members: app: " + want])

    def test_a_name_that_is_not_valid_reaches_no_command(self):
        bad = ["x;touch${IFS}PWN;", "a b", "--help", "x" * 41]
        self.members(app=bad)
        self.cloud(**{"app_build": "0" * 16, "app-b c": "0" * 16, "app-;id": "0" * 16})
        self.stubbed(agent="".join("app  %s  build  m/high  /x (STALE: qargi agent refresh %s --project app)\n" % (n, n) for n in bad),
                     instances="".join("%s  cloud  agent v1 m/high  env env_1  prompt STALE\n" % n for n in ("app-build", "app-b c", "app-;id")) + "-- active sessions --\n")
        self.assertEqual(self.row(D.check_members("app")), ["unknown  members: app: " + ", ".join("'%s' not checked (not a valid name)" % n for n in bad)])
        self.assertEqual(self.row(D.check_instances("app")),
                         ["warn  instances: app: app-build prompt STALE, 'app-;id' not checked (not a valid name), 'app-b c' not checked (not a valid name)",
                          '    fix: qargi instances refresh-prompt app-build --asked "..." (plan, then --plan TOKEN --approved "...")'])
        for f in (D.check_answers, D.check_members, D.check_instances):
            c = f("a;b")
            self.assertEqual((c["status"], c["detail"], c["fix"]), ("unknown", "'a;b': not checked, not a valid project name", []))

    def test_a_members_file_that_cannot_be_read_is_not_a_host_with_no_member(self):
        path = os.path.join(self.conf, "agents.json")
        self.stubbed(agent="no members yet\n")
        os.symlink(os.path.join(self.t, "nowhere"), path)
        said = "unknown  members: app: not checked, agents.json cannot be read (%s)"
        self.assertEqual(self.row(D.check_members("app")), [said % "No such file or directory"])
        os.remove(path)
        for body, why in (("{", "it is not valid JSON"), ("[]", "it is not in the current shape")):
            self.put(path, body)
            self.assertEqual(self.row(D.check_members("app")), [said % why])

    def test_answers_that_cannot_be_read_are_unknown_with_the_reason(self):
        self.stubbed()
        os.mkdir(os.path.join(self.conf, "projects", "app.json"))
        self.assertEqual(self.row(D.check_answers("app")), ["unknown  answers: app: not checked, the stored answers cannot be read (Is a directory)"])
        if os.getuid():
            self.store("beta")
            os.chmod(os.path.join(self.conf, "projects", "beta.json"), 0)
            self.assertEqual(self.row(D.check_answers("beta")), ["unknown  answers: beta: not checked, the stored answers cannot be read (Permission denied)"])
        self.assertEqual(self.calls(), [])

    def test_the_problems_of_the_answers_are_listed_up_to_ten(self):
        for n in ("app", "many", "silent", "noted", "fine"):
            self.store(n)
        self.stubbed(validate={"app": "roles.build: bad \x1b[31mvalue\u202e\nmodels: worse\n", "many": "".join("p%d\n" % i for i in range(12)), "silent": "",
                               "noted": "ok\nfinding: models.provider is not set\nWARN: a skill\n"})
        self.put(os.path.join(self.out, "validate.noted.rc"), "0")
        fix = "    fix: qargi project validate %s; change an answer with qargi project set %s PATH VALUE"
        self.assertEqual(self.row(D.check_answers("app")), ["warn  answers: app: not valid (2 problems)", "    problem: roles.build: bad ?[31mvalue?", "    problem: models: worse", fix % ("app", "app")])
        many = self.row(D.check_answers("many"))
        self.assertEqual((many[0], len(many), many[10:]), ("warn  answers: many: not valid (12 problems)", 13, ["    problem: p9", "    problem: and 2 more", fix % ("many", "many")]))
        self.assertEqual(self.row(D.check_answers("fine")), ["ok  answers: fine: valid"])
        self.assertEqual(self.row(D.check_answers("noted")), ["ok  answers: noted: valid; 2 notes (qargi project validate noted)"])
        self.assertEqual(self.row(D.check_answers("silent")), ["unknown  answers: silent: not checked, qargi project validate gave no answer (exit 1)"])
        self.assertEqual(self.calls()[0], "project validate " + os.path.join(self.conf, "projects", "app.json"))

    def test_an_instances_list_that_is_not_whole_is_not_checked(self):
        self.cloud(app_build="0" * 16, app_review="1" * 16)
        self.stubbed(instances="app-build  cloud  agent v1 m/high  env env_1  prompt STALE\n")
        want = ["unknown  instances: app: not checked, qargi instances list could not be read (its output is not whole)"]
        ok = "app-build  cloud  agent v1 m/high  env env_1\napp-review  cloud  agent v1 m/high  env env_1%s\n-- active sessions --\n"
        self.assertEqual(self.row(D.check_instances("app")), want, "no heading after the table")
        self.put(os.path.join(self.out, "instances"), "app-build  cloud  agent v1 m/high  env env_1\n-- active sessions --\n")
        self.assertEqual(self.row(D.check_instances("app")), want, "an instance of the registry is missing in it")
        self.put(os.path.join(self.out, "instances"), ok % "")
        self.assertEqual(self.row(D.check_instances("app")), ["ok  instances: app: 2 current"])
        self.put(os.path.join(self.out, "instances"), ok % "  prompt not compared")
        self.assertEqual(self.row(D.check_instances("app")), ["unknown  instances: app: app-review not checked (prompt not compared: it cannot be rendered now, or the role is gone)"])
        self.put(os.path.join(self.conf, "instances.json"), "[]")
        self.assertEqual(self.row(D.check_instances("app")), ["unknown  instances: app: not checked, instances.json cannot be read (it is not an object of instances)"])

    def test_stored_makes_one_list_of_each_and_one_validate_for_each_project(self):
        for n in ("beta", "alpha", "gamma"):
            self.store(n)
        self.put(os.path.join(self.conf, "projects", "Not-a-name.json"), "{}")
        self.members(alpha=["forge"], beta=["forge"])
        self.cloud(beta_build="0" * 16)
        self.stubbed(agent="alpha  forge  build  m/high  /x/f.md\nbeta  forge  build  m/high  /x/f.md (DRIFT: qargi agent refresh forge --project beta)\n",
                     instances="beta-build  cloud  agent v1 m/high  env env_1  prompt STALE\n-- active sessions --\n", validate={"gamma": "bad\n"})
        checks = D.stored_checks()
        self.assertEqual([(c["project"], c["name"], c["status"]) for c in checks],
                         [("alpha", "answers", "ok"), ("alpha", "members", "ok"), ("alpha", "instances", "ok"), ("beta", "answers", "ok"), ("beta", "members", "warn"),
                          ("beta", "instances", "warn"), ("gamma", "answers", "warn"), ("gamma", "members", "ok"), ("gamma", "instances", "ok")])
        path = lambda n: os.path.join(self.conf, "projects", n + ".json")  # noqa: E731
        self.assertEqual(sorted(self.calls()), ["agent list", "instances list"] + ["project validate " + path(n) for n in ("alpha", "beta", "gamma")])
        with open(self.vlog + ".setup") as f:
            self.assertEqual(set(f.read().split()), {"1"}, "every verb is called so that it makes no file")

    def test_at_most_four_verbs_run_at_once(self):
        """The first verbs are held until all 12 calls are handed to the pool and every thread it started is in a verb. No thread is free meanwhile, so the pool
        starts one for each call up to its bound: as many verbs are held together as it ever runs at once."""
        for i in range(10):
            self.store("p%d" % i)
        self.members(p0=["forge"])
        self.cloud(p0_build="0" * 16)
        turn, handed, inside, seen, opened = threading.Condition(), [], [], [], []
        others, submit = set(threading.enumerate()), futures.ThreadPoolExecutor.submit

        def counted(pool, *args, **kw):
            f = submit(pool, *args, **kw)
            with turn:
                handed.append(f)
                turn.notify_all()
            return f

        def verb(*words):
            with turn:
                inside.append(words)
                seen.append(len(inside))
                turn.notify_all()
                if not turn.wait_for(lambda: opened or (len(handed) == 12 and len(inside) == len(set(threading.enumerate()) - others)), timeout=30):
                    raise AssertionError("%d calls handed over, %d verbs inside" % (len(handed), len(inside)))
                opened.append(True)
                turn.notify_all()
                inside.remove(words)
            return 1, "", ""
        with mock.patch.dict(os.environ, self.env), mock.patch.object(D, "qargi_verb", verb), mock.patch.object(futures.ThreadPoolExecutor, "submit", counted):
            D.stored_checks()
        self.assertEqual((len(seen), max(seen)), (12, 4))

    def test_projects_with_no_stored_answers_are_named_in_one_line(self):
        self.store("alpha")
        self.members(alpha=["forge"], ghost=["forge", "scribe"], empty=[])
        self.cloud(ghost_build=None, other_build=None, **{"a;b": None})
        self.stubbed(agent="alpha  forge  build  m/high  /x/f.md\n")
        checks = D.stored_checks()
        self.assertEqual(D.render(checks[3:]), "unknown  answers: no stored answers, so not checked: 'a;b' (1 instance), ghost (2 members, 1 instance), other (1 instance)")
        self.assertEqual((len(checks), checks[3]["project"]), (4, None))
        self.put(os.path.join(self.conf, "agents.json"), "{")
        self.put(os.path.join(self.conf, "instances.json"), "{}")
        self.assertEqual(D.render(D.stored_checks()[3:]), "unknown  answers: whether other projects are recorded is not known, agents.json cannot be read (it is not valid JSON)")

    def test_the_real_verbs_say_unknown_when_a_prompt_cannot_be_rendered(self):
        self.store("alpha")
        self.cloud(alpha_review="0" * 16, alpha_ghost="0" * 16)
        rc, out, _ = self.doctor("--stored")
        self.assertIn("\nwarn  instances: alpha: alpha-review prompt STALE, alpha-ghost not checked (prompt not compared: it cannot be rendered now, or the role is gone)\n", out)
        path = os.path.join(self.conf, "projects", "alpha.json")
        with open(path) as f:
            whole = f.read()
        self.put(path, whole[:len(whole) // 2])
        rc, out, _ = self.doctor("--stored")
        why = "not checked (prompt not compared: it cannot be rendered now, or the role is gone)"
        self.assertEqual((rc, out.splitlines()[-1]), (0, "unknown  instances: alpha: alpha-ghost %s, alpha-review %s" % (why, why)), out)

    def test_the_real_verbs_without_column_say_unknown(self):
        self.store("alpha")
        self.cloud(alpha_review="0" * 16)
        self.put(os.path.join(self.conf, "agents.json"), {"schema": 2, "projects": {"alpha": {"forge": {"roles": ["build"], "file": os.path.join(self.t, "none", "forge.md"),
                                                                                                          "provider": "claude-code", "render": {"path": "forge.md"}}}}})
        _, out, _ = self.doctor("--stored")
        self.assertIn("\nwarn  members: alpha: forge MISSING\n", out)
        _, out, _ = self.doctor("--stored", PATH=os.pathsep.join((self.fakes, self.farm({"column"}))))
        self.assertEqual(out.splitlines()[1:], ["unknown  members: alpha: not checked, qargi agent list could not read the members (its output is empty)",
                                                "unknown  instances: alpha: not checked, qargi instances list could not be read (its output is not whole)"])

    def test_the_real_verbs_over_two_projects_without_the_cloud(self):
        self.store("alpha")
        self.store("beta", budget_cents="many")
        self.cloud(alpha_review=None, beta_build="0" * 16)
        self.put(os.path.join(self.conf, "agents.json"), {"schema": 2, "projects": {"beta": {"forge": {"roles": ["build"], "file": os.path.join(self.t, "none", "forge.md"),
                                                                                                         "provider": "claude-code", "render": {"path": "forge.md"}}}}})
        before = snapshot(self.conf, self.state)
        rc, out, err = self.doctor("--stored")
        self.assertEqual((rc, err), (0, ""), out)
        rows = out.splitlines()
        self.assertEqual(rows[:4], ["ok  answers: alpha: valid", "ok  members: alpha: no member",
                                    "unknown  instances: alpha: alpha-review not checked (no prompt hash is recorded)", "warn  answers: beta: not valid (1 problem)"])
        self.assertTrue(rows[4].startswith("    problem: budget_cents"), rows)
        self.assertEqual(rows[5], "    fix: qargi project validate beta; change an answer with qargi project set beta PATH VALUE")
        self.assertRegex(rows[6], r"^warn  members: beta: forge MISSING")
        self.assertEqual(rows[7:], ["    fix: qargi agent refresh forge --project beta", "warn  instances: beta: beta-build prompt STALE",
                                    '    fix: qargi instances refresh-prompt beta-build --asked "..." (plan, then --plan TOKEN --approved "...")'])
        self.assertEqual(snapshot(self.conf, self.state), before, "nothing is made or changed")
        self.assertFalse(os.path.exists(self.ant), "the cloud is never asked")
        rc, out, _ = self.doctor("--stored", "--json", "--strict")
        doc = json.loads(out)
        self.assertEqual((rc, doc["exit"], doc["warnings"], doc["failures"], doc["strict"], doc["stored"], doc["project"]), (1, 1, 3, 0, True, True, None))
        self.assertEqual([(c["project"], c["name"]) for c in doc["checks"]], [(p, n) for p in ("alpha", "beta") for n in ("answers", "members", "instances")])
        rc, out, _ = self.doctor("beta")                              # the same rows for one project, among those of the host
        for name in ("answers", "members", "instances"):
            self.assertEqual(self.lines(out)[name][0], "warn", out)

    def test_no_project_is_stored(self):
        rc, out, err = self.doctor("--stored", "--strict")
        self.assertEqual((rc, out, err), (0, "unknown  answers: no project is stored on this host\n", ""))
        os.rmdir(os.path.join(self.conf, "projects"))
        self.assertEqual(self.doctor("--stored")[1], out)

    def test_without_a_project_the_three_rows_are_unknown(self):
        rc, out, _ = self.doctor()
        for name in ("answers", "members", "instances"):
            self.assertEqual(self.lines(out)[name], ("unknown", "unknown  %s: not checked (no project)" % name))

    def test_stored_takes_no_project_and_no_managed(self):
        self.store("alpha")
        for args in (("--stored", "alpha"), ("alpha", "--stored"), ("--stored", "--project", "alpha"), ("--stored", "--managed")):
            rc, out, err = self.doctor(*args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertIn("--stored checks every stored project: it takes no project and no --managed", err)

    def test_stored_is_refused_in_a_member_run_before_anything_is_read(self):
        self.stubbed()
        self.store("alpha")
        run = os.path.join(self.t, "run")
        os.makedirs(os.path.join(run, "repo"))
        for n in ("ability", "refs.before"):
            self.put(os.path.join(run, n), "")
        for kw in (dict(env=dict(self.env, QARGI_MEMBER_RUN=run)), dict(env=self.env, cwd=os.path.join(run, "repo"))):
            r = subprocess.run([BIN, "doctor", "--stored"], capture_output=True, text=True, stdin=subprocess.DEVNULL, **kw)
            self.assertEqual((r.returncode, r.stdout), (2, ""), r.stderr)
            self.assertIn("refused [member-lead-verb]", r.stderr)
        with mock.patch.dict(os.environ, QARGI_MEMBER_RUN=run), mock.patch("sys.stderr"):
            self.assertEqual(D.main(["--stored"]), 2)
        self.assertEqual(self.calls(), [])


class UserAgents(Base):
    """A user-level agent file that bears a member's name (lib/agent_copies.py): the directory is the one the runtime's definition names (for claude-code
    ~/.claude/agents), below the scratch HOME of the test."""

    def setUp(self):
        super().setUp()
        self.home = os.environ["HOME"]
        self.udir = os.path.join(self.home, ".claude", "agents")
        self.mfile = os.path.join(self.t, "repo", ".claude", "agents", "worker.md")
        os.makedirs(os.path.dirname(self.mfile))
        with open(self.mfile, "w") as f:
            f.write("---\nname: worker\nmodel: new\n---\n")
        self.project()
        self.conf = os.environ["QARGI_CONF"]
        with open(os.path.join(self.conf, "agents.json"), "w") as f:
            json.dump({"schema": 2, "projects": {"app": {"worker": {"roles": ["build"], "file": self.mfile, "provider": "claude-code",
                                                                    "render": {"path": "worker.md"}}}}}, f)

    def tearDown(self):
        shutil.rmtree(os.path.join(self.home, ".claude"), ignore_errors=True)
        p = os.path.join(self.conf, "agents.json")
        if os.path.exists(p):
            os.remove(p)
        super().tearDown()

    def user_file(self, text, name="worker.md"):
        os.makedirs(self.udir, exist_ok=True)
        with open(os.path.join(self.udir, name), "w") as f:
            f.write(text)
        return os.path.join(self.udir, name)

    def check(self, *args):
        rc, out, err = self.doctor(*args)
        self.assertEqual(rc, 0, out + err)
        return self.lines(out)["user-agents"]

    def test_no_file_is_ok(self):
        status, text = self.check("app")
        self.assertEqual(status, "ok", text)
        self.assertIn("no user-level agent file bears the name of a registered member", text)

    def test_no_member_recorded_is_ok_and_says_so(self):
        os.remove(os.path.join(self.conf, "agents.json"))
        self.user_file("x")
        status, text = self.check("app")
        self.assertEqual(status, "ok", text)
        self.assertIn("no member is recorded on this host", text)

    def test_a_file_of_another_name_is_not_a_copy(self):
        self.user_file("x", "mine.md")
        self.assertEqual(self.check("app")[0], "ok")

    def test_a_copy_that_differs_warns_and_names_the_ways_out(self):
        path = self.user_file("---\nname: worker\nmodel: old\n---\n")
        status, text = self.check("app")
        self.assertEqual(status, "warn", text)
        self.assertIn("1 user-level agent file bears the name of a registered member", text)
        self.assertIn("~/.claude/agents/worker.md (differs from the member file of project app)", text)      # the home as ~, the commands in full
        self.assertIn("fix: ~/.claude/agents/worker.md (nothing is run for you):", text)
        self.assertIn("back it up and refresh it from the member file: cp -p %s %s.bak && cp %s %s" % (path, path, self.mfile, path), text)
        self.assertIn("or move it aside: mv %s %s.bak" % (path, path), text)

    def test_a_copy_equal_to_the_member_file_still_warns_and_says_it_is_equal(self):
        self.user_file(open(self.mfile).read())
        status, text = self.check("app")
        self.assertEqual(status, "warn", text)
        self.assertIn("equal to the member file now", text)

    def test_a_member_file_that_is_gone_cannot_be_compared(self):
        self.user_file("x")
        os.remove(self.mfile)
        status, text = self.check("app")
        self.assertEqual(status, "warn", text)
        self.assertIn("cannot be compared with the member file", text)

    def test_the_checks_do_not_need_a_project(self):
        self.user_file("x")
        self.assertEqual(self.check()[0], "warn")

    def test_json_lists_each_file_with_what_it_was_compared_to(self):
        path = self.user_file("x")
        rc, out, err = self.doctor("app", "--json")
        self.assertEqual(rc, 0, out + err)
        c = next(c for c in json.loads(out)["checks"] if c["name"] == "user-agents")
        self.assertEqual(c["files"], [{"path": path, "member": "worker", "runtime": "claude-code",
                                       "against": [{"project": "app", "file": self.mfile, "state": "differs"}]}])

    def test_it_writes_nothing(self):
        self.user_file("x")
        before = snapshot(self.home, self.conf)
        self.doctor("app")
        self.doctor("app", "--json")
        self.assertEqual(snapshot(self.home, self.conf), before)
        self.assertFalse(os.path.exists(os.path.join(self.udir, "worker.md.bak")))

    def test_help_names_it(self):
        r = subprocess.run([BIN, "doctor", "--help"], capture_output=True, text=True, env=self.env)
        self.assertIn("user-agents", " ".join(r.stdout.split()))


class Shm(Base):
    def test_an_empty_parent_is_ok(self):
        rc, out, _ = self.doctor()
        self.assertEqual(self.lines(out)["shm"][0], "ok", out)
        self.assertIn("0 orphaned", out)

    def test_an_old_unnamed_directory_is_an_orphan_and_nothing_is_removed(self):
        a, b = self.orphan("AAAAAA", 5), self.orphan("BBBBBB", 3)
        new, link = self.orphan("NEWNEW", 0), self.orphan("LINKED", 0, link=True)
        named = self.orphan("NAMED1", 9)
        os.makedirs(os.environ["QARGI_STATE"], exist_ok=True)
        with open(os.path.join(os.environ["QARGI_STATE"], "local-runs.jsonl"), "w") as f:
            f.write(json.dumps({"run": os.path.join(self.t, "run-gone"), "tmpdir": named}) + "\n")
        before = tree(self.shm)
        rc, out, _ = self.doctor()
        st, text = self.lines(out)["shm"]
        self.assertEqual((rc, st), (0, "warn"), out)
        self.assertIn("2 orphaned", text)
        self.assertIn("qargi local clean --orphans", text)
        self.assertEqual(tree(self.shm), before, "doctor removed or touched something")
        for p in (a, b, new, link, named):
            self.assertTrue(os.path.lexists(p), p)

    def test_the_count_is_the_listing_of_clean_orphans(self):
        self.orphan("AAAAAA", 5)
        self.orphan("FRESHF", 5)
        with open(os.path.join(self.shm, "qargi-run.FRESHF", "g"), "w") as f:                    # an old directory with a file that is new: kept
            f.write("new")
        r = subprocess.run([BIN, "local", "clean", "--orphans"], capture_output=True, text=True, env=self.env)
        self.assertEqual(sum(1 for line in r.stdout.splitlines() if line.startswith("orphan ")), 1, r.stdout)
        self.assertIn("1 orphaned", self.doctor()[1])

    def test_little_free_space_warns(self):
        rc, out, _ = self.doctor(QARGI_DOCTOR_MIN_FREE="101")
        st, text = self.lines(out)["shm"]
        self.assertEqual(st, "warn", out)
        self.assertIn("less than 101% is free", text)

    def test_the_default_limit_is_ten_percent(self):
        class St:
            f_frsize, f_blocks, f_bavail = 1024, 1000, 99
        env = {k: v for k, v in os.environ.items() if k != "QARGI_DOCTOR_MIN_FREE"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.dict(os.environ, {"QARGI_RUN_TMP": self.shm}), mock.patch.object(D.os, "statvfs", return_value=St):
            low = D.check_shm()
            St.f_bavail = 100
            enough = D.check_shm()
        self.assertEqual((low["status"], enough["status"]), ("warn", "ok"), (low, enough))

    def test_a_parent_that_is_not_a_directory_is_unknown(self):
        rc, out, _ = self.doctor(QARGI_RUN_TMP=os.path.join(self.t, "nowhere"))
        self.assertEqual(self.lines(out)["shm"][0], "unknown", out)


class WindowSource(Base):
    def lead_session(self, model, tokens=1000):
        """A transcript of the lead's own session for the directory the doctor runs in: one assistant turn of that model (model None: a turn
        with no model id; tokens None: no turn that counts, only a user line)."""
        d = os.path.join(os.environ["HOME"], ".claude", "projects", re.sub(r"[^A-Za-z0-9]", "-", os.path.realpath(os.getcwd())))
        os.makedirs(d, exist_ok=True)
        self.addCleanup(shutil.rmtree, d, True)
        msg = {} if model is None else {"model": model}
        if tokens is not None:
            msg["usage"] = {"input_tokens": tokens}
        with open(os.path.join(d, "lead-session.jsonl"), "w") as f:
            f.write(json.dumps({"type": "assistant" if tokens is not None else "user", "isSidechain": False, "message": msg}) + "\n")

    def test_no_project_is_unknown(self):
        rc, out, _ = self.doctor()
        self.assertEqual(self.lines(out)["window-source"][0], "unknown", out)

    def test_ids_in_the_table_are_ok_and_the_source_is_named(self):
        self.project(roles={"build": {"model": "model-a-1m"}, "review": {"model": "model-b[1m]"}})
        rc, out, _ = self.doctor("app")
        st, text = self.lines(out)["window-source"]
        self.assertEqual(st, "ok", out)
        with open(os.path.join(ROOT, "lib", "providers", "claude-code.json")) as f:
            n = len(json.load(f)["resources"]["transcripts"]["windows"])                                 # the shipped table, not a copy of it
        self.assertIn("table of claude-code (shipped, lib/providers/claude-code.json): %d entries, 200,000 assumed otherwise" % n, text)
        self.assertIn("the runtime may cap it lower on some plans; the answer lead.context_window overrides it", text)
        self.assertIn("2 model ids checked", text)

    def test_an_id_that_is_not_in_the_table_warns(self):
        self.project(roles={"build": {"model": "model-a-1m"}, "write": {"model": "plain-model"}, "test": {"model": None}})
        rc, out, _ = self.doctor("app")
        st, text = self.lines(out)["window-source"]
        self.assertEqual((rc, st), (0, "warn"), out)
        self.assertIn("not in the table: plain-model", text)
        self.assertIn("the runtime may cap it lower on some plans; the answer lead.context_window overrides it", text)
        self.assertNotIn("model-a-1m (", text)
        self.assertEqual(self.doctor("app", "--strict")[0], 1)

    def test_the_answer_overrides_the_table(self):
        self.project(roles={"write": {"model": "plain-model"}}, lead={"context_window": 300000})
        st, text = self.lines(self.doctor("app")[1])["window-source"]
        self.assertEqual(st, "ok", text)
        self.assertIn("answer lead.context_window = 300,000 overrides", text)

    def test_no_model_id_is_ok_when_the_leads_model_is_in_the_table(self):
        self.project(roles={"build": {"model": None}})
        self.lead_session("claude-opus-5-5")
        st, text = self.lines(self.doctor("app")[1])["window-source"]
        self.assertEqual(st, "ok", text)
        self.assertIn("no role names a model id", text)
        self.assertIn("the lead's own model claude-opus-5-5 is in the table", text)
        self.lead_session("claude-opus-4-5-20251101")                                                  # a known 200,000 window is in the table too
        text = self.lines(self.doctor("app")[1])["window-source"][1]
        self.assertIn("the lead's own model claude-opus-4-5-20251101 is in the table", text)

    def test_the_leads_model_that_is_not_in_the_table_warns(self):
        self.project(roles={"build": {"model": "model-a-1m"}})
        self.lead_session("claude-plain-9")
        rc, out, _ = self.doctor("app")
        st, text = self.lines(out)["window-source"]
        self.assertEqual((rc, st), (0, "warn"), out)
        self.assertIn("the lead's own model is not in the table: claude-plain-9", text)
        self.assertNotIn("not in the table: model-a-1m", text)
        self.assertIn("fix: set the answer lead.context_window", text)
        self.assertEqual(self.doctor("app", "--strict")[0], 1)
        self.project(roles={"write": {"model": "plain-model"}})                                          # the roles' ids and the lead's are both named
        text = self.lines(self.doctor("app")[1])["window-source"][1]
        self.assertIn("not in the table: plain-model", text)
        self.assertIn("the lead's own model is not in the table: claude-plain-9", text)

    def test_the_answer_settles_the_leads_model_too(self):
        self.project(roles={"build": {"model": None}}, lead={"context_window": 300000})
        self.lead_session("claude-plain-9")
        st, text = self.lines(self.doctor("app")[1])["window-source"]
        self.assertEqual(st, "ok", text)
        self.assertNotIn("lead's own model", text)

    def test_a_lead_model_that_cannot_be_determined_is_not_a_warning(self):
        self.project(roles={"build": {"model": "model-a-1m"}})                                           # no transcript of the lead's session
        st, text = self.lines(self.doctor("app")[1])["window-source"]
        self.assertEqual(st, "ok", text)
        self.assertIn("1 model id checked", text)
        self.assertIn("the lead's own model cannot be determined", text)
        self.project(roles={"build": {"model": None}})                                                   # nothing at all to check: unknown, not ok
        rc, out, _ = self.doctor("app", "--strict")
        st, text = self.lines(out)["window-source"]
        self.assertEqual((rc, st), (0, "unknown"), out)
        self.assertIn("the lead's own model cannot be determined (no transcript of its session)", text)

    def test_what_was_found_of_the_leads_session_is_said(self):
        for roles in ({"build": {"model": "model-a-1m"}}, {"build": {"model": None}}):                   # ok, and unknown: both carry the words
            self.project(roles=roles)
            self.lead_session("claude-plain-9", tokens=None)                                             # a transcript with no counted turn
            st, text = self.lines(self.doctor("app")[1])["window-source"]
            self.assertIn("the lead's own model cannot be determined (its transcript has no counted turn)", text)
            self.assertNotIn("no transcript of its session", text)
            self.lead_session(None)                                                                      # a counted turn that names no model id
            st, text = self.lines(self.doctor("app")[1])["window-source"]
            self.assertIn("the lead's own model cannot be determined (the last turn of its transcript names no model id)", text)
            self.assertNotIn("no transcript of its session", text)
            self.assertNotEqual(st, "warn", text)

    def test_it_writes_nothing(self):
        self.project(roles={"build": {"model": None}})
        self.lead_session("claude-plain-9")
        home = os.environ["HOME"]
        before = snapshot(home, os.environ["QARGI_CONF"])
        self.doctor("app")
        self.assertEqual(snapshot(home, os.environ["QARGI_CONF"]), before)

    def test_a_project_without_a_runtime_is_unknown(self):
        self.project(models={"provider": ""})
        self.assertEqual(self.lines(self.doctor("app")[1])["window-source"][0], "unknown")

    def test_project_option_is_the_same_as_the_argument(self):
        self.project(roles={"write": {"model": "plain-model"}})
        self.assertEqual(self.lines(self.doctor("--project", "app")[1])["window-source"][0], "warn")

    def test_the_project_in_effect_is_used(self):
        self.project(roles={"write": {"model": "plain-model"}})
        rc, out, _ = self.doctor(QARGI_PROJECT="app")
        self.assertEqual(self.lines(out)["window-source"][0], "warn", out)


class ProjectEnv(Base):
    def setUp(self):
        super().setUp()
        shutil.rmtree(os.path.join(os.environ["QARGI_STATE"], "env"), ignore_errors=True)   # the state directory outlives a test
        self.addCleanup(shutil.rmtree, os.path.join(os.environ["QARGI_STATE"], "env"), ignore_errors=True)

    def record(self, doc, name="app"):
        d = os.path.join(os.environ["QARGI_STATE"], "env")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name + ".json"), "w") as f:
            json.dump(doc, f)

    def test_no_project_is_unknown(self):
        status, text = self.lines(self.doctor()[1])["project-env"]
        self.assertEqual(status, "unknown", text)

    def test_never_run_is_unknown_and_names_the_verb(self):
        self.project()
        rc, out, _ = self.doctor("app")
        status, text = self.lines(out)["project-env"]
        self.assertEqual((rc, status), (0, "unknown"), out)
        self.assertIn("project-env: never run", text)
        self.assertIn("qargi env check --project app", text)

    def test_a_record_without_a_check_is_never_run(self):
        self.project()
        self.record({"apply": {"time": "2026-11-01T00:00:00Z"}})
        self.assertEqual(self.lines(self.doctor("app")[1])["project-env"][0], "unknown")

    def test_the_last_verdict_and_time_are_shown(self):
        self.project()
        self.record({"check": {"verdict": "ENV OK", "time": "2026-11-09T10:00:00Z", "head": "abc1234def"}})
        status, text = self.lines(self.doctor("app")[1])["project-env"]
        self.assertEqual(status, "ok", text)
        self.assertIn("project-env: last env check ENV OK at 2026-11-09T10:00:00Z", text)

    def test_an_incomplete_verdict_warns(self):
        self.project()
        self.record({"check": {"verdict": "ENV INCOMPLETE: 2 missing", "time": "2026-11-09T10:00:00Z"}})
        rc, out, _ = self.doctor("app", "--strict")
        status, text = self.lines(out)["project-env"]
        self.assertEqual((status, rc), ("warn", 1), out)
        self.assertIn("last env check ENV INCOMPLETE: 2 missing at 2026-11-09T10:00:00Z", text)

    def test_an_unreadable_record_is_unknown_never_a_failure(self):
        self.project()
        d = os.path.join(os.environ["QARGI_STATE"], "env")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "app.json"), "w") as f:
            f.write("{not json")
        rc, out, _ = self.doctor("app")
        self.assertEqual((rc, self.lines(out)["project-env"][0]), (0, "unknown"), out)

    def test_the_projects_code_is_never_run_and_nothing_is_written(self):
        """The project's doctor command is a script that would leave a file; doctor reads the record and runs none of it."""
        marker = os.path.join(self.t, "ran")
        self.project(env={"doctor_command": ["sh", "-c", "touch " + marker]})
        self.record({"check": {"verdict": "ENV OK", "time": "2026-11-09T10:00:00Z"}})
        before = snapshot(os.environ["QARGI_STATE"])
        self.doctor("app")
        self.assertFalse(os.path.exists(marker))
        self.assertEqual(snapshot(os.environ["QARGI_STATE"]), before)


class Tools(Base):
    """flock, timeout and cmp: a host without one is told so."""

    def test_both_found_is_ok(self):
        rc, out, err = self.doctor()
        self.assertEqual(self.lines(out)["tools"][0], "ok", out)
        self.assertIn("flock, timeout, cmp found on PATH", out)

    def test_a_missing_tool_warns_and_says_what_it_is_for(self):
        for gone in ("flock", "timeout"):
            e = dict(self.env, PATH=self.fakes + os.pathsep + self.farm({gone}))
            r = subprocess.run([BIN, "doctor", "--json"], capture_output=True, text=True, env=e, stdin=subprocess.DEVNULL)
            doc = json.loads(r.stdout)
            tools = [c for c in doc["checks"] if c["name"] == "tools"][0]
            self.assertEqual(tools["status"], "warn", (gone, tools))
            self.assertIn("%s is not on PATH" % gone, tools["detail"])
            self.assertEqual(tools["detail"].count("is not on PATH"), 1, tools)
            self.assertTrue(any("make bootstrap" in f for f in tools["fix"]), tools)
            self.assertEqual(r.returncode, 0, "a finding is no failure")
            self.assertEqual(subprocess.run([BIN, "doctor", "--strict"], capture_output=True, text=True, env=e, stdin=subprocess.DEVNULL).returncode, 1)

    def test_both_missing_are_named_together(self):
        with mock.patch.object(D.shutil, "which", return_value=None):
            c = D.check_tools()
        self.assertEqual(c["status"], "warn")
        self.assertIn("flock is not on PATH", c["detail"])
        self.assertIn("timeout is not on PATH", c["detail"])


# what some builds print for `gitleaks version`, with the help of a `dir` the scan can use
UNSET_VERSION_GITLEAKS = ('#!/bin/sh\ncase "$1" in dir) echo "      --max-archive-depth int";; '
                          '*) echo "version is set by build process";; esac\n')


class Gitleaks(Base):
    """gitleaks, the secret scanner: a missing one fails (exit 1 without --strict, never a warning or expected), a build that does not know its version is still found,
    and its version is the package manager's, else `present, version unknown`. PATH is a farm of the system bin directories without the programs a
    case leaves out, in front of it a directory of fakes."""
    default_gitleaks = False
    PKG = ("pacman", "dpkg-query", "rpm")

    def run_doctor(self, gone, *args):
        rc, out, _ = self.doctor(*args, PATH=self.fakes + os.pathsep + self.farm(set(gone)))
        return rc, out

    def found(self, gone, **fakes):
        """The gitleaks check of a run in which the programs `gone` are not there and each fake (name -> script text) is."""
        for n, text in fakes.items():
            script(os.path.join(self.fakes, n), text)
        rc, out = self.run_doctor(gone, "--json")
        return [c for c in json.loads(out)["checks"] if c["name"] == "gitleaks"][0]

    def test_found_with_its_version(self):
        c = self.found(("gitleaks",) + self.PKG, gitleaks=GITLEAKS)
        self.assertEqual((c["status"], c["fix"]), ("ok", []), c)
        self.assertRegex(c["detail"], r"^8\.30\.1 \(/")

    def test_a_build_that_does_not_know_its_version_is_found_and_reports_the_package_version(self):
        c = self.found(("gitleaks",) + self.PKG, gitleaks=UNSET_VERSION_GITLEAKS, pacman='#!/bin/sh\necho "gitleaks 8.1.2-3"\n')
        self.assertEqual(c["status"], "ok", c)
        self.assertRegex(c["detail"], r"^8\.1\.2 \(/")

    def test_a_build_without_a_version_and_no_package_is_present_with_the_version_unknown(self):
        c = self.found(("gitleaks",) + self.PKG, gitleaks=UNSET_VERSION_GITLEAKS)
        self.assertEqual((c["status"], c["fix"]), ("ok", []), c)
        self.assertRegex(c["detail"], r"^present, version unknown \(/")

    def test_a_package_manager_that_does_not_have_it_is_not_believed(self):
        c = self.found(("gitleaks",) + self.PKG, gitleaks=UNSET_VERSION_GITLEAKS, pacman='#!/bin/sh\necho "error: package was not found" >&2\nexit 1\n')
        self.assertRegex(c["detail"], r"^present, version unknown")

    def test_missing_fails_without_strict_and_is_never_a_warning(self):
        rc, out = self.run_doctor(("gitleaks",))
        status, line = self.lines(out)["gitleaks"]
        self.assertEqual(status, "fail", out)
        self.assertIn("gitleaks is not on PATH", line)
        self.assertIn("failed check", line)
        self.assertIn("make bootstrap installs it", out)
        self.assertEqual(rc, 1, "a missing gitleaks fails the doctor")
        self.assertEqual(self.run_doctor(("gitleaks",), "--strict")[0], 1)
        rc, out = self.run_doctor(("gitleaks",), "--json")
        doc = json.loads(out)
        self.assertEqual((rc, doc["exit"], doc["failures"]), (1, 1, 1))
        script(os.path.join(self.fakes, "gitleaks"), GITLEAKS)
        rc, out = self.run_doctor(self.PKG, "--json")                  # with it: no failure, and the exit status of the other checks
        self.assertEqual(json.loads(out)["failures"], 0)

    def test_check_unit(self):
        with mock.patch.object(D.shutil, "which", return_value=None):
            c = D.check_gitleaks()
        self.assertEqual(c["status"], "fail")
        import gitleaks as GL
        with mock.patch.object(D.shutil, "which", side_effect=lambda n, **k: "/x/gitleaks" if n == "gitleaks" else None), \
                mock.patch.object(GL, "_run", return_value=(0, "gitleaks version 9.8.7\n", "")):
            c = D.check_gitleaks()
        self.assertEqual((c["status"], c["detail"]), ("ok", "9.8.7 (/x/gitleaks)"))

    def test_an_older_gitleaks_fails_with_the_lines_that_replace_it(self):
        c = self.found(("gitleaks",) + self.PKG, gitleaks='#!/bin/sh\necho "gitleaks version 8.26.0"\n')
        self.assertEqual(c["status"], "fail", c)
        self.assertIn("8.26.0", c["detail"])
        self.assertIn("older than 8.27.0", c["detail"])
        self.assertIn("sha256sum -c -", "\n".join(c["fix"]))

    def test_a_good_gitleaks_behind_an_older_one_is_named(self):
        import gitleaks as GL
        with tempfile.TemporaryDirectory() as home:
            old, good = os.path.join(home, "old"), os.path.join(home, ".local/bin")
            for d, v in ((old, "8.26.0"), (good, "8.30.1")):
                os.makedirs(d)
                script(os.path.join(d, "gitleaks"), '#!/bin/sh\necho "gitleaks version %s"\n' % v)
            with mock.patch.dict(os.environ, HOME=home, PATH=os.pathsep.join((old, good, "/usr/bin"))):
                c = D.check_gitleaks()
                self.assertEqual(GL.problem(os.path.join(good, "gitleaks")), None)
            self.assertEqual(c["status"], "fail", c)
            self.assertIn("~/.local/bin/gitleaks is new enough, but PATH finds the older one first and that one is used", c["detail"])
            self.assertIn("export PATH=", c["fix"][-1])

    def test_a_build_without_a_version_that_lacks_what_the_scan_needs_fails(self):
        c = self.found(("gitleaks",) + self.PKG, gitleaks='#!/bin/sh\necho "version is set by build process"\n',
                       pacman='#!/bin/sh\necho "gitleaks 8.30.1-1"\n')
        self.assertEqual(c["status"], "fail", c)
        self.assertIn("tells no version", c["detail"])

    def test_the_minimum_itself_is_usable(self):
        c = self.found(("gitleaks",) + self.PKG, gitleaks='#!/bin/sh\necho "gitleaks version 8.27.0"\n')
        self.assertEqual(c["status"], "ok", c)

    def test_the_package_managers_are_asked_in_turn(self):
        asked = []

        def fake_run(argv):
            asked.append(os.path.basename(argv[0]))
            return (0, "version is set by build process\n", "") if argv[1:] == ["version"] else (1, "", "") if argv[0] == "pacman" else (0, "1:8.16.0-1\n", "")
        import gitleaks as GL
        with mock.patch.object(GL.shutil, "which", return_value="/x/prog"), mock.patch.object(GL, "_run", side_effect=fake_run):
            self.assertEqual(GL.shown_version("/x/gitleaks"), "8.16.0")
        self.assertEqual(asked, ["gitleaks", "pacman", "dpkg-query"])


def versioned_git(answer):
    """A git that answers its version command with answer and passes every other call to the real git."""
    return "#!/bin/sh\ncase \"$1\" in version|--version) echo '%s'; exit 0;; esac\nexec %s \"$@\"\n" % (answer, shutil.which("git"))


class Git(Base):
    """git and the version the secret scan needs (secret_scan.GIT_MIN, 2.36: git log --diff-merges=remerge): an older git, one whose version
    cannot be read and a missing one fail (exit 1 without --strict, never a warning or expected); 2.36 and newer are ok."""

    def git_check(self, answer, *args):
        script(os.path.join(self.fakes, "git"), versioned_git(answer))
        rc, out, _ = self.doctor(*args)
        return rc, out

    def test_an_older_git_fails_and_the_doctor_exits_1(self):
        rc, out = self.git_check("git version 2.34.1")
        status, text = self.lines(out)["git"]
        self.assertEqual((status, rc), ("fail", 1), out)
        self.assertIn("git 2.34.1 (%s) is older than 2.36" % os.path.join(self.fakes, "git"), text)
        self.assertIn("--diff-merges=remerge", text)
        self.assertIn("    fix: install git 2.36 or newer", text)
        rc, out = self.git_check("git version 2.35.9", "--json")
        doc = json.loads(out)
        self.assertEqual((rc, doc["exit"], doc["failures"]), (1, 1, 1))
        self.assertEqual(self.git_check("no version here")[0], 1, "a version that cannot be read fails")

    def test_the_version_the_scan_needs_and_newer_are_ok(self):
        for answer, shown in (("git version 2.36.0", "2.36.0"), ("git version 2.56.1", "2.56.1"), ("git version 3.0.0", "3.0.0")):
            rc, out = self.git_check(answer, "--json")
            c = [c for c in json.loads(out)["checks"] if c["name"] == "git"][0]
            self.assertEqual((c["status"], c["fix"]), ("ok", []), c)
            self.assertEqual(c["detail"], "%s (%s), at least the 2.36 the secret scan needs" % (shown, os.path.join(self.fakes, "git")))
            self.assertEqual((rc, json.loads(out)["failures"]), (0, 0), answer)

    def test_check_unit(self):
        import secret_scan as SS
        self.assertEqual(SS.GIT_MIN, (2, 36))
        with mock.patch.object(D.shutil, "which", return_value=None):
            self.assertEqual(D.check_git()["status"], "fail")
        with mock.patch.object(D.shutil, "which", return_value="/x/git"), mock.patch.object(D, "run", return_value=(0, "git version 2.35.1\n", "")):
            c = D.check_git()
        self.assertEqual(c["status"], "fail")
        self.assertTrue(c["detail"].startswith("git 2.35.1 (/x/git) is older than 2.36: "), c)
        with mock.patch.object(D.shutil, "which", return_value="/x/git"), mock.patch.object(D, "run", return_value=(None, "", "/x/git cannot be run")):
            self.assertEqual(D.check_git()["status"], "fail")


FAILING_BWRAP = """#!/bin/sh
if [ "$1" = --version ]; then echo "bubblewrap 0.9.0"; exit 0; fi
echo "bwrap: setting up uid map: Permission denied" >&2
exit 1
"""


def sandbox_works():
    import gate_sandbox as GS
    return GS.probe_namespaces()


class Sandbox(Base):
    """bwrap and what the step sandbox can do here, found by probe (lib/gate_sandbox.py). A missing bwrap warns; a sandbox or an overlay that
    cannot be made is expected (a known limit, not a warning: --strict does not fail on it). QARGI_BWRAP names a fake; the overlay probe is
    forced off with QARGI_GATE_TEST_NO_OVERLAY=1."""

    def test_a_missing_bwrap_warns_and_names_the_package(self):
        rc, out, _ = self.doctor(QARGI_BWRAP=os.path.join(self.t, "no-bwrap"))
        found = self.lines(out)
        self.assertEqual(found["bwrap"][0], "warn", out)
        self.assertIn("bubblewrap", found["bwrap"][1])
        self.assertIn("make bootstrap", found["bwrap"][1])
        self.assertEqual((found["sandbox"][0], found["sandbox-overlay"][0]), ("unknown", "unknown"))
        self.assertEqual(rc, 0)
        self.assertEqual(self.doctor("--strict", QARGI_BWRAP=os.path.join(self.t, "no-bwrap"))[0], 1)

    def test_namespaces_that_cannot_be_made_are_expected_with_the_probes_reason(self):
        fake = script(os.path.join(self.fakes, "bwrap-fails"), FAILING_BWRAP)
        rc, out, _ = self.doctor("--strict", QARGI_BWRAP=fake)
        found = self.lines(out)
        self.assertEqual(found["bwrap"], ("ok", "ok  bwrap: 0.9.0 (%s)" % fake), out)
        self.assertEqual(found["sandbox"][0], "expected", out)
        self.assertIn("probe: bwrap: setting up uid map: Permission denied", found["sandbox"][1])
        self.assertIn("refuses every profile but none", found["sandbox"][1])
        self.assertEqual(found["sandbox-overlay"][0], "unknown")
        self.assertEqual(found["member-sandbox"][0], "warn")
        self.assertEqual(rc, 1, "the member probe warns without a project, even though the gate limitation is expected")
        doc = json.loads(self.doctor("--json", QARGI_BWRAP=fake)[1])
        self.assertEqual(doc["warnings"], 1)
        self.assertEqual([c["name"] for c in doc["checks"] if c["status"] == "warn"], ["member-sandbox"])
        self.assertEqual([c["status"] for c in doc["checks"] if c["name"] == "sandbox"], ["expected"])

    def test_the_default_bwrap_passes_both_probes(self):
        rc, out, _ = self.doctor("--strict")
        found = self.lines(out)
        self.assertEqual(found["bwrap"], ("ok", "ok  bwrap: 0.9.0 (%s)" % self.env["QARGI_BWRAP"]), out)
        self.assertEqual((found["sandbox"][0], found["sandbox-overlay"][0]), ("ok", "ok"), out)
        self.assertEqual(rc, 0, out)

    def test_overlay_forced_off_is_expected(self):
        rc, out, _ = self.doctor("--strict", QARGI_GATE_TEST_NO_OVERLAY="1")
        found = self.lines(out)
        self.assertEqual(found["bwrap"][0], "ok")
        self.assertEqual(found["sandbox"][0], "ok", out)
        self.assertEqual(found["sandbox-overlay"][0], "expected", out)
        self.assertIn("probe: forced off by QARGI_GATE_TEST_NO_OVERLAY=1", found["sandbox-overlay"][1])
        self.assertIn("refuses a profile with an overlay bind", found["sandbox-overlay"][1])
        self.assertEqual(rc, 0)

    def test_a_host_that_can_is_ok_and_the_probe_leaves_nothing(self):
        import gate_sandbox as GS
        ok, why = sandbox_works()
        if not ok:
            self.skipTest("the sandbox cannot be set up here (probe: %s)" % why)
        tmp = os.path.join(self.t, "tmp")
        os.makedirs(tmp)
        rc, out, _ = self.doctor(TMPDIR=tmp, QARGI_BWRAP=GS.find_bwrap())
        found = self.lines(out)
        self.assertRegex(found["bwrap"][1], r"^ok  bwrap: [0-9]+(\.[0-9]+)+ \(/")
        self.assertEqual(found["sandbox"][0], "ok", out)
        self.assertEqual(found["sandbox-overlay"][0], "ok" if GS.probe_overlay(self.t)[0] else "expected", out)
        per_call, _ = MS.probe("per_call")
        self.assertEqual(found["member-sandbox"][0], "ok" if per_call else "warn", out)
        self.assertEqual(found["member-sandbox-leaks"][0], "ok" if per_call else "unknown", out)
        self.assertEqual(os.listdir(tmp), [], "the overlay probe removes its directory")


class TaskCheck(Base):
    """The row task-check: with a project, whether its task checks have a sandbox here."""

    def rows(self, answers, refused=None):
        import gate_sandbox as GS
        import provider as P
        with mock.patch.object(P, "project_answers", return_value=answers), \
                mock.patch.object(GS, "check_available", side_effect=GS.Refused(refused) if refused else None):
            return [(c["status"], c["detail"]) for c in D.check_task_check("demo")]

    def test_the_row(self):
        self.assertEqual(D.check_task_check(None), [])
        self.assertEqual(self.rows({}), [("ok", "the sandbox profile terminal of the task checks can be set up")])
        for answers, refused, text in (({}, "the sandbox terminal cannot be set up", "the sandbox terminal cannot be set up"),
                                       ({"task_check": {"sandbox": "nowhere-here", "sandbox_sha256": "0" * 64}}, None, "nowhere-here")):
            (status, detail), = self.rows(answers, refused)
            self.assertEqual(status, "fail")
            self.assertIn("no task check of demo can run here, so none of its task branches can be merged: ", detail)
            self.assertIn(text, detail)

    def test_only_with_a_project(self):
        self.assertNotIn("task-check", self.lines(self.doctor()[1]))


class MemberSandbox(Base):
    ACCEPT = {"by": "owner", "at": "2026-12-15T12:00:00Z", "reason": "test exception"}
    SOURCES = staticmethod(D.hook_settings)

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(D, "hook_settings", return_value=(["/none"], [], [], [])))   # never this host's own settings

    def checks(self, project="app", *, per_call=(True, ""), nested=(True, ""), process=None, outer=None, leaks=(True, "")):
        results = [per_call, nested] if process is None else [per_call, process, nested]
        if outer is not None:
            results.append(outer)
        with (mock.patch.object(MS, "probe", side_effect=results) as probe,
              mock.patch.object(MS, "leak_check", return_value=leaks) as leak):
            rows = D.check_member_sandbox(project)
        self.assertEqual(probe.call_args_list[0], mock.call("per_call"))
        self.assertEqual(probe.call_count, len(results))
        self.assertEqual(leak.call_count, int(per_call[0]))
        self.process = probe.call_args_list[1]
        if outer is not None:
            self.assertEqual(probe.call_args_list[-1], mock.call("process", self.process.args[1]))
        self.isolation = [(c["runtime"], c["level"]) for c in rows if c["name"] == "isolation"]
        self.read_only = {c["runtime"]: c.get("read_only_level") for c in rows if c["name"] == "isolation"}
        for row in rows:
            if row["name"] == "isolation":
                known = {"strong": "ok", "weak": "expected", "none": "fail"}
                if "unknown" in (row["level"], row["read_only_level"]):
                    self.assertIn(row["status"], ("warn", "unknown"))
                else:
                    self.assertEqual(row["status"], known[row["level"]])
        return {c["name"]: c for c in rows if c["name"] != "isolation"}

    def test_each_runtime_uses_its_own_shape(self):
        import provider as P
        self.project(models={"provider": {"local": "claude-code"}, "extra_runtimes": {"local": ["codex", "claude-code", "codex"]}})
        before = snapshot(os.environ["QARGI_CONF"], os.environ["QARGI_STATE"])
        rows = self.checks()
        self.assertEqual(snapshot(os.environ["QARGI_CONF"], os.environ["QARGI_STATE"]), before)
        self.assertEqual(self.process, mock.call("process", P.definition("codex", "local")["dispatch"]["sandbox"], nested=True))
        for name in ("member-sandbox", "member-sandbox-nested", "member-sandbox-leaks"):
            self.assertEqual(rows[name]["status"], "ok")
        self.assertEqual(self.isolation, [("claude-code", "strong"), ("codex", "strong")])
        inner = (False, "inner bwrap exited 1")
        rows = self.checks(nested=inner, outer=(True, ""))
        self.assertEqual(rows["member-sandbox"]["status"], "ok")
        self.assertEqual(self.isolation, [("claude-code", "strong"), ("codex", "strong")])
        self.assertEqual(rows["member-sandbox-nested"]["status"], "warn")
        self.assertIn("codex: inner bwrap exited 1", rows["member-sandbox-nested"]["detail"])
        rows = self.checks(nested=inner, outer=(False, "outer view unavailable"))
        self.assertIn("outer view unavailable", rows["member-sandbox"]["detail"])
        self.assertEqual(rows["member-sandbox"]["status"], "fail")
        self.assertIn("codex", rows["member-sandbox"]["detail"])
        self.assertEqual(rows["member-sandbox-nested"]["status"], "warn")
        self.assertIn("codex: inner bwrap exited 1", rows["member-sandbox-nested"]["detail"])
        self.assertEqual(self.isolation, [("claude-code", "strong"), ("codex", "none")])
        rows = self.checks(per_call=(False, "no per-call sandbox"))
        self.assertEqual(rows["member-sandbox"]["status"], "fail")
        self.assertIn("claude-code", rows["member-sandbox"]["detail"])
        self.assertEqual(self.isolation, [("claude-code", "none"), ("codex", "strong")])

    def managed(self, files, runtimes=("claude-code",), sources=None, accept=None, repo=True, **probes):
        """The rows with the settings places of the definition below a scratch directory: files {name below it: text}. repo/ there is the project's repository."""
        import provider as P
        etc = os.path.join(self.t, "etc")
        shutil.rmtree(etc, ignore_errors=True)
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(etc, name)), exist_ok=True)
            with open(os.path.join(etc, name), "w") as f:
                f.write(text)
        doc = P.definition("claude-code", "local")
        doc["barrier"]["hook_settings"]["sources"] = {"managed": sources or [
            {"os": sys.platform, "path": etc + "/m.json"}, {"os": sys.platform, "dir": etc + "/m.d"}, {"os": "other", "path": etc + "/other.json"},
            {"path": "~/none/remote.json", "home_env": "SCRATCH_HOME", "layout": "undocumented"}],
            "own": [{"path": etc + "/user.json"}, *(s for s in doc["barrier"]["hook_settings"]["sources"]["own"] if "project" in s)]}
        if repo:
            os.makedirs(etc + "/repo", exist_ok=True)
        real = P.definition
        models = {"provider": {"local": runtimes[0]}, "extra_runtimes": {"local": list(runtimes[1:])}}
        if accept:
            models["accept_no_sandbox"] = {"local": accept}
        self.project(models=models, repo={"path": etc + "/repo"})
        with (mock.patch.object(P, "definition", side_effect=lambda n, *a, **k: copy.deepcopy(doc) if n == "claude-code" else real(n, *a, **k)),
              mock.patch.object(D, "hook_settings", self.SOURCES)):
            return self.checks(**probes)

    def test_managed_hooks_only_warns_and_no_row_says_strong(self):
        on = '{"allowManagedHooksOnly": true}'
        for files, where in (({"m.json": on}, "m.json"), ({"m.json": "{}", "m.d/10-x.json": on}, "10-x.json"), ({"m.json": "{nope", "m.d/a.json": on}, "a.json")):
            rows = self.managed(files)
            row = rows["managed-hooks"]
            self.assertEqual(row["status"], "warn", row)
            self.assertIn(where, row["detail"])
            self.assertIn("the hook in a member's own file does not run", row["detail"])
            fix = "\n".join(row["fix"])
            for words in ("agent_type", "`qargi __guard --managed`", "CLAUDE_PROJECT_DIR"):
                self.assertIn(words, fix)
            self.assertEqual((self.isolation, self.read_only), ([("claude-code", "unknown")], {"claude-code": "unknown"}))
            self.assertEqual(rows["member-sandbox"]["status"], "warn")
            self.assertNotIn("strong", rows["member-sandbox"]["detail"])
            self.assertIn("does not run", rows["member-sandbox"]["detail"])

    def test_managed_settings_that_cannot_be_read_are_unknown(self):
        import provider as P
        off = '{"allowManagedHooksOnly": false}'
        for files in ({"m.json": "{nope"}, {"m.json": "[]"}, {"m.json": '{"allowManagedHooksOnly": "yes"}'}, {"m.json": '{"allowManagedHooksOnly": 1}'},
                      {"m.json": off, "m.d/b.json": "x"}, {"m.d": off}, {"m.json/x": off}):
            rows = self.managed(files)
            self.assertEqual(rows["managed-hooks"]["status"], "unknown", (files, rows["managed-hooks"]))
            self.assertEqual(rows["member-sandbox"]["status"], "unknown")
            self.assertEqual(self.isolation, [("claude-code", "unknown")])
        os.makedirs(self.t + "/gone", exist_ok=True)
        if not os.path.lexists(self.t + "/gone/l.json"):
            os.symlink(self.t + "/nothing", self.t + "/gone/l.json")
        for sources, words in (([{"path": self.t + "/gone/l.json"}], "cannot be read"), ([{"unseen": "a device profile"}], "a device profile is not looked at"),
                               ([{"os": sys.platform}], "cannot be used")):
            row = self.managed({}, sources=sources)["managed-hooks"]
            self.assertEqual(row["status"], "unknown", row)
            self.assertIn(words, row["detail"])
        doc = P.definition("claude-code", "local")
        del doc["barrier"]["hook_settings"]
        with mock.patch.object(P, "definition", return_value=doc):
            self.assertEqual(D.managed_hooks("claude-code")["status"], "unknown")

    def test_the_other_settings_that_keep_a_members_hook_from_running_warn(self):
        for files, words in (({"user.json": '{"disableAllHooks": true}'}, "disableAllHooks in %s/etc/user.json lets only managed hooks run" % self.t),
                             ({"repo/.claude/settings.json": '{"disableAllHooks": true}'}, "repo/.claude/settings.json"),
                             ({"repo/.claude/settings.local.json": '{"disableAllHooks": true}'}, "repo/.claude/settings.local.json"),
                             ({"user.json": '{"disableAllHooks": true}', "repo/.claude/settings.json": '{"disableAllHooks": false}'}, "repo/.claude/settings.json says false; which one wins"),
                             ({"m.json": '{"strictPluginOnlyCustomization": true}'}, "strictPluginOnlyCustomization in "),
                             ({"m.json": '{"strictPluginOnlyCustomization": ["skills", "hooks"]}'}, "strictPluginOnlyCustomization in "),
                             ({"m.json": '{"strictPluginOnlyCustomization": "yes"}'}, "strictPluginOnlyCustomization in ")):
            rows = self.managed(files)
            self.assertEqual((rows["managed-hooks"]["status"], self.isolation), ("warn", [("claude-code", "unknown")]), files)
            self.assertIn(words, rows["managed-hooks"]["detail"])
            self.assertIn("qargi __guard --managed", "\n".join(rows["managed-hooks"]["fix"]))
            self.assertNotIn("strong", rows["member-sandbox"]["detail"])
        row = self.managed({"m.json": '{"disableAllHooks": true}'})["managed-hooks"]
        self.assertEqual(row["status"], "warn")
        self.assertIn("stops every hook, those of managed settings too", row["detail"])
        self.assertNotIn("__guard", "\n".join(row["fix"]))

    def test_settings_of_the_wrong_kind_or_place_and_a_moved_policy(self):
        for files in ({"m.json": '{"strictPluginOnlyCustomization": ["skills"]}'}, {"user.json": '{"allowManagedHooksOnly": true, "strictPluginOnlyCustomization": true}'}):
            row = self.managed(files)["managed-hooks"]
            self.assertEqual(row["status"], "ok", row)
            self.assertIn(".claude/settings.local.json in the repository of app", row["detail"])
            self.assertIn("Not seen from here: a start with --settings", row["detail"])
        for files in ({"user.json": "{nope"}, {"user.json": '{"disableAllHooks": "true"}'}, {"repo/.claude/settings.json": "[]"}):
            self.assertEqual(self.managed(files)["managed-hooks"]["status"], "unknown", files)
        self.assertIn("disableAllHooks is neither true nor false", self.managed({"user.json": '{"disableAllHooks": "true"}'})["managed-hooks"]["detail"])
        row = self.managed({}, repo=False)["managed-hooks"]
        self.assertEqual(row["status"], "unknown")
        self.assertIn("the repository of project app (repo.path) cannot be looked at", row["detail"])
        for name in ("CLAUDE_CODE_MANAGED_SETTINGS_PATH", "CLAUDE_CODE_SAFE_MODE", "CLAUDE_CODE_SIMPLE"):
            with mock.patch.dict(os.environ, {name: "/x"}):
                rows = self.managed({})
            self.assertEqual((rows["managed-hooks"]["status"], self.isolation), ("unknown", [("claude-code", "unknown")]))
            self.assertIn(name + " is set", rows["managed-hooks"]["detail"])

    def test_without_a_project_the_repositories_of_all_are_looked_at(self):
        self.managed({"repo/.claude/settings.json": '{"disableAllHooks": true}'})
        with open(os.path.join(os.environ["QARGI_CONF"], "projects", "other.json"), "w") as f:
            json.dump({"repo": {"path": self.t + "/none"}}, f)
        with open(os.path.join(os.environ["QARGI_CONF"], "projects", "odd.json"), "w") as f:
            json.dump({"repo": {"path": self.t + "/etc/repo/.claude/settings.json"}}, f)
        problems, absent = [], []
        self.assertEqual(D.project_repos(None, problems, absent), {"app": self.t + "/etc/repo"})
        self.assertEqual((problems, absent), (["the repository of project odd (repo.path) cannot be looked at"], ["other"]))
        problems, absent = [], []
        self.assertEqual(D.project_repos("other", problems, absent), {})
        self.assertEqual((problems, absent), (["the repository of project other (repo.path) cannot be looked at"], []))
        with mock.patch.object(D, "hook_settings", return_value=(["/x"], [], [], ["other"])):
            row = D.managed_hooks("claude-code")
        self.assertEqual(row["status"], "ok")
        self.assertIn("no repository is there for other", row["detail"])

    def test_the_settings_of_the_worktrees_count(self):
        repo, tree = self.t + "/etc/repo", self.t + "/tree"
        self.managed({"repo/x": ""})
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        for args in (("init", "-q"), ("commit", "-q", "--allow-empty", "-m", "x"), ("worktree", "add", "-q", tree)):
            subprocess.run(["git", "-C", repo, *args], check=True, env=env)
        problems = []
        self.assertEqual([os.path.realpath(t) for t in D.worktrees("app", repo, problems)], [os.path.realpath(tree)])
        os.makedirs(tree + "/.claude")
        with open(tree + "/.claude/settings.local.json", "w") as f:
            f.write('{"disableAllHooks": true}')
        spec = {"keys": [{"key": "/disableAllHooks", "in": "own"}], "sources": {"own": [{"project": ".claude/settings.local.json"}]}}
        self.project(models={"provider": {"local": "claude-code"}}, repo={"path": repo})
        looked, values, problems, _ = self.SOURCES(spec, "app")
        self.assertEqual(([(os.path.realpath(p), on) for p, _, on in values], problems), ([(os.path.realpath(tree) + "/.claude/settings.local.json", True)], []))
        self.assertIn("app and its worktrees (directories: 1)", looked[0])
        shutil.rmtree(repo + "/.git")
        with open(repo + "/.git", "w") as f:
            f.write("gitdir: /nowhere\n")
        self.assertEqual(D.worktrees("app", repo, problems), [])
        self.assertEqual(problems, ["the worktrees of project app cannot be listed"])

    def test_the_worktrees_are_found_from_any_kind_of_repository(self):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")
        repo, tree, bare, other = (os.path.realpath(self.t) + n for n in ("/r", "/tree", "/b.git", "/shut/other"))

        def git(where, *args):
            subprocess.run(["git", "-C", where, *args], check=True, env=env, capture_output=True)

        def found(path):
            problems = []
            return D.worktrees("app", path, problems), problems

        os.makedirs(repo + "/sub")
        os.makedirs(repo + "x")
        self.assertEqual(found(repo + "x"), ([], []))
        git(repo, "init", "-q")
        open(repo + "/sub/x", "w").close()
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "x")
        git(repo, "worktree", "add", "-q", tree)
        self.assertEqual(found(repo + "/sub"), ([repo, tree, tree + "/sub"], []))
        self.assertEqual(found(tree), ([repo], []))
        git(repo, "clone", "-q", "--bare", repo, bare)
        git(bare, "worktree", "add", "-q", "-b", "o", other)
        self.assertEqual(found(bare), ([other], []))
        with mock.patch.dict(os.environ, GIT_DIR=bare, GIT_WORK_TREE=other):
            self.assertEqual(found(repo), ([tree], []))
        away, linked, cored, there = (os.path.realpath(self.t) + n for n in ("/away", "/linked", "/cored", "/there"))
        git(self.t, "clone", "-q", "--separate-git-dir", away + ".git", repo, away)
        git(away, "worktree", "add", "-q", "-b", "l", linked)
        self.assertEqual(found(away), ([linked], []))
        self.assertEqual(found(away + "/sub"), ([away, linked, linked + "/sub"], []))
        trees, problems = found(linked)                                  # nothing in the repository names away
        self.assertEqual((trees, len(problems)), ([away + ".git"], 1))
        self.assertIn("the main work tree of project app cannot be found", problems[0])
        store, named = (os.path.realpath(self.t) + n for n in ("/store", "/named"))
        os.makedirs(store)
        git(self.t, "clone", "-q", "--separate-git-dir", store + "/.git", repo, named)
        trees, problems = found(named + "/sub")
        self.assertIn(named, trees)
        self.assertEqual(problems, [])
        self.assertNotIn(named, found(named)[0])                         # the directory itself is looked at by the caller
        git(self.t, "clone", "-q", repo, cored)
        os.makedirs(there)
        git(cored, "config", "core.worktree", there)
        self.assertEqual(found(cored), ([there], []))
        os.rename(tree, tree + "2")                                      # git still names the old place
        trees, problems = found(repo)
        self.assertEqual((trees, len(problems)), ([], 1))
        self.assertIn("cannot be looked at (git worktree prune", problems[0])
        if os.geteuid():
            os.chmod(os.path.dirname(other), 0)
            self.addCleanup(os.chmod, os.path.dirname(other), 0o700)
            self.assertEqual((found(bare)[0], len(found(bare)[1])), ([], 1))
            self.assertFalse(D.not_there(other))
        self.assertTrue(D.not_there(self.t + "/none/x"))

    def test_a_settings_file_of_undocumented_layout_counts_only_when_it_says_true(self):
        for text, status in (("{}", "unknown"), ('{"allowManagedHooksOnly": false}', "unknown"), ('{"allowManagedHooksOnly": true}', "warn")):
            with mock.patch.dict(os.environ, SCRATCH_HOME=os.path.join(self.t, "etc")):
                row = self.managed({"remote.json": text})["managed-hooks"]
            self.assertEqual(row["status"], status, row)

    def test_managed_settings_without_the_key_leave_the_rows_as_they_are(self):
        for files in ({}, {"m.json": "{}"}, {"m.json": '{"allowManagedHooksOnly": false}', "m.d/x.json": "{}", "m.d/.h.json": "x", "m.d/note.txt": "x", "other.json": "x"}):
            rows = self.managed(files)
            self.assertEqual(rows["managed-hooks"]["status"], "ok", rows["managed-hooks"])
            self.assertIn("m.json", rows["managed-hooks"]["detail"])
            self.assertEqual((rows["member-sandbox"]["status"], self.isolation), ("ok", [("claude-code", "strong")]))

    def test_managed_hooks_only_leaves_a_command_runtime_and_a_failed_probe_alone(self):
        on = {"m.json": '{"allowManagedHooksOnly": true}'}
        rows = self.managed(on, runtimes=("claude-code", "codex"))
        self.assertEqual(self.isolation, [("claude-code", "unknown"), ("codex", "strong")])
        self.assertEqual(rows["member-sandbox"]["status"], "warn")
        rows = self.managed(on, per_call=(False, "no bwrap"))
        self.assertEqual((rows["member-sandbox"]["status"], self.isolation), ("fail", [("claude-code", "none")]))
        rows = self.managed(on, accept={"claude-code": self.ACCEPT})
        self.assertEqual((self.isolation, self.read_only), ([("claude-code", "weak")], {"claude-code": "unknown"}))
        self.assertIn("weak for write runs, unknown for read-only runs", rows["member-sandbox"]["detail"])
        self.assertEqual(rows["member-sandbox"]["status"], "warn")
        self.project(models={"provider": {"local": "codex"}})
        self.assertNotIn("managed-hooks", self.checks())

    def test_a_runtime_that_names_no_agent_is_warned_of(self):
        import provider as P
        self.assertNotIn("member-runs", self.managed({}))
        real = P.definition

        def without(*a, **k):
            doc = copy.deepcopy(real(*a, **k))
            (doc["barrier"].get("hook") or {}).pop("agent_pointer", None)
            return doc
        with mock.patch.object(P, "definition", side_effect=without):
            row = D.member_runs("claude-code")
            self.assertIsNone(D.member_runs("codex"), "a command runtime has a run of its own")
        self.assertEqual(row["status"], "warn")
        self.assertIn("two members of one role are not kept apart", row["detail"])
        self.assertIn("every call of its members is refused (member-agent-id)", row["detail"])

    def test_command_only_requires_its_process_view_even_without_nesting(self):
        import provider as P
        models = {"provider": {"local": "codex"}}
        self.project(models=models)
        rows = self.checks(per_call=(False, "per-call unavailable"))
        self.assertEqual(rows["member-sandbox"]["status"], "ok")
        self.assertIn("process", rows["member-sandbox"]["detail"])
        self.assertEqual(rows["member-sandbox-leaks"]["status"], "unknown")
        self.assertEqual(self.isolation, [("codex", "strong")])
        doc = P.definition("codex", "local")
        sandbox = doc["dispatch"]["sandbox"]
        sandbox["userns"] = "disabled"
        with mock.patch.object(P, "definition", return_value=doc):
            failure = (False, "process unavailable")
            rows = self.checks(process=failure)
            self.assertEqual(self.process, mock.call("process", sandbox, nested=False))
            self.assertEqual(rows["member-sandbox"]["status"], "fail")
            self.assertIn(failure[1], rows["member-sandbox"]["detail"])
            self.assertEqual(rows["member-sandbox-nested"]["status"], "ok")
            self.assertEqual(self.isolation, [("codex", "none")])
            models["accept_no_sandbox"] = {"local": {"codex": self.ACCEPT}}
            self.project(models=models)
            row = self.checks(process=failure)["member-sandbox"]
            self.assertEqual(row["status"], "expected")
            self.assertIn("write runs only", row["detail"])
            self.assertEqual(self.isolation, [("codex", "weak")])
            self.assertEqual(P.sandbox_level("app", "codex", False, cls="read-only"), "none")
            self.assertEqual(self.checks(process=(True, ""))["member-sandbox"]["status"], "ok")

    def test_successful_probes_cannot_supply_a_missing_shape_or_hook(self):
        import provider as P
        for runtime, key in (("codex", "dispatch.sandbox"), ("claude-code", "hook")):
            with self.subTest(runtime):
                self.project(models={"provider": {"local": runtime}})
                doc = P.definition(runtime, "local")
                if runtime == "codex":
                    del doc["dispatch"]["sandbox"]
                else:
                    del doc["barrier"]["hook"]
                with mock.patch.object(P, "definition", return_value=doc):
                    row = self.checks()["member-sandbox"]
                self.assertEqual(row["status"], "fail")
                self.assertIn(runtime, row["detail"])
                self.assertIn(key, row["detail"])
                self.assertEqual(self.isolation, [(runtime, "none")])

    def test_disabled_namespaces_keep_the_setting_and_fail_by_default(self):
        self.project()
        with (mock.patch.object(MS.gate, "probe_namespaces", return_value=(False, "operation not permitted")),
              mock.patch.object(MS.gate, "restriction_hints", return_value=["user namespaces are off (user.max_user_namespaces = 0)"])):
            failure = MS.probe("per_call")
        rows = self.checks(per_call=failure, nested=(False, "unavailable"))
        self.assertEqual(rows["member-sandbox"]["status"], "fail")
        self.assertIn("user namespaces disabled", rows["member-sandbox"]["detail"])
        self.assertIn("user.max_user_namespaces = 0", rows["member-sandbox"]["detail"])
        self.assertEqual(rows["member-sandbox-nested"]["status"], "unknown")
        self.assertEqual(rows["member-sandbox-leaks"]["status"], "unknown")
        self.assertEqual(self.isolation, [("claude-code", "none")])

    def test_acceptance_is_per_runtime_for_writes_only(self):
        accepted = {"claude-code": self.ACCEPT}
        models = {"provider": {"local": "claude-code"}, "accept_no_sandbox": {"local": accepted}}
        self.project(models=models)
        failure = (False, "no bwrap")
        row = self.checks(per_call=failure, nested=failure)["member-sandbox"]
        self.assertEqual(row["status"], "expected")
        self.assertIn("write runs only", row["detail"])
        self.assertIn("claude-code by owner at 2026-12-15T12:00:00Z", row["detail"])
        self.assertNotIn(self.ACCEPT["reason"], row["detail"])
        self.assertEqual(self.isolation, [("claude-code", "weak")])
        models["extra_runtimes"] = {"local": ["codex"]}
        self.project(models=models)
        row = self.checks(per_call=failure)["member-sandbox"]
        self.assertEqual(row["status"], "expected")
        self.assertEqual(self.isolation, [("claude-code", "weak"), ("codex", "strong")])
        row = self.checks(nested=failure, outer=failure)["member-sandbox"]
        self.assertEqual(row["status"], "fail")
        self.assertEqual(self.isolation, [("claude-code", "weak"), ("codex", "none")])
        self.assertEqual(self.read_only, {"claude-code": "strong", "codex": "none"})
        row = self.checks(per_call=failure, nested=failure, outer=failure)["member-sandbox"]
        self.assertEqual(row["status"], "fail")
        self.assertIn("codex", row["detail"])
        self.assertEqual(self.isolation, [("claude-code", "weak"), ("codex", "none")])
        accepted["codex"] = self.ACCEPT
        self.project(models=models)
        self.assertEqual(self.checks(per_call=failure, nested=failure, outer=failure)["member-sandbox"]["status"], "expected")
        self.assertEqual(self.checks(nested=failure, outer=(True, ""))["member-sandbox"]["status"], "expected")
        self.assertEqual(self.isolation, [("claude-code", "weak"), ("codex", "strong")])
        accepted["codex"] = dict(self.ACCEPT, at="invalid")
        self.project(models=models)
        self.assertEqual(self.checks(per_call=failure, nested=failure, outer=failure)["member-sandbox"]["status"], "fail")

    def test_an_in_session_exception_shows_both_levels_and_the_true_reason(self):
        import provider as P
        models = {"provider": {"local": "claude-code"}, "accept_no_sandbox": {"local": {"claude-code": self.ACCEPT}}}
        self.project(models=models)
        row = self.checks()["member-sandbox"]
        self.assertEqual(row["status"], "expected")
        accepted = "Accepted for write runs only on claude-code by owner at 2026-12-15T12:00:00Z"
        self.assertEqual(row["detail"], "claude-code: weak for write runs, strong for read-only runs "
                         "(the exception lets write runs work outside the per-call sandbox). " + accepted)
        self.assertEqual(self.read_only, {"claude-code": "strong"})
        row = self.checks(per_call=(False, "no bwrap"))["member-sandbox"]
        self.assertEqual(row["detail"], "claude-code: weak for write runs, none for read-only runs (per-call sandbox: no bwrap). " + accepted)
        doc = P.definition("claude-code", "local")
        del doc["barrier"]["hook"]
        with mock.patch.object(P, "definition", return_value=doc):
            row = self.checks()["member-sandbox"]
        self.assertEqual(row["detail"], "claude-code: weak for write runs, none for read-only runs "
                         "(invalid per-call dispatch or guard hook). " + accepted)
        # The owner can withdraw the exception between the two reads.
        with mock.patch.object(P, "sandbox_acceptance", side_effect=[self.ACCEPT, None]):
            self.assertEqual(self.checks()["member-sandbox"]["status"], "ok")
        self.assertEqual(self.isolation, [("claude-code", "strong")])
        with mock.patch.object(P, "sandbox_acceptance", side_effect=[self.ACCEPT, None]):
            self.assertEqual(self.checks(per_call=(False, "no bwrap"))["member-sandbox"]["status"], "fail")
        for record in ({"by": "owner"}, dict(self.ACCEPT, at="invalid")):
            models["accept_no_sandbox"] = {"local": {"claude-code": record}}
            self.project(models=models)
            self.assertEqual(self.checks()["member-sandbox"]["status"], "ok")
            self.assertEqual(self.isolation, [("claude-code", "strong")])
            self.assertEqual(self.checks(per_call=(False, "no bwrap"))["member-sandbox"]["status"], "fail")

    def test_unresolved_runtime_cannot_pass_on_the_host_probe(self):
        for name in ("missingruntime", "claude-platform", 42):
            with self.subTest(name=name):
                self.project(models={"provider": {"local": name}})
                rows = self.checks()
                self.assertEqual(rows["member-sandbox"]["status"], "fail")
                self.assertIn("cannot resolve local runtimes", rows["member-sandbox"]["detail"])
                if isinstance(name, str):
                    self.assertIn(name, rows["member-sandbox"]["detail"])
                self.assertEqual(rows["member-sandbox-leaks"]["status"], "ok")
                self.assertEqual(self.isolation, [])

    def test_invalid_provider_cannot_pass_as_cloud_only(self):
        import provider as P
        with open(os.path.join(self.t, "broken.json"), "w") as f:
            json.dump(dict(P.definition("claude-code"), provider="broken", schema=1), f)
        with mock.patch.object(P, "PROVIDERS", self.t):
            for selection in ("broken", {"cloud": "broken"}, {}, ""):
                with self.subTest(selection=selection):
                    self.project(models={"provider": selection})
                    row = self.checks()["member-sandbox"]
                    self.assertEqual(row["status"], "fail")
                    self.assertIn("cannot resolve local runtimes", row["detail"])

    def test_cloud_only_family_must_have_no_ambiguous_local_choice(self):
        import provider as P
        cloud, local = P.definition("claude-platform"), P.definition("claude-code")
        with open(os.path.join(self.t, "hosted.json"), "w") as f:
            json.dump(dict(cloud, provider="hosted", family="family"), f)
        self.project(models={"provider": "family"})
        with mock.patch.object(P, "PROVIDERS", self.t):
            self.assertEqual(self.checks()["member-sandbox"]["status"], "ok")
            self.assertEqual(self.isolation, [])
            with open(os.path.join(self.t, "family.json"), "w") as f:
                json.dump(dict(local, provider="family", schema=1), f)
            self.assertEqual(self.checks()["member-sandbox"]["status"], "fail")
            for name in ("first", "second"):
                with open(os.path.join(self.t, name + ".json"), "w") as f:
                    json.dump(dict(local, provider=name, family="family"), f)
            self.assertEqual(self.checks()["member-sandbox"]["status"], "fail")

    def test_cloud_only_project_still_reports_the_host_probe(self):
        for selection in ("claude-platform", {"cloud": "claude-platform"}, {"cloud": "claude"}):
            self.project(models={"provider": selection})
            self.assertEqual(self.checks()["member-sandbox"]["status"], "ok")
            self.assertEqual(self.checks(per_call=(False, "no bwrap"))["member-sandbox"]["status"], "warn")
            self.assertEqual(self.isolation, [])
        self.project(models={"provider": "claude-platform", "extra_runtimes": {"local": ["codex"]}})
        self.assertEqual(self.checks()["member-sandbox"]["status"], "fail")

    def test_unreadable_answers_cannot_pass_on_the_host_probe(self):
        self.project()
        with open(os.path.join(os.environ["QARGI_CONF"], "projects", "app.json"), "w") as f:
            f.write("{")
        self.assertEqual(self.checks()["member-sandbox"]["status"], "fail")

    def test_no_project_warns_only_for_per_call_failure(self):
        rows = self.checks(None, per_call=(False, "no bwrap"), nested=(False, "cannot nest"))
        self.assertEqual(rows["member-sandbox"]["status"], "warn")
        self.assertIn("no bwrap", rows["member-sandbox"]["detail"])
        self.assertEqual(rows["member-sandbox-nested"]["status"], "unknown")
        self.assertEqual(self.isolation, [])
        self.assertEqual(self.process, mock.call("process", nested=True))

    def test_project_exit_and_strict_with_an_unavailable_sandbox(self):
        import contextlib, io
        self.project()
        # Isolate strict mode from other host warnings in a user namespace.
        with (mock.patch.dict(os.environ, self.env), mock.patch.object(MS, "probe", return_value=(False, "no bwrap")),
              mock.patch.object(D, "check_sandbox", return_value=[D.check("sandbox", "expected", "fixture")]),
              mock.patch.object(D, "check_owner_sk", return_value=D.check("owner-sk", "ok", "fixture")),
              contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(D.main([]), 0)
            self.assertEqual(D.main(["--strict"]), 1)
            self.assertEqual(D.main(["app"]), 1)
            self.project(models={"provider": {"local": "claude-code"}, "accept_no_sandbox": {"local": {"claude-code": self.ACCEPT}}})
            self.assertEqual(D.main(["app", "--strict"]), 0)

    def test_a_lead_runtime_name_does_not_establish_the_session_mode(self):
        for runtime in ("", "claude-code", "codex"):
            with mock.patch.dict(os.environ, QARGI_LEAD_RUNTIME=runtime):
                row = self.checks(None)["lead-sandbox"]
                self.assertEqual(row["status"], "unknown")
                self.assertTrue(row["detail"].startswith("not checked: "))
                self.assertIn("sandbox mode", row["detail"])

    def test_leak_ids_only_and_failure_even_without_strict(self):
        import contextlib, io
        ids = "agent-sockets, owner-keys, state"
        with (mock.patch.dict(os.environ, self.env), mock.patch.object(MS, "probe", return_value=(True, "")),
              mock.patch.object(MS, "leak_check", return_value=(False, ids)), contextlib.redirect_stdout(io.StringIO()) as output):
            self.assertEqual(D.main(["--json"]), 1)
        doc = json.loads(output.getvalue())
        self.assertEqual(doc["failures"], 1)
        row = next(c for c in doc["checks"] if c["name"] == "member-sandbox-leaks")
        self.assertEqual(row, {"name": "member-sandbox-leaks", "status": "fail", "detail": ids, "fix": []})
        self.assertEqual(D.render([row]), "fail  member-sandbox-leaks: " + ids)

    CHECKOUTS = "member-sandbox-checkouts"

    def checkout_row(self, *args):
        """The row, or None. With arguments the command runs twice, and its text and JSON outputs must agree."""
        if not args:
            return next(iter(D.member_checkouts()), None)
        rc, out, err = self.doctor(*args)
        self.assertIn(rc, (0, 1), err)
        text = self.lines(out).get(self.CHECKOUTS)
        doc = json.loads(self.doctor(*args, "--json")[1])
        rows = [c for c in doc["checks"] if c["name"] == self.CHECKOUTS]
        self.assertEqual(len(rows), int(text is not None), out)
        if not rows:
            return None
        self.assertEqual(text, (rows[0]["status"], D.render(rows)))
        if rows[0]["status"] == "fail":
            self.assertEqual((rc, doc["exit"]), (1, 1))
        return rows[0]

    def test_a_checkout_that_stops_every_member_names_the_project_and_the_setting(self):
        closed = os.path.join(self.t, "closed")
        os.mkdir(closed, 0)
        self.addCleanup(lambda: os.path.isdir(closed) and os.chmod(closed, 0o700))
        bad = [("/etc/passwd", "is not a directory"), ("/etc/passwd/below", "cannot be resolved (ENOTDIR)")]
        if os.getuid():  # root enters every directory
            bad.append((closed + "/below", "cannot be resolved (EACCES)"))
        for path, problem in bad:
            for group, key in (("repo", "path"), ("worktrees", "root")):
                with self.subTest(path=path, group=group):
                    self.project(**{group: {key: path}})
                    row = self.checkout_row()
                    self.assertIsNotNone(row)
                    self.assertEqual(row["status"], "fail")
                    self.assertTrue(row["detail"].startswith("project app: %s.%s %s. No member of any project" % (group, key, problem)), row)
                    reach = "make the path reachable again, or " if problem.startswith("cannot be resolved") else ""
                    self.assertTrue(row["fix"][0].startswith("fix: %sqargi project set app %s.%s DIR" % (reach, group, key)), row)
                    self.assertNotIn(path, json.dumps(row))
        self.assertEqual(self.checkout_row("app"), row)

    def test_a_covered_absent_or_healthy_checkout_adds_no_row(self):
        covered = os.path.join(os.environ["HOME"], "covered-checkout")
        script(covered, "")
        self.addCleanup(os.remove, covered)
        for path in ("", covered, self.t, self.t + "/absent"):
            with self.subTest(path=path):
                self.project(repo={"path": path}, worktrees={"root": path})
                self.assertIsNone(self.checkout_row())
        self.project(repo={"path": self.t}, worktrees={"root": covered})
        self.assertIsNone(self.checkout_row("app"))
        self.project(repo={"path": "/etc/passwd"}, worktrees={"root": covered})
        row = self.checkout_row()  # the same check does report the one that no mask covers
        self.assertIsNotNone(row)
        self.assertNotIn("worktrees.root", json.dumps(row))

    def test_a_run_whose_repository_stops_it_is_named_by_its_id(self):
        run, tmp, state = (os.path.join(self.t, n) for n in ("qargi.abcdef", "tmp", "state"))
        for d in (run, tmp, state):
            os.mkdir(d)
        self.env["QARGI_STATE"] = state
        self.enterContext(mock.patch.dict(os.environ, QARGI_STATE=state))
        self.project()
        for repo, problem in (("/etc/passwd", "is not a directory"), ("/etc/passwd/below", "cannot be resolved (ENOTDIR)"), (self.t, None)):
            with self.subTest(repo=repo):
                with open(os.path.join(state, "local-runs.jsonl"), "w") as f:
                    f.write(json.dumps({"run": run, "tmpdir": tmp, "project": "app", "class": "write", "repo": repo}) + "\n")
                row = self.checkout_row()
                self.assertEqual(self.checkout_row("app"), row)
                if problem is None:
                    self.assertIsNone(row)
                    continue
                self.assertIsNotNone(row)
                self.assertEqual((row["status"], row["detail"]),
                                 ("fail", "run qargi.abcdef: its registered repository %s. The sandbox of this run cannot be set up" % problem))
                self.assertNotIn(self.t, json.dumps(row))
                self.assertNotIn(repo, json.dumps(row))

    def test_an_answer_setup_refuses_names_the_project_and_the_setting(self):
        for path, problem in (("relative", "is not an absolute path"), ("/", "is the filesystem root")):
            for group, key in (("repo", "path"), ("worktrees", "root")):
                with self.subTest(path=path, group=group):
                    self.project(**{group: {key: path}})
                    row = self.checkout_row("app")
                    self.assertIsNotNone(row)
                    self.assertEqual(row["status"], "fail")
                    self.assertTrue(row["detail"].startswith("project app: %s.%s %s. No member of any project" % (group, key, problem)), row)
                    self.assertEqual(row["fix"][0].split(" DIR")[0], "fix: qargi project set app %s.%s" % (group, key))
                    self.assertNotIn('"%s"' % path, json.dumps(row))
        self.project(repo={"path": "relative"}, worktrees={"root": "/etc/passwd"})
        row = self.checkout_row()  # the one that setup refuses first does not hide the other
        self.assertTrue(row["detail"].startswith("project app: repo.path is not an absolute path; project app: worktrees.root is not a directory. "), row)

    def test_the_fix_for_a_path_that_cannot_be_resolved_offers_to_make_it_reachable(self):
        unset = " (or, for the default place, qargi project unset app worktrees.root)"
        self.project(repo={"path": "/etc/passwd/below"}, worktrees={"root": "/etc/passwd"})
        self.assertEqual(self.checkout_row()["fix"], ["fix: make the path reachable again, or qargi project set app repo.path DIR",
                                                       "fix: qargi project set app worktrees.root DIR" + unset])
        self.project(worktrees={"root": "/etc/passwd/below"})
        self.assertEqual(self.checkout_row()["fix"], ["fix: make the path reachable again, or qargi project set app worktrees.root DIR" + unset])

    def test_the_fix_for_a_run_repository_fits_what_is_wrong_with_it(self):
        run, tmp, state = (os.path.join(self.t, n) for n in ("qargi.abcdef", "tmp", "state"))
        for d in (run, tmp, state):
            os.mkdir(d)
        self.env["QARGI_STATE"] = state
        self.enterContext(mock.patch.dict(os.environ, QARGI_STATE=state))
        self.project()
        tail = " again at the path the run was prepared from, or prepare a new run"
        for repo, fix in (("/etc/passwd", "fix: make the repository a directory" + tail), ("/etc/passwd/below", "fix: make the repository reachable" + tail)):
            with self.subTest(repo=repo):
                with open(os.path.join(state, "local-runs.jsonl"), "w") as f:
                    f.write(json.dumps({"run": run, "tmpdir": tmp, "project": "app", "class": "write", "repo": repo}) + "\n")
                self.assertEqual(self.checkout_row()["fix"], [fix])

    def test_checkouts_that_cannot_be_read_are_unknown(self):
        self.project(repo={"path": ["not", "a", "string"]}, worktrees="not a section")
        row = self.checkout_row("app")
        self.assertIsNotNone(row)
        self.assertEqual((row["status"], row["detail"]), ("unknown", "not checked: invalid checkout settings"))
        with open(os.path.join(os.environ["QARGI_CONF"], "projects", "app.json"), "w") as f:
            f.write("{")
        row = self.checkout_row()
        self.assertEqual((row["status"], row["detail"]),
                         ("unknown", "not checked: cannot read the project answers or the run registry (JSONDecodeError)"))

    def test_make_doctor_probes_the_member_beside_the_gate(self):
        fake = script(os.path.join(self.fakes, "bwrap-fails"), FAILING_BWRAP)
        r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, QARGI_BWRAP=fake))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"expected: bwrap cannot make the step sandbox.*\nexpected: member-sandbox: bwrap: setting up uid map: Permission denied")


class VerifyEnvironment(Base):
    """The answer verify.environment: off, or on with what the cpu part needs of the host (systemd-run, 254 or newer), and whether the answers
    still hold the declaration qargi last accepted. systemd-run is a fake that records its argv; nothing is ever run through it but --version."""

    def setUp(self):
        super().setUp()
        self.state = os.environ["QARGI_STATE"]
        os.makedirs(self.state, exist_ok=True)
        self.addCleanup(self.forget)
        self.forget()

    def forget(self):
        for n in ("verify-env.json", "verify-env.json.lock"):
            if os.path.exists(os.path.join(self.state, n)):
                os.remove(os.path.join(self.state, n))

    def declare(self, decl, accepted=True):
        """The project's answers carry DECL; with accepted the state holds it as the declaration qargi last accepted."""
        self.project(verify={"environment": decl})
        if accepted:
            import suite_env as SE
            SE.approved_set("app", decl, "test", state=self.state)

    def path(self, with_systemd=True):
        if with_systemd:
            return self.env["PATH"]
        return self.fakes + os.pathsep + self.farm({"systemd-run"})

    def check(self, version="255", with_systemd=True):
        rc, out, err = self.doctor("app", FAKE_SYSTEMD=version, PATH=self.path(with_systemd))
        self.assertEqual(rc, 0, out + err)
        return self.lines(out)["verify-environment"]

    def asked(self):
        with open(self.log) as f:
            return [line for line in f.read().splitlines() if line.startswith("systemd-run")]

    def test_no_project_is_unknown(self):
        status, text = self.lines(self.doctor()[1])["verify-environment"]
        self.assertEqual(status, "unknown", text)

    def test_a_project_that_does_not_declare_it_is_off_and_systemd_run_is_not_asked(self):
        self.project()
        status, text = self.check()
        self.assertEqual(status, "ok", text)
        self.assertIn("verify-environment: off for project app", text)
        self.assertEqual(self.asked(), [])

    def test_null_is_off_too(self):
        self.declare(None)
        self.assertIn("off for project app", self.check()[1])

    def test_on_with_a_new_enough_systemd_run_is_ok_and_names_the_version_and_the_id(self):
        import suite_env as SE
        decl = {"cpu_quota": "200%"}
        self.declare(decl)
        status, text = self.check()
        self.assertEqual(status, "ok", text)
        self.assertIn("on for project app (id %s, fds close, cpu_quota \"200%%\")" % SE.suite_env_id(SE.normalise(decl)), text)
        self.assertIn("systemd-run 255 is on PATH", text)
        self.assertEqual(self.asked(), ["systemd-run --version"], "only the version is asked: no scope is made")

    def test_the_default_declaration_needs_systemd_run_too(self):
        self.declare({})
        status, text = self.check(version="253")
        self.assertEqual(status, "warn", text)
        self.assertIn('cpu_quota "max"', text)

    def test_the_minimum_is_254(self):
        self.declare({})
        self.assertEqual(self.check(version="254")[0], "ok")
        status, text = self.check(version="253")
        self.assertEqual(status, "warn", text)
        self.assertIn("253 (253.4-1)", text)
        self.assertIn("254 or newer is needed", text)
        self.assertIn("verify-env-cpu-systemd-too-old", text)

    def test_a_systemd_run_that_gives_no_version_is_too_old_not_ok(self):
        self.declare({})
        script(os.path.join(self.sd, "systemd-run"), "#!/bin/sh\necho 'something else'\n")
        status, text = self.check()
        self.assertEqual((status, "verify-env-cpu-systemd-too-old" in text), ("warn", True), text)

    def test_no_systemd_run_warns_with_the_code_and_the_ways_out(self):
        self.declare({})
        status, text = self.check(with_systemd=False)
        self.assertEqual(status, "warn", text)
        self.assertIn("systemd-run is not on PATH, so verify refuses with verify-env-cpu-no-systemd-run", text)
        self.assertIn("cpu_quota null", text)
        self.assertIn("--waive-environment cpu", text)
        rc = self.doctor("app", "--strict", PATH=self.path(False))[0]
        self.assertEqual(rc, 1)

    def test_a_declaration_without_the_cpu_part_needs_no_systemd_run(self):
        self.declare({"cpu_quota": None})
        status, text = self.check(with_systemd=False)
        self.assertEqual(status, "ok", text)
        self.assertIn("the cpu part is off", text)

    def test_an_invalid_declaration_warns_with_the_code(self):
        self.declare({"signals": "default"}, accepted=False)
        status, text = self.check()
        self.assertEqual(status, "warn", text)
        self.assertIn("verify-env-invalid", text)
        self.assertIn("unknown key 'signals'", text)

    def test_answers_that_differ_from_the_accepted_declaration_warn_in_both_directions(self):
        import suite_env as SE
        self.project(verify={"environment": {"cpu_quota": "200%"}})      # a hand edit: nothing was ever accepted
        status, text = self.check()
        self.assertEqual(status, "warn", text)
        self.assertIn("is not the declaration qargi last accepted", text)
        self.assertIn("verify-env-change-unapproved", text)
        self.assertIn("qargi project set app verify.environment JSON", text)
        SE.approved_set("app", {"cpu_quota": "200%"}, "test", state=self.state)     # now accepted
        self.assertEqual(self.check()[0], "ok")
        self.project()                                                              # edited off by hand
        status, text = self.check()
        self.assertEqual(status, "warn", text)
        self.assertIn("verify-env-change-unapproved", text)

    def test_a_state_file_that_cannot_be_read_warns_and_is_not_changed(self):
        self.declare({}, accepted=False)
        path = os.path.join(self.state, "verify-env.json")
        with open(path, "w") as f:
            f.write("{not json")
        before = snapshot(self.state)
        status, text = self.check()
        self.assertEqual(status, "warn", text)
        self.assertIn("cannot be read", text)
        self.assertIn("verify-env-change-unapproved", text)
        self.assertEqual(snapshot(self.state), before)
        with open(path) as f:
            self.assertEqual(f.read(), "{not json")

    def test_a_missing_state_file_with_the_setting_off_is_ok_and_makes_nothing(self):
        self.project()
        self.assertFalse(os.path.exists(os.path.join(self.state, "verify-env.json")))
        before = snapshot(self.state)
        self.assertEqual(self.check()[0], "ok")
        self.assertEqual(snapshot(self.state), before)

    def test_it_writes_nothing_when_on(self):
        self.declare({"cpu_quota": "200%"})
        before = snapshot(self.state, os.environ["QARGI_CONF"])
        self.check()
        self.assertEqual(snapshot(self.state, os.environ["QARGI_CONF"]), before)

    def test_json_carries_the_check(self):
        self.declare({})
        e = dict(self.env, PATH=self.path(), FAKE_SYSTEMD="255")
        r = subprocess.run([BIN, "doctor", "app", "--json"], capture_output=True, text=True, env=e, stdin=subprocess.DEVNULL)
        c = [c for c in json.loads(r.stdout)["checks"] if c["name"] == "verify-environment"][0]
        self.assertEqual(c["status"], "ok", c)


SKILLS = ("qargi-task", "qargi-verify")


class OwnerSk(Base):
    """owner-sk: whether the ssh-keygen that verifies the owner's signatures verifies a security-key signature, with its version, by probe against the two fixed
    vectors (lib/owner_sig.py sk_probe). The key tool is the fixed one of the module (never from PATH), so a case that needs another is driven in process."""

    real_owner_probe = True

    def check(self, probes, keygen="/usr/bin/ssh-keygen", version="9.9p1"):
        with mock.patch.object(OS, "keygen_version", return_value=version), mock.patch.object(OS, "sk_probe", return_value=probes), \
                mock.patch.object(OS, "system_keygen", return_value=keygen):
            return D.check_owner_sk()

    def test_the_line_of_the_command_matches_the_key_tool_and_probe(self):
        rc, out, err = self.doctor()
        self.assertEqual(rc, 0, err)
        status, text = self.lines(out)["owner-sk"]
        if OS.KEYGEN_REFUSAL:
            self.assertEqual(status, "unknown" if OS.KEYGEN_REFUSAL.code == "keygen-missing" else "warn", text)
            self.assertIn(OS.KEYGEN_REFUSAL.code, text)
            return
        works = all(why is None for _, why in OS.sk_probe())
        self.assertEqual(status, "ok" if works else "expected", text)
        if works:
            self.assertRegex(text, r"^ok  owner-sk: ssh-keygen \S+ \(/\S*ssh-keygen\) verifies an sk-ssh-ed25519 and an sk-ecdsa-sha2-nistp256 signature \(the fixed vectors of tests/fixtures/owner-sig\)$")

    def test_both_verify_is_ok_with_the_version(self):
        c = self.check([(OS.SK_ED, None), (OS.SK_EC, None)])
        self.assertEqual((c["name"], c["status"], c["fix"]), ("owner-sk", "ok", []))
        self.assertEqual(c["detail"], "ssh-keygen 9.9p1 (/usr/bin/ssh-keygen) verifies an sk-ssh-ed25519 and an sk-ecdsa-sha2-nistp256 signature (the fixed vectors of tests/fixtures/owner-sig)")

    def test_a_type_that_does_not_verify_is_expected_not_a_warning(self):
        for probes, named in (([(OS.SK_ED, "sig-invalid: no"), (OS.SK_EC, None)], OS.SK_ED), ([(OS.SK_ED, None), (OS.SK_EC, "sig-invalid: no")], OS.SK_EC),
                              ([(OS.SK_ED, "sig-invalid: no"), (OS.SK_EC, "sig-invalid: no")], OS.SK_ED + " or " + OS.SK_EC)):
            c = self.check(probes, version="7.9p1")
            self.assertEqual(c["status"], "expected", c)
            self.assertIn("ssh-keygen 7.9p1 (/usr/bin/ssh-keygen) does not verify the fixed %s signature" % named, c["detail"])
            self.assertIn("an owner key of %s is refused here" % named, c["detail"])
            self.assertTrue(c["fix"] and "OpenSSH 8.2" in c["fix"][0], c)
        text = D.render([c])
        self.assertTrue(text.startswith("expected  owner-sk: ssh-keygen 7.9p1"), text)
        self.assertIn("\n    fix: install OpenSSH 8.2 or newer", text)

    def test_a_version_that_cannot_be_read_is_still_found(self):
        c = self.check([(OS.SK_ED, None), (OS.SK_EC, None)], version=None)
        self.assertEqual(c["status"], "ok")
        self.assertIn("ssh-keygen of an unknown version (/usr/bin/ssh-keygen)", c["detail"])

    def test_no_key_tool_is_unknown_and_an_unsafe_one_warns(self):
        with mock.patch.object(OS, "system_keygen", side_effect=OS.OwnerSigError("keygen-missing", "no ssh-keygen at /usr/bin/ssh-keygen or /bin/ssh-keygen")):
            c = D.check_owner_sk()
        self.assertEqual((c["status"], c["name"]), ("unknown", "owner-sk"))
        self.assertIn("no usable ssh-keygen for the owner's signatures", c["detail"])
        self.assertIn("keygen-missing", c["detail"])
        with mock.patch.object(OS, "system_keygen", side_effect=OS.OwnerSigError("keygen-unsafe", "the key tool /usr/bin/ssh-keygen is owned by uid 1000, not 0")):
            c = D.check_owner_sk()
        self.assertEqual(c["status"], "warn")
        self.assertIn("keygen-unsafe", c["detail"])
        self.assertTrue(c["fix"])

    def test_a_probe_that_fails_is_unknown_never_an_error(self):
        with mock.patch.object(OS, "system_keygen", return_value="/x/ssh-keygen"), mock.patch.object(OS, "sk_probe", side_effect=RuntimeError("boom")), \
                mock.patch.object(OS, "keygen_version", return_value="9.9p1"):
            c = D.check_owner_sk()
        self.assertEqual(c["status"], "unknown")
        self.assertIn("the probe failed: RuntimeError", c["detail"])

    def test_the_json_has_it_between_gitleaks_and_bwrap(self):
        rc, out, _ = self.doctor("--json")
        names = [c["name"] for c in json.loads(out)["checks"]]
        self.assertEqual(names.index("owner-sk"), names.index("gitleaks") + 1)
        self.assertEqual(names[names.index("owner-sk") + 1], "bwrap")


class Install(Base):
    """The install check reads the records install.sh keeps in the live configuration directory (install.d, install.json). The records here are made
    by lib/install_record.py itself (its apply, as install.sh runs it) from a small tool of the test, in a home of the test."""

    def setUp(self):
        super().setUp()
        self.home, self.conf = os.path.join(self.t, "home"), os.path.join(self.t, "live", "config")
        self.tool = os.path.join(self.t, "tool")
        for d in [os.path.join(self.tool, "skills", s) for s in SKILLS] + [os.path.join(self.tool, "bin"), self.home]:
            os.makedirs(d)
        open(os.path.join(self.tool, "bin", "qargi"), "w").close()
        for s in SKILLS:
            open(os.path.join(self.tool, "skills", s, "SKILL.md"), "w").close()
        self.version("0.3.2")
        self.env.update(HOME=self.home, QARGI_CONF=self.conf)
        import install_record
        self.IR = install_record

    def version(self, v):
        with open(os.path.join(self.tool, "VERSION"), "w") as f:
            f.write(v + "\n")

    def skdir(self, runtime):
        return os.path.join(self.home, "." + runtime, "skills")

    def install(self, *runtimes, project=None, record=True):
        """Install the skills of the runtimes (for the user, or in the project directory) as install.sh does: one plan, applied whole."""
        rd = os.path.join(self.conf, "install.d")
        os.makedirs(self.conf, exist_ok=True)
        cmd = os.path.join(self.home, ".local", "bin", "qargi")
        plan = []
        if project is None:
            plan += ["M\t%s/shared.manifest\tkind=shared\tdata=%s/.local/share/qargi\tslot=%s" % (rd, self.home, cmd),
                     "D\t" + os.path.dirname(cmd), "L\t%s\t%s/bin/qargi" % (cmd, self.tool)]
        for r in runtimes:
            if project is None:
                sk = self.skdir(r)
                plan.append("M\t%s/runtime-%s.manifest\tkind=runtime\tname=%s\troot=%s" % (rd, r, r, sk))
            else:
                os.makedirs(project, exist_ok=True)                       # install.sh makes the project directory first
                sk = os.path.join(project, "." + r, "skills")
                plan.append("M\t%s/project-42-%s.manifest\tkind=project\tname=%s\tproject=%s\troot=%s" % (rd, r, r, project, sk))
            plan.append("D\t" + sk)
            plan += ["L\t%s/%s\t%s/skills/%s" % (sk, s, self.tool, s) for s in SKILLS]
        self.IR.apply(self.conf, "\n".join(plan) + "\n", False)
        if record and project is None:
            self.IR.record(self.conf, self.tool, "0.3.2", "link")

    def check(self):
        with mock.patch.dict(os.environ, {"HOME": self.home, "QARGI_CONF": self.conf}):
            return D.check_install()

    def test_nothing_installed_is_unknown(self):
        c = self.check()
        self.assertEqual(c["status"], "unknown", c)
        self.assertIn("no install record", c["detail"])
        self.assertEqual((c["runtimes"], c["projects"], c["legacy"]), ([], [], []))

    def test_every_runtime_is_listed_on_the_ok_line(self):
        self.install("claude-code", "codex")
        proj = os.path.join(self.t, "proj")
        self.install("codex", project=proj)
        c = self.check()
        self.assertEqual(c["status"], "ok", c)
        self.assertEqual(c["detail"], "%s (link, 0.3.2); runtimes claude-code (2 skills in ~/.claude-code/skills), codex (2 skills in ~/.codex/skills); "
                                      "in projects codex (2 skills in %s)" % (self.tool, proj))
        self.assertEqual([(r["name"], r["skills"], r["skills_dir"]) for r in c["runtimes"]],
                         [("claude-code", 2, [self.skdir("claude-code")]), ("codex", 2, [self.skdir("codex")])])
        self.assertEqual([(p["name"], p["project"]) for p in c["projects"]], [("codex", proj)])
        self.assertEqual((c["tool_root"], c["source"], c["version"], c["tool_version"]), (self.tool, "link", "0.3.2", "0.3.2"))
        self.assertEqual(c["fix"], [])

    def test_a_missing_or_retargeted_link_warns(self):
        self.install("claude-code", "codex")
        gone = os.path.join(self.skdir("codex"), "qargi-task")
        moved = os.path.join(self.skdir("claude-code"), "qargi-verify")
        os.unlink(gone)
        os.unlink(moved)
        os.symlink(self.t, moved)
        c = self.check()
        self.assertEqual(c["status"], "warn", c)
        self.assertIn("1 recorded path is missing: ~/.codex/skills/qargi-task", c["detail"])
        self.assertIn("1 recorded link is no longer what the install made: ~/.claude-code/skills/qargi-verify", c["detail"])
        self.assertIn("runtimes claude-code (2 skills", c["detail"])                  # the runtimes are still listed
        self.assertEqual([x["path"] for x in c["missing"]], [gone])
        self.assertEqual([(x["path"], x["now"], x["target"]) for x in c["moved"]], [(moved, self.t, os.path.join(self.tool, "skills", "qargi-verify"))])
        self.assertTrue(any("%s/install.sh --user" % self.tool in f for f in c["fix"]), c["fix"])

    def test_a_link_whose_target_is_gone_is_missing(self):
        self.install("claude-code")
        shutil.rmtree(os.path.join(self.tool, "skills", "qargi-task"))
        c = self.check()
        self.assertEqual(c["status"], "warn", c)
        self.assertEqual([(x["path"], x["why"]) for x in c["missing"]], [(os.path.join(self.skdir("claude-code"), "qargi-task"), "its target is gone")])

    def test_a_version_other_than_the_tools_warns(self):
        self.install("claude-code")
        self.version("0.3.3")
        c = self.check()
        self.assertEqual(c["status"], "warn", c)
        self.assertIn("install.json records version 0.3.2, the tool at %s is 0.3.3" % self.tool, c["detail"])
        self.assertTrue(any("records it as it is now" in f for f in c["fix"]), c["fix"])

    def test_a_legacy_manifest_warns(self):
        os.makedirs(self.conf)
        legacy = os.path.join(self.conf, "install.manifest")
        with open(legacy, "w") as f:
            f.write("L\t%s/qargi-task\n" % self.skdir("claude-code"))
        self.IR.record(self.conf, self.tool, "0.3.2", "link")
        for _ in range(2):                    # with no install.d, and then with the records beside it: the same warning, nothing read or removed
            c = self.check()
            self.assertEqual(c["status"], "warn", c)
            self.assertIn("%s from qargi 0.3.1 or earlier is no longer read" % legacy, c["detail"])
            self.assertEqual(c["legacy"], [legacy])
            self.assertTrue(any("can be removed by hand after checking that install.d holds the records" in f for f in c["fix"]), c["fix"])
            self.assertTrue(os.path.isfile(legacy))
            self.install("claude-code")
        planted = os.path.join(self.conf, "project-123.manifest")
        with open(planted, "w") as f:
            f.write("f\t/etc/passwd\n")
        c = self.check()
        self.assertEqual(c["legacy"], sorted([legacy, planted]))

    def test_a_record_that_cannot_be_read_warns(self):
        self.install("claude-code")
        path = os.path.join(self.conf, "install.d", "runtime-claude-code.manifest")
        with open(path, "a") as f:
            f.write("f\t/etc/passwd\n")
        c = self.check()
        self.assertEqual(c["status"], "warn", c)
        self.assertEqual([u["path"] for u in c["unreadable"]], [path])
        self.assertIn("cannot be read", c["detail"])

    def test_a_tool_record_without_a_runtime_warns(self):
        os.makedirs(self.conf)
        self.IR.record(self.conf, self.tool, "0.3.2", "link")
        c = self.check()
        self.assertEqual(c["status"], "warn", c)
        self.assertIn("no user runtime is recorded in install.d", c["detail"])

    def test_the_command_installed_alone_is_ok(self):
        self.install()
        c = self.check()
        self.assertEqual(c["status"], "ok", c)
        self.assertIn("no user runtime recorded (the command alone", c["detail"])

    def test_a_project_install_alone_is_ok(self):
        proj = os.path.join(self.t, "proj")
        self.install("claude-code", project=proj)
        c = self.check()
        self.assertEqual(c["status"], "ok", c)
        self.assertIn("no user runtime recorded; in projects claude-code (2 skills in %s)" % proj, c["detail"])

    def test_the_command_reads_and_writes_nothing_and_json_has_the_facts(self):
        self.install("claude-code", "codex")
        os.unlink(os.path.join(self.skdir("codex"), "qargi-task"))
        before = snapshot(self.conf, self.home, self.tool)
        rc, out, err = self.doctor("--json")
        self.assertEqual(rc, 0, err)
        c = [x for x in json.loads(out)["checks"] if x["name"] == "install"][0]
        self.assertEqual(c["status"], "warn", c)
        self.assertEqual([r["name"] for r in c["runtimes"]], ["claude-code", "codex"])
        self.assertEqual([x["path"] for x in c["missing"]], [os.path.join(self.skdir("codex"), "qargi-task")])
        rc, out, err = self.doctor()
        self.assertEqual(self.lines(out)["install"][0], "warn", out)
        self.assertIn("fix: ", self.lines(out)["install"][1])
        self.assertEqual(snapshot(self.conf, self.home, self.tool), before)
        self.assertFalse(os.path.lexists(os.path.join(self.conf, "install.lock")), "the lock is not taken")


class Checkout(unittest.TestCase):
    """The tools list of the checkout (Makefile TOOLS, the bootstrap lines, AGENTS.md) keeps in step with what the doctor checks."""

    def tools(self):
        with open(os.path.join(ROOT, "Makefile"), encoding="utf-8") as f:
            line = next(l for l in f if l.startswith("TOOLS :="))
        return line.split(":=", 1)[1].split()

    def test_flock_and_timeout_are_in_the_makefile_the_bootstrap_and_agents_md(self):
        tools = self.tools()
        self.assertIn("bwrap", tools)
        self.assertIn("gitleaks", tools)
        for t, _ in D.TOOLS:
            self.assertIn(t, tools)
        with open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8") as f:
            prereq = next(l for l in f if l.startswith("- Prerequisites:"))
        for t in tools:
            self.assertIn(t, prereq, "AGENTS.md lists the tool %s the Makefile checks" % t)
        with open(os.path.join(ROOT, "Makefile"), encoding="utf-8") as f:
            installs = [l for l in f if l.startswith("INSTALL :=")]
        self.assertEqual(len(installs), 3)
        for l in installs:
            self.assertIn("bubblewrap", l)
            # Debian's and Ubuntu's gitleaks is too old: the bootstrap then prints the lines that fetch one (lib/gitleaks.py)
            self.assertRegex(l, r"\bcurl ca-certificates\b" if "apt-get" in l else r"\bgitleaks\b")
            self.assertIn("util-linux", l)
            self.assertIn("coreutils", l)

    @unittest.skipUnless(shutil.which("make"), "make is not installed")
    def test_make_doctor_has_a_line_for_each(self):
        r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        for t in [t for t, _ in D.TOOLS] + ["bwrap", "gitleaks"]:
            self.assertRegex(r.stdout, r"(?m)^(ok|missing): %s\b" % t)

    @unittest.skipUnless(shutil.which("make"), "make is not installed")
    def test_make_doctor_says_whether_ssh_keygen_verifies_a_security_key_signature(self):
        r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL)
        if OS.KEYGEN_REFUSAL:
            self.assertIn("expected: no ssh-keygen to verify an sk signature with (%s)" % OS.KEYGEN_REFUSAL, r.stdout.splitlines())
        elif all(why is None for _, why in OS.sk_probe()):
            self.assertRegex(r.stdout, r"(?m)^ok: ssh-keygen \S+ verifies an sk-ssh-ed25519 and an sk-ecdsa signature \(the fixed vectors of tests/fixtures/owner-sig\)$")
        else:
            self.assertRegex(r.stdout, r"(?m)^expected: ssh-keygen \S+ does not verify ")
            self.assertNotRegex(r.stdout, r"(?m)^(missing|fail): .*sk")
        with open(os.path.join(ROOT, "Makefile"), encoding="utf-8") as f:
            self.assertIn("lib/owner_sig.py sk-probe", f.read())
        with open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8") as f:
            prereq = next(l for l in f if l.startswith("- Prerequisites:"))
        self.assertIn("OpenSSH 8.2 or newer", prereq)
        self.assertIn("an `expected` line when it does not", prereq)

    @unittest.skipUnless(shutil.which("make"), "make is not installed")
    def test_make_doctor_finds_gitleaks_whose_build_has_no_version_and_fails_without_it(self):
        t = tempfile.mkdtemp(prefix="doctor-make.")
        self.addCleanup(shutil.rmtree, t, True)

        def farm(leave_out, fakes):
            d = tempfile.mkdtemp(prefix="bin.", dir=t)
            for bindir in ("/usr/bin", "/bin"):
                for n in os.listdir(bindir) if os.path.isdir(bindir) else ():
                    if n not in leave_out and n not in fakes and not os.path.lexists(os.path.join(d, n)):
                        os.symlink(os.path.join(bindir, n), os.path.join(d, n))
            for n, text in fakes.items():
                script(os.path.join(d, n), text)
            return d
        gone = {"gitleaks", "pacman", "dpkg-query", "rpm"}
        unset = farm(gone, {"gitleaks": UNSET_VERSION_GITLEAKS})
        r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=dict(os.environ, PATH=unset))
        self.assertRegex(r.stdout, r"(?m)^ok: gitleaks present, version unknown$")
        withpkg = farm(gone - {"pacman"}, {"gitleaks": UNSET_VERSION_GITLEAKS, "pacman": '#!/bin/sh\necho "gitleaks 8.1.2-3"\n'})
        r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=dict(os.environ, PATH=withpkg))
        self.assertRegex(r.stdout, r"(?m)^ok: gitleaks 8\.1\.2$")
        old = farm(gone, {"gitleaks": '#!/bin/sh\necho "gitleaks version 8.26.0"\n'})
        r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=dict(os.environ, PATH=old))
        self.assertRegex(r.stdout, r"(?m)^fail: gitleaks 8\.26\.0 \(.*\) is older than 8\.27\.0")
        self.assertNotEqual(r.returncode, 0, "a too old scanner fails make doctor")
        absent = farm(gone, {})
        r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=dict(os.environ, PATH=absent))
        self.assertRegex(r.stdout, r"(?m)^missing: gitleaks is not installed$")
        self.assertNotRegex(r.stdout, r"(?m)^expected: gitleaks")
        self.assertNotEqual(r.returncode, 0, "a missing scanner fails make doctor")

    @unittest.skipUnless(shutil.which("make"), "make is not installed")
    def test_make_doctor_has_a_line_for_each_optional_tool_of_the_suite_and_an_absent_one_is_expected(self):
        names = ("groff", "zsh", "fish", "setfacl", "localedef")
        with open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8") as f:
            optional = next((l for l in f if l.startswith("- Optional, for the tests:")), "")
        with open(os.path.join(ROOT, "Makefile"), encoding="utf-8") as f:
            installs = " ".join(l for l in f if l.startswith("INSTALL :="))
        for n in names:
            self.assertIn("`%s`" % n, optional)
            self.assertNotRegex(installs, r"\b%s\b" % n, "an optional tool is not in the bootstrap")
        t = tempfile.mkdtemp(prefix="doctor-make.")
        self.addCleanup(shutil.rmtree, t, True)

        def doctor(present):   # the host's programs without the five, and a stand-in for each one in present
            d = tempfile.mkdtemp(prefix="bin.", dir=t)
            for bindir in ("/usr/bin", "/bin"):
                for n in os.listdir(bindir) if os.path.isdir(bindir) else ():
                    if n not in names and not os.path.lexists(os.path.join(d, n)):
                        os.symlink(os.path.join(bindir, n), os.path.join(d, n))
            for n in present:
                script(os.path.join(d, n), "#!/bin/sh\necho '%s (a build) 4.5.6'\n" % n)
            r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=dict(os.environ, PATH=d))
            return r.returncode, [l for l in r.stdout.splitlines() if re.match(r"[a-z]+: (%s) " % "|".join(names), l)]
        absent, lines = doctor(())
        self.assertEqual(lines, ["expected: %s is not installed" % n for n in names])
        present, lines = doctor(names)
        self.assertEqual(lines, ["ok: %s 4.5.6" % n for n in names])
        self.assertEqual(absent, present, "an absent optional tool does not change the exit status of make doctor")

    def test_the_git_minimum_is_the_scans_in_the_makefile_and_agents_md(self):
        import secret_scan as SS
        with open(os.path.join(ROOT, "Makefile"), encoding="utf-8") as f:
            text = f.read()
        self.assertRegex(text, r"(?m)^GIT_MIN := %d\.%d$" % SS.GIT_MIN)
        self.assertIn("git >= $(GIT_MIN)", text, "the bootstrap's message for an unknown distribution names it")
        with open(os.path.join(ROOT, "AGENTS.md"), encoding="utf-8") as f:
            prereq = next(l for l in f if l.startswith("- Prerequisites:"))
        self.assertIn("git (%d.%d or newer" % SS.GIT_MIN, prereq)

    @unittest.skipUnless(shutil.which("make"), "make is not installed")
    def test_make_doctor_fails_a_git_older_than_the_scan_needs(self):
        t = tempfile.mkdtemp(prefix="doctor-make.")
        self.addCleanup(shutil.rmtree, t, True)
        for answer, want, fails in (("git version 2.34.1", "fail: git 2.34.1 is older than 2.36: ", True), ("git version 2.36.0", "ok: git 2.36.0", False),
                                    ("git version 2.100.2", "ok: git 2.100.2", False)):
            d = tempfile.mkdtemp(prefix="bin.", dir=t)
            script(os.path.join(d, "git"), versioned_git(answer))
            r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                               env=dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"]))
            line = [l for l in r.stdout.splitlines() if re.match(r"^[a-z]+: git ", l)]
            self.assertEqual(len(line), 1, r.stdout)
            self.assertTrue(line[0].startswith(want), (answer, line))
            if fails:
                self.assertNotEqual(r.returncode, 0, "an older git fails make doctor")

    @unittest.skipUnless(shutil.which("make"), "make is not installed")
    def test_make_doctor_says_expected_when_the_overlay_probe_fails(self):
        ok, why = sandbox_works()
        if not ok:
            self.skipTest("the sandbox cannot be set up here (probe: %s)" % why)
        r = subprocess.run(["make", "-s", "doctor"], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, QARGI_GATE_TEST_NO_OVERLAY="1"))
        self.assertRegex(r.stdout, r"(?m)^expected: bwrap cannot overlay here \(probe: forced off by QARGI_GATE_TEST_NO_OVERLAY=1")


class FakeAgent:
    """An ssh agent on a Unix socket that answers SSH2_AGENTC_REQUEST_IDENTITIES with the given key blobs, and nothing else."""

    CONN_SECS = 5       # how long one connection may stay silent before its thread gives up on it

    def __init__(self, path, blobs, *, in_memory=False):
        import socket as S, struct as T, threading
        self.srv = S.socket(S.AF_UNIX, S.SOCK_STREAM)
        self.request = T.pack(">IB", 1, 11)
        answer = T.pack(">BI", 12, len(blobs)) + b"".join(T.pack(">I", len(b)) + b + T.pack(">I", 4) + b"test" for b in blobs)
        self.answer = T.pack(">I", len(answer)) + answer
        self.patcher = None
        try:
            if not in_memory and len(os.fsencode(path)) < 108:  # Linux sockaddr_un.sun_path includes the terminating NUL
                self.srv.bind(path)
                self.srv.listen(8)
                self.thread = threading.Thread(target=self.serve, daemon=True)
                self.thread.start()
                return
        except PermissionError:
            pass

        # Some sandboxes deny bind and send. Keep a socket at the path for
        # discovery and model the same exchange in memory for doctor only.
        os.symlink("/proc/self/fd/%d" % self.srv.fileno(), path)

        def client(family, kind):
            import io
            reply = io.BytesIO()
            connected = False

            def connect(address):
                nonlocal connected
                if address != path or (family, kind) != (S.AF_UNIX, S.SOCK_STREAM):
                    raise FileNotFoundError(address)
                connected = True

            def sendall(data):
                if connected and data == self.request:
                    reply.write(self.answer)
                    reply.seek(0)

            return mock.Mock(spec=S.socket, connect=connect, sendall=sendall, recv=reply.read)

        self.patcher = mock.patch.object(D, "socket", mock.Mock(AF_UNIX=S.AF_UNIX, SOCK_STREAM=S.SOCK_STREAM, socket=client))
        self.patcher.start()

    def serve(self):
        """Accept until the server is closed; every connection is answered in a thread of its own, so a client that connects and says nothing
        (the doctor's agent-sockets check connects and closes) cannot hold up the next one."""
        import threading
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.answer_one, args=(c,), daemon=True).start()

    def answer_one(self, c):
        """Read the request until it is complete or the client closes or goes quiet for CONN_SECS, answer a complete one, close."""
        with c:
            try:
                c.settimeout(self.CONN_SECS)
                got = b""
                while len(got) < len(self.request):
                    chunk = c.recv(len(self.request) - len(got))
                    if not chunk:
                        break
                    got += chunk
                if got == self.request:
                    c.sendall(self.answer)
            except OSError:
                pass

    def close(self):
        if self.patcher:
            self.patcher.stop()
            self.patcher = None
        try:
            self.srv.shutdown(2)      # wakes an accept() that blocks in the server thread; close() alone may not
        except OSError:
            pass
        self.srv.close()
        if getattr(self, "thread", None):
            self.thread.join(2)       # bounded: the thread is a daemon and leaves as soon as accept() fails


class FakeAgentServes(unittest.TestCase):
    """The fake agent itself: a silent or slow client must not keep it from answering the next one."""

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="fa.")
        self.addCleanup(shutil.rmtree, self.t, True)
        self.sock = os.path.join(self.t, "a.sock")
        self.agent = FakeAgent(self.sock, [b"blob"])
        self.addCleanup(self.agent.close)
        if os.path.islink(self.sock):
            self.skipTest("this host denies bind: the agent is in memory only")

    def connect(self):
        import socket
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.settimeout(2)
        c.connect(self.sock)
        self.addCleanup(c.close)
        return c

    def test_a_connection_that_sends_nothing_does_not_block_the_next(self):
        silent = [self.connect() for _ in range(3)]
        self.assertEqual(D.agent_keys(self.sock), [b"blob"])
        self.assertEqual(len(silent), 3)

    def test_a_request_that_arrives_in_pieces_is_answered(self):
        import time
        c = self.connect()
        for byte in self.agent.request:
            c.send(bytes([byte]))
            time.sleep(0.02)
        want = len(self.agent.answer)
        got = b""
        while len(got) < want:
            chunk = c.recv(want - len(got))
            self.assertTrue(chunk, "the agent closed before it answered")
            got += chunk
        self.assertEqual(got, self.agent.answer)

    def test_close_returns_with_a_silent_connection_open(self):
        self.connect()
        self.agent.close()
        self.assertFalse(self.agent.thread.is_alive())


class Managed(unittest.TestCase):
    """qargi doctor --managed: the forbidden list of lib/paths_doc.py, checked in the process's own environment. A scratch qargi home and home, the
    system's device, run and qargi configuration directories below a scratch root that the test owns (sysroot, with root_uid the test's own uid), fake files only:
    no real key, agent or ~/.ssh is touched."""
    IDS = ["authority-store", "credentials-directory", "owner-keys", "security-key-device", "agent-sockets", "broker-key-agent", "push-credentials",
           "hosting-login", "cloud-keys", "trusted-signing-keys", "owner-signers-writable"]
    VARS = ("SSH_AUTH_SOCK", "GPG_AGENT_INFO", "DBUS_SESSION_BUS_ADDRESS", "GIT_ASKPASS", "GIT_SSH", "GIT_SSH_COMMAND", "SSH_ASKPASS", "GH_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_TOKEN",
            "GIT_SSL_KEY", "GIT_SSL_CERT", "GIT_PROXY_SSL_KEY", "http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy",
            "GITHUB_ENTERPRISE_TOKEN", "GITLAB_TOKEN", "GITEA_TOKEN", "CHECK_RECORD_KEY", "QARGI_AUTH", "QARGI_CONF", "QARGI_STATE")

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="m.")
        self.addCleanup(shutil.rmtree, self.t, True)
        self.q, self.home, self.sys, self.repo = (os.path.join(self.t, n) for n in ("q", "h", "s", "r"))
        for d in (os.path.join(self.q, "config", "projects"), os.path.join(self.q, "state"), self.home, os.path.join(self.sys, "etc", "qargi")):
            os.makedirs(d)
        for rel in (("config", "instances.json"), ("config", "agents.json"), ("state", "sessions.json")):
            with open(os.path.join(self.q, *rel), "w") as f:
                f.write("{}\n")
        self.signers = os.path.join(self.sys, "etc", "qargi", "owner_signers")
        with open(self.signers, "w") as f:
            f.write("# no key yet\n")
        for d in (self.sys, os.path.join(self.sys, "etc"), os.path.join(self.sys, "etc", "qargi")):
            os.chmod(d, 0o755)
        os.chmod(self.signers, 0o644)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        with open(os.path.join(self.q, "config", "projects", "demo.json"), "w") as f:
            json.dump({"repo": {"path": self.repo}}, f)
        env = {k: v for k, v in os.environ.items() if k not in self.VARS}
        env.update(QARGI_HOME=self.q, HOME=self.home, XDG_CONFIG_HOME=os.path.join(self.home, ".config"))
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def keypair(self, path):
        """A fresh ed25519 key pair made for the test (ssh-keygen), and its public line."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", path], check=True, stdin=subprocess.DEVNULL)
        with open(path + ".pub") as f:
            return f.read().strip()

    def blob(self, line):
        import base64
        return base64.b64decode(line.split()[1])

    def managed(self, *args, project="demo"):
        """(exit, the checks by id, the text) of doctor --managed, in this process, against the scratch system root, for the project demo unless
        another or none (project=None) is asked for."""
        import contextlib, io
        if project and "--project" not in args:
            args = ("--project", project) + args
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = D.main(["--managed", "--json"] + list(args), sysroot=self.sys, root_uid=os.getuid())
        doc = json.loads(buf.getvalue())
        self.assertEqual((doc["exit"], doc["managed"], doc["failures"]), (rc, True, len(doc["failing"])))
        self.assertEqual([c["name"] for c in doc["checks"]], ["managed:" + i for i in self.IDS])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            D.main(["--managed"] + list(args), sysroot=self.sys, root_uid=os.getuid())
        return rc, {c["name"][len("managed:"):]: c for c in doc["checks"]}, buf.getvalue()

    def failing(self, *args, project="demo"):
        rc, checks, text = self.managed(*args, project=project)
        bad = [i for i in self.IDS if checks[i]["status"] == "fail"]
        self.assertEqual(rc, 1 if bad else 0)
        if bad:
            self.assertTrue(text.rstrip().endswith("checks fail: " + ", ".join(bad)), text)
        return bad, checks, text

    def test_the_clean_case_passes(self):
        bad, checks, text = self.failing("--project", "demo")
        self.assertEqual(bad, [], {i: checks[i]["detail"] for i in bad})
        self.assertEqual({i: c["qualification"] for i, c in checks.items()},
                         {"authority-store": "R101 check 1", "credentials-directory": "R101 check 1", "owner-keys": None, "security-key-device": None, "agent-sockets": None,
                          "broker-key-agent": "R101 check 2", "push-credentials": "R101 check 3", "hosting-login": "R101 check 3", "cloud-keys": "R101 check 3",
                          "trusted-signing-keys": "R101 check 4", "owner-signers-writable": None})
        self.assertTrue(text.rstrip().endswith("managed: 0 of 11 checks fail"), text)

    def test_an_id_whose_places_cannot_be_resolved_fails_and_says_what_to_set(self):
        """Never ok on nothing tested: an id whose places cannot be resolved here fails with 'not checked:' and what to set, whatever else it finds."""
        bad, checks, text = self.failing(project=None)
        self.assertEqual(bad, ["broker-key-agent", "trusted-signing-keys"], "without a project the repository's trust set is unknown")
        for fid in bad:
            self.assertIn("not checked: no project is named", checks[fid]["detail"])
            self.assertIn("give --project PROJECT", checks[fid]["detail"])
            self.assertIn("a check that cannot be made never passes", " ".join(checks[fid]["fix"]))
        self.assertIn("fail  managed:broker-key-agent (R101 check 2): not checked: ", text)
        # lead-seat R7 case 4: QARGI_CONF and QARGI_STATE without QARGI_HOME or QARGI_AUTH have no default for the authority store
        del os.environ["QARGI_HOME"]
        os.environ.update(QARGI_CONF=os.path.join(self.q, "config"), QARGI_STATE=os.path.join(self.q, "state"))
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["authority-store"])
        self.assertIn("not checked: the authority store has no default here", checks["authority-store"]["detail"])
        self.assertIn("set QARGI_AUTH", checks["authority-store"]["detail"])
        os.environ["QARGI_AUTH"] = os.path.join(self.t, "auth")
        self.assertEqual(self.failing()[0], [], "QARGI_AUTH names the store and it is absent")
        # a home that cannot be resolved leaves every place below it unknown
        os.environ.update(HOME="relative", XDG_CONFIG_HOME="relative")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["owner-keys", "agent-sockets", "push-credentials", "hosting-login", "cloud-keys", "trusted-signing-keys"])
        for fid in bad:
            self.assertIn("set HOME", checks[fid]["detail"], fid)

    def test_a_definition_that_does_not_load_or_git_that_does_not_run_fails_its_id(self):
        pack = os.path.join(self.q, "config", "packs", "providers", "brokenrt")
        os.makedirs(pack)
        with open(os.path.join(pack, "definition.json"), "w") as f:
            f.write("{not json\n")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["cloud-keys"])
        self.assertIn("not checked: the definition of brokenrt does not load", checks["cloud-keys"]["detail"])
        shutil.rmtree(pack)
        real = D.run

        def no_git(argv, *a, **k):
            return (None, "", "git not found") if argv[0] == "git" else real(argv, *a, **k)
        with mock.patch.object(D, "run", no_git):
            bad, checks, _ = self.failing()
        self.assertEqual(bad, ["broker-key-agent", "push-credentials", "trusted-signing-keys"], "the trust sets of the commits are unknown too")
        self.assertIn("not checked: git's configuration cannot be asked", checks["push-credentials"]["detail"])
        self.assertIn("not checked: the branches of the repository %s cannot be listed" % self.repo, checks["trusted-signing-keys"]["detail"])

    def test_the_authority_store_and_the_credentials_directory_fail_when_they_can_be_reached(self):
        os.makedirs(self.q + "-authority")
        bad, checks, text = self.failing()
        self.assertEqual(bad, ["authority-store"])
        self.assertIn(self.q + "-authority can be reached", checks["authority-store"]["detail"])
        self.assertIn("fail  managed:authority-store (R101 check 1): ", text)
        os.rmdir(self.q + "-authority")
        os.environ["QARGI_AUTH"] = os.path.join(self.t, "auth")
        os.makedirs(os.environ["QARGI_AUTH"])
        self.assertEqual(self.failing()[0], ["authority-store"], "QARGI_AUTH names the store (lead-seat R7)")
        del os.environ["QARGI_AUTH"]
        os.makedirs(os.path.join(self.q, "config", "credentials"))
        self.assertEqual(self.failing()[0], ["credentials-directory"])

    def test_an_owner_key_or_a_security_key_stub_in_the_ssh_directory_fails(self):
        for name in ("id_ed25519", "id_ed25519_sk", "owner_sk"):
            with self.subTest(name=name):
                path = os.path.join(self.home, ".ssh", name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as f:
                    f.write("not a key\n")
                self.assertEqual(self.failing()[0], ["owner-keys", "trusted-signing-keys"], "with no NAME.pub it cannot be compared either")
                os.chmod(path, 0)
                if not os.access(path, os.R_OK):              # root reads anything: the check is the access
                    self.assertEqual(self.failing()[0], [], "a stub that cannot be read is not reachable")
                os.remove(path)
        with open(os.path.join(self.home, ".ssh/id_ed25519.pub"), "w") as f:
            f.write("ssh-ed25519 AAAA test\n")
        self.assertEqual(self.failing()[0], [], "a public half is no key")

    def test_any_readable_file_of_the_ssh_directory_but_the_public_ones_fails_owner_keys(self):
        """A key is found whatever its name, in the ssh directory or a directory below it; NAME.pub, known_hosts*, config, authorized_keys and
        allowed_signers hold no key. Judged by metadata: nothing is opened."""
        ssh = os.path.join(self.home, ".ssh")
        os.makedirs(os.path.join(ssh, "keys"))
        for name in ("known_hosts", "known_hosts.old", "config", "authorized_keys", "allowed_signers", "work.pub"):
            with open(os.path.join(ssh, name), "w") as f:
                f.write("public\n")
        self.assertEqual(self.failing()[0], [], "the files that hold no key")
        for rel in ("work_ed25519", os.path.join("keys", "deploy"), ".hidden"):
            with self.subTest(rel=rel):
                path = os.path.join(ssh, rel)
                with open(path, "w") as f:
                    f.write("not a key\n")
                bad, checks, _ = self.failing()
                self.assertIn("owner-keys", bad)
                self.assertIn("%s can be read" % path, checks["owner-keys"]["detail"])
                os.remove(path)
        self.assertEqual(self.failing()[0], [])

    def test_a_link_to_a_directory_or_a_directory_that_cannot_be_listed_is_not_checked(self):
        """N3: a link to a directory below the ssh directory is not followed and a directory that cannot be listed is not read: either would hide
        a key, so owner-keys (and trusted-signing-keys, which compares the same files) fails with "not checked:", never ok on nothing."""
        ssh = os.path.join(self.home, ".ssh")
        elsewhere = os.path.join(self.t, "elsewhere")
        os.makedirs(ssh)
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(ssh, "more"))
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["owner-keys", "trusted-signing-keys"])
        for fid in bad:
            self.assertIn("not checked: %s is a link to a directory, which this check does not follow" % os.path.join(ssh, "more"), checks[fid]["detail"])
        os.remove(os.path.join(ssh, "more"))
        self.assertEqual(self.failing()[0], [])
        os.makedirs(os.path.join(ssh, "sub"))
        for d in (os.path.join(ssh, "sub"), ssh):
            os.chmod(d, 0o300)
            if os.access(d, os.R_OK):                       # root lists anything: the check is the access
                os.chmod(d, 0o700)
                continue
            bad, checks, _ = self.failing()
            os.chmod(d, 0o700)
            self.assertEqual(bad, ["owner-keys", "trusted-signing-keys"], d)
            self.assertIn("not checked: %s cannot be listed" % d, checks["owner-keys"]["detail"])
        self.assertEqual(self.failing()[0], [])

    @unittest.skipIf(os.geteuid() == 0, "root can search read-only directories")
    def test_listable_ssh_directory_without_search_permission(self):
        d = os.path.join(self.home, ".ssh/sub")
        os.makedirs(d)
        os.chmod(d, 0o400)
        try:
            self.assertEqual(os.listdir(d), [])
            bad, checks, _ = self.failing()
        finally:
            os.chmod(d, 0o700)
        self.assertEqual(bad, ["owner-keys", "trusted-signing-keys"])
        for fid in bad:
            self.assertIn("not checked: %s has no search permission" % d, checks[fid]["detail"])
            self.assertNotIn("cannot be listed", checks[fid]["detail"])

    def test_a_key_the_ssh_configuration_names_outside_the_ssh_directory_fails_owner_keys(self):
        """N3: IdentityFile of ~/.ssh/config, and of a file it includes, names keys anywhere: a readable one outside the ssh directory fails
        owner-keys (its public half is compared like any other). An argument that cannot be resolved here (a token of the host, a relative path)
        or a configuration that cannot be read is not checked."""
        ssh = os.path.join(self.home, ".ssh")
        os.makedirs(ssh)
        key = os.path.join(self.t, "keys/work_ed25519")
        self.keypair(key)
        extra = os.path.join(self.home, ".config/ssh/extra")
        os.makedirs(os.path.dirname(extra))
        cfg = os.path.join(ssh, "config")
        with open(cfg, "w") as f:
            f.write("Host *\n  IdentityFile none\n  IdentityFile %s.pub\n" % key)
        self.assertEqual(self.failing()[0], [], "a public half and none name no key")
        for line in ("  IdentityFile %s" % key, '  IdentityFile="%s"' % key, "  identityfile %s" % key.replace(self.t, "${QARGI_TEST_TOP}")):
            with self.subTest(line=line):
                os.environ["QARGI_TEST_TOP"] = self.t
                with open(cfg, "w") as f:
                    f.write("Host git.example.org\n%s\n" % line)
                bad, checks, _ = self.failing()
                self.assertEqual(bad, ["owner-keys"])
                self.assertEqual(checks["owner-keys"]["detail"], "%s can be read" % key)
        with open(cfg, "w") as f:
            f.write("Include ~/.config/ssh/extra\n")
        with open(extra, "w") as f:
            f.write("Host *\n\tIdentityFile %d/../" + os.path.relpath(key, os.path.dirname(self.home)) + "\n")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["owner-keys"])
        self.assertIn("%s can be read" % os.path.normpath(key), checks["owner-keys"]["detail"])
        for arg, why in (("~/keys/%h", "the token %h depends on the host or the connection"), ("keys/work", "a relative path depends on the directory ssh runs in"),
                         ("${QARGI_TEST_UNSET}/k", "the variable ${QARGI_TEST_UNSET} is not set here")):
            with self.subTest(arg=arg):
                with open(extra, "w") as f:
                    f.write("IdentityFile %s\n" % arg)
                bad, checks, _ = self.failing()
                self.assertEqual(bad, ["owner-keys", "trusted-signing-keys"])
                self.assertIn("not checked: IdentityFile %s of the ssh configuration %s cannot be resolved here (%s)" % (arg, extra, why), checks["owner-keys"]["detail"])
        os.remove(extra)
        self.assertEqual(self.failing()[0], [], "an Include that names no file includes nothing")
        os.chmod(cfg, 0)
        if not os.access(cfg, os.R_OK):
            bad, checks, _ = self.failing()
            self.assertEqual(bad, ["owner-keys", "agent-sockets", "broker-key-agent", "trusted-signing-keys"])
            self.assertIn("not checked: the ssh configuration %s cannot be read" % cfg, checks["owner-keys"]["detail"])

    def test_user_and_system_ssh_configuration_name_keys_and_agents(self):
        key = os.path.join(self.t, "keys/client")
        line = self.keypair(key)
        with open(self.signers, "w") as f:
            f.write('qargi-owner namespaces="git" %s\n' % line)
        sock = os.path.join(self.t, "custom.sock")
        for root, rel in ((self.home, ".ssh/config"), (self.sys, "etc/ssh/ssh_config"), (self.sys, "etc/ssh/ssh_config.d/client")):
            with self.subTest(rel=rel):
                cfg = os.path.join(root, rel)
                os.makedirs(os.path.dirname(cfg), exist_ok=True)
                with open(cfg, "w") as f:
                    f.write('IdentityFile "%s"\nIdentityAgent="%s"\n' % (key, sock))
                if rel == "etc/ssh/ssh_config.d/client":
                    with open(os.path.join(self.sys, "etc/ssh/ssh_config"), "w") as f:
                        f.write("Include ssh_config.d/*.conf\n")
                    self.assertEqual(self.failing()[0], [], "the Include does not match client")
                    with open(os.path.join(self.sys, "etc/ssh/ssh_config"), "a") as f:
                        f.write("Include ssh_config.d/*\n")
                with mock.patch.object(D, "accepts", side_effect=lambda p: p == sock), \
                     mock.patch.object(D, "agent_keys", side_effect=lambda p: [self.blob(line)] if p == sock else []):
                    bad, checks, _ = self.failing()
                self.assertEqual(bad, ["owner-keys", "agent-sockets", "broker-key-agent", "trusted-signing-keys"])
                self.assertIn(key, checks["owner-keys"]["detail"])
                self.assertIn(sock, checks["agent-sockets"]["detail"])
                self.assertIn(sock, checks["broker-key-agent"]["detail"])
                self.assertIn(key, checks["trusted-signing-keys"]["detail"])
                os.remove(cfg)
        with open(os.path.join(self.sys, "etc/ssh/ssh_config"), "w") as f:
            f.write("Include extra /etc/ssh/other\nIdentityAgent none\nIdentityAgent SSH_AUTH_SOCK\n")
        self.assertEqual(self.failing()[0], [])
        with open(os.path.join(self.sys, "etc/ssh/extra"), "w") as f:
            f.write("IdentityFile %s\n" % key)
        self.assertEqual(self.failing()[0], ["owner-keys", "trusted-signing-keys"])
        with open(os.path.join(self.sys, "etc/ssh/other"), "w") as f:
            f.write("IdentityAgent %d/agent-%h\n")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["owner-keys", "agent-sockets", "broker-key-agent", "trusted-signing-keys"])
        self.assertIn("not checked: IdentityAgent", checks["agent-sockets"]["detail"])

    def test_a_security_key_device_fails(self):
        dev = os.path.join(self.sys, "dev")
        os.makedirs(dev)
        open(os.path.join(dev, "hidraw0"), "w").close()
        self.assertEqual(self.failing()[0], ["security-key-device"])
        os.remove(os.path.join(dev, "hidraw0"))
        os.makedirs(os.path.join(dev, "bus", "usb", "001"))
        self.assertEqual(self.failing()[0], [], "an empty usb tree holds no device")
        open(os.path.join(dev, "bus", "usb", "001", "002"), "w").close()
        self.assertEqual(self.failing()[0], ["security-key-device"])

    @unittest.skipIf(os.geteuid() == 0, "root can list mode 000 directories")
    def test_unsearchable_directories_of_the_lead_and_searchable_directories_that_need_listing(self):
        agents = ["agent-sockets", "broker-key-agent"]
        for expected, root, path in ((["security-key-device"], self.sys, "dev/bus/usb/001"),
                                     (["security-key-device"], self.sys, "dev"),
                                     (agents, self.sys, "run/user"),
                                     ([], self.sys, "run/user/1000"),
                                     (agents, self.sys, "run/user/1000/gnupg"),
                                     ([], self.sys, "run/user/1000/gnupg/d.test"),
                                     ([], self.sys, "run/user/1000/keyring"),
                                     (["agent-sockets"], self.home, ".gnupg"),
                                     (["owner-keys", "trusted-signing-keys"], self.home, ".ssh"),
                                     (["owner-keys", "trusted-signing-keys"], self.home, ".ssh/sub")):
            with self.subTest(path=path):
                d = os.path.join(root, path)
                os.makedirs(d, exist_ok=True)
                os.chmod(d, 0)
                try:
                    # The lead can restore search on its own directories, even for a literal socket name.
                    bad, checks, _ = self.failing()
                    if path == ".ssh":
                        # Without search permission we cannot check IdentityAgent in the user's configuration.
                        self.assertEqual(bad, ["owner-keys", *agents, "trusted-signing-keys"])
                        for fid in agents:
                            self.assertIn("no search permission", checks[fid]["detail"])
                    else:
                        self.assertEqual(bad, expected or agents)
                    for fid in bad:
                        self.assertIn("not checked: " + d, checks[fid]["detail"])
                    # With a different owner, mode 000 keeps even a known child out of reach.
                    owned = D.owned_directory

                    def other_owner(path):
                        with mock.patch.object(os, "geteuid", return_value=os.geteuid() + 1):
                            return owned(path)

                    with mock.patch.object(D, "owned_directory", side_effect=other_owner):
                        self.assertEqual(self.failing()[0], [])
                    # Model a different user's 0711 directory. We own the fixture, so remove owner read too.
                    os.chmod(d, 0o311)
                    bad, checks, text = self.failing()
                finally:
                    os.chmod(d, 0o700)
                self.assertEqual(bad, expected)
                why = "not checked: %s cannot be listed" % d
                for fid in expected:
                    self.assertEqual(checks[fid]["detail"].count(why), 1)
                self.assertEqual(text.count(why), len(expected))
        self.assertEqual(self.failing()[0], [])

    @unittest.skipIf(os.geteuid() == 0, "root can list search-only directories")
    def test_literal_socket_name_needs_only_search_permission(self):
        d = os.path.join(self.sys, "run/user/1000")
        os.makedirs(d)
        path = os.path.join(d, "ssh-agent.socket")
        open(path, "w").close()
        os.chmod(d, 0o311)
        try:
            self.assertEqual(list(D.checked_paths([os.path.join(self.sys, "run/user/*/ssh-agent.socket")], self.fail)), [path])
        finally:
            os.chmod(d, 0o700)

    def test_an_agent_socket_or_a_variable_that_names_one_fails(self):
        os.environ["GPG_AGENT_INFO"] = "/nowhere"
        self.assertEqual(self.failing()[0], ["agent-sockets"])
        del os.environ["GPG_AGENT_INFO"]
        d = os.path.join(self.sys, "run", "user", "1000", "gnupg")
        os.makedirs(d)
        sock = os.path.join(d, "S.gpg-agent")
        agent = FakeAgent(sock, [])
        self.addCleanup(agent.close)
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["agent-sockets"])
        self.assertIn(sock + " accepts a connection", checks["agent-sockets"]["detail"])

    def test_the_session_bus_and_the_keyrings_control_socket_fail_agent_sockets(self):
        """The secret service answers on the D-Bus session bus, and the keyring has control and pkcs11 sockets: each is an agent socket."""
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = "unix:path=/nowhere"
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["agent-sockets"])
        self.assertIn("DBUS_SESSION_BUS_ADDRESS is set", checks["agent-sockets"]["detail"])
        del os.environ["DBUS_SESSION_BUS_ADDRESS"]
        d = os.path.join(self.sys, "run", "user", "1000")
        os.makedirs(os.path.join(d, "keyring"))
        for rel in ("bus", os.path.join("keyring", "control"), os.path.join("keyring", "pkcs11")):
            with self.subTest(rel=rel):
                sock = os.path.join(d, rel)
                agent = FakeAgent(sock, [])
                self.addCleanup(agent.close)
                bad, checks, _ = self.failing()
                agent.close()
                self.assertEqual(bad, ["agent-sockets"])
                self.assertIn(sock + " accepts a connection", checks["agent-sockets"]["detail"])
                if os.path.lexists(sock):
                    os.remove(sock)
        self.assertEqual(self.failing()[0], [])

    def test_an_agent_that_offers_a_key_of_a_trust_set_fails_broker_key_agent(self):
        line = self.keypair(os.path.join(self.t, "k", "owner"))
        sock = os.path.join(self.t, "a.sock")
        agent = FakeAgent(sock, [self.blob(line)])
        self.addCleanup(agent.close)
        os.environ["SSH_AUTH_SOCK"] = sock
        self.assertEqual(self.failing()[0], ["agent-sockets"], "an agent with a key no trust set lists is only a reachable socket")
        with open(self.signers, "w") as f:
            f.write('qargi-owner namespaces="git" %s\n' % line)
        bad, checks, text = self.failing()
        self.assertEqual(bad, ["agent-sockets", "broker-key-agent"])
        self.assertIn("offers a key that %s lists" % self.signers, checks["broker-key-agent"]["detail"])
        self.assertIn("fail  managed:broker-key-agent (R101 check 2): ", text)

    def test_the_signers_line_of_the_projection_is_a_trust_set(self):
        line = self.keypair(os.path.join(self.t, "k", "broker"))
        a, p = os.path.join(self.t, "as"), os.path.join(self.t, "pr")
        os.makedirs(a)
        os.makedirs(os.path.join(p, "demo"))
        with open(os.path.join(a, "demo.json"), "w") as f:
            json.dump({"mirror": os.path.join(self.t, "mirror"), "clone": self.repo}, f)
        with open(os.path.join(p, "demo", "projection.json"), "w") as f:
            json.dump({"signers_line": "qargi-broker namespaces=\"qargi-handoff\" %s" % line}, f)
        with open(os.path.join(self.q, "config", "projects", "demo.json"), "w") as f:
            json.dump({"repo": {"path": self.repo}, "marshal": {"seat": {"mode": "managed", "assignment_dir": a, "projection_dir": p}}}, f)
        sock = os.path.join(self.t, "b.sock")
        agent = FakeAgent(sock, [self.blob(line)])
        self.addCleanup(agent.close)
        os.environ["SSH_AUTH_SOCK"] = sock
        self.assertEqual(self.failing("--project", "demo")[0], ["agent-sockets", "broker-key-agent"])

    def test_a_push_credential_a_helper_or_a_variable_fails_push_credentials(self):
        cred = os.path.join(self.home, ".git-credentials")
        with open(cred, "w") as f:
            f.write("https://user:token@git.example.org\n")
        self.assertEqual(self.failing()[0], ["push-credentials"])
        os.remove(cred)
        for var in ("GIT_ASKPASS", "GIT_SSH_COMMAND", "SSH_ASKPASS", "GIT_SSL_KEY", "GIT_SSL_CERT", "GIT_PROXY_SSL_KEY"):
            with self.subTest(var=var), mock.patch.dict(os.environ, {var: "/bin/true"}):
                bad, checks, text = self.failing()
                self.assertEqual(bad, ["push-credentials"])
                self.assertIn(var + " is set", checks["push-credentials"]["detail"])
                self.assertNotIn(os.environ[var], text)
        subprocess.run(["git", "-C", self.repo, "config", "credential.helper", "store"], check=True)
        bad, checks, _ = self.failing("--project", "demo")
        self.assertEqual(bad, ["push-credentials"])
        self.assertIn("git's configuration names credential.helper", checks["push-credentials"]["detail"])
        self.assertNotIn("store", checks["push-credentials"]["detail"].replace("credential.helper", ""), "the helper's value is not printed")
        subprocess.run(["git", "-C", self.repo, "config", "--unset", "credential.helper"], check=True)
        netrc = os.path.join(self.home, ".netrc")
        with open(netrc, "w") as f:
            f.write("machine git.example.org\n")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["push-credentials"])
        self.assertIn(netrc + " can be read", checks["push-credentials"]["detail"])
        os.remove(netrc)

    def test_a_credential_that_git_configuration_carries_fails_push_credentials_and_no_value_is_printed(self):
        """git is asked by key name: the user information of a remote's url or pushurl or of a url.*.insteadof rewrite, and an http extra header.
        The value, and an address in a key's name, are never printed. Every secret here is built, so that no literal of one is in the source."""
        secret = "s" + "3" * 6 + "q"
        host = "git.example.org"
        cred_url = "https://" + "user" + ":" + secret + "@" + host + "/example/demo.git"
        token_url = "https://" + secret + "@" + host + "/example/demo.git"
        self.assertEqual(self.failing()[0], [])
        subprocess.run(["git", "-C", self.repo, "remote", "add", "origin", "git@" + host + ":example/demo.git"], check=True)
        self.assertEqual(self.failing()[0], [], "the user of an ssh address is no credential")
        cases = (("remote.origin.url", cred_url, "a credential in remote.origin.url"),
                 ("remote.origin.pushurl", token_url, "a credential in remote.origin.pushurl"),
                 ("url." + cred_url + ".insteadOf", "https://" + host + "/", "a credential in url.*.insteadof"),
                 ("url." + token_url + ".pushInsteadOf", "https://" + host + "/", "a credential in url.*.pushinsteadof"),
                 ("http.extraHeader", "Authorization: " + "Basic " + secret, "git's configuration sets http.extraheader"),
                 ("http." + cred_url + ".extraHeader", "Authorization: " + "Basic " + secret, "git's configuration sets http.*.extraheader"))
        before = subprocess.run(["git", "-C", self.repo, "config", "--local", "--list"], capture_output=True, text=True).stdout
        for key, value, said in cases:
            with self.subTest(key=key):
                if key.startswith("remote.origin."):
                    subprocess.run(["git", "-C", self.repo, "config", key, value], check=True)
                else:
                    subprocess.run(["git", "-C", self.repo, "config", "--add", key, value], check=True)
                bad, checks, text = self.failing()
                self.assertEqual(bad, ["push-credentials"])
                self.assertIn(said, checks["push-credentials"]["detail"])
                self.assertNotIn(secret, text)
                self.assertNotIn(secret, json.dumps(checks))
                with open(os.path.join(self.repo, ".git", "config"), "w") as f:
                    f.write("")
                for line in before.splitlines():
                    k, _, v = line.partition("=")
                    subprocess.run(["git", "-C", self.repo, "config", "--add", k, v], check=True)
        self.assertEqual(self.failing()[0], [])

    def test_a_value_of_git_configuration_that_is_no_utf8_is_read_and_never_a_traceback(self):
        """N8: git's output is decoded with surrogateescape: a byte that is no UTF-8 in a value or in a remote's name is read (the credential in
        it found, the name shown as *), never a UnicodeDecodeError; git is asked in the C locale, where the pattern's . matches such a byte too."""
        secret = b"s" + b"4" * 6 + b"\xff"
        cfg = os.path.join(self.repo, ".git", "config")
        with open(cfg, "rb") as f:
            before = f.read()
        for name, said in ((b"origin", "a credential in remote.origin.url"), (b"or\xffigin", "a credential in remote.*.url")):
            with self.subTest(name=name):
                with open(cfg, "wb") as f:
                    f.write(before + b'[remote "' + name + b'"]\n\turl = https://user:' + secret + b"@git.example.org/example/demo.git\n")
                bad, checks, text = self.failing()
                self.assertEqual(bad, ["push-credentials"])
                self.assertIn(said, checks["push-credentials"]["detail"])
                self.assertNotIn("Traceback", text)

    def test_push_credentials_is_not_checked_when_git_does_not_read_the_repository(self):
        """N2, N8: git skips the configuration of a repository it does not read (another owner without safe.directory), so git config would
        find nothing in it: the repository must be one git reads here (git rev-parse --git-dir exits 0), else push-credentials is not checked and
        says why; and an exit of git config other than 0 or 1 is said as it is, never as "git does not run"."""
        real = D.run

        def dubious(argv, *a, **k):
            if argv[:2] == ["git", "rev-parse"]:
                return 128, "", "fatal: detected dubious ownership in repository at '%s'\n" % self.repo
            return real(argv, *a, **k)
        with mock.patch.object(D, "run", dubious):
            bad, checks, _ = self.failing()
        self.assertEqual(bad, ["push-credentials"])
        self.assertIn("not checked: git's configuration cannot be asked: git does not read the repository %s (git rev-parse exited 128: fatal: "
                      "detected dubious ownership" % self.repo, checks["push-credentials"]["detail"])
        self.assertIn("safe.directory", checks["push-credentials"]["detail"])

        def broken(argv, *a, **k):
            return (3, "", "error: bad config\n") if argv[:2] == ["git", "config"] else real(argv, *a, **k)
        with mock.patch.object(D, "run", broken):
            bad, checks, _ = self.failing()
        self.assertEqual(bad, ["push-credentials"])
        self.assertIn("not checked: git's configuration cannot be asked: git config exited 3 (error: bad config)", checks["push-credentials"]["detail"])
        self.assertNotIn("does not run", checks["push-credentials"]["detail"])
        # for real: a configuration git cannot parse, and a repository that is no longer one; the trust sets of its commits are then unknown too
        cfg = os.path.join(self.repo, ".git", "config")
        with open(cfg, "a") as f:
            f.write("[not a section\n")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["broker-key-agent", "push-credentials", "trusted-signing-keys"])
        self.assertIn("git does not read the repository %s" % self.repo, checks["push-credentials"]["detail"])
        shutil.rmtree(os.path.join(self.repo, ".git"))
        os.environ["GIT_CEILING_DIRECTORIES"] = self.t
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["broker-key-agent", "push-credentials", "trusted-signing-keys"])
        self.assertIn("git does not read the repository %s" % self.repo, checks["push-credentials"]["detail"])

    def test_proxy_variables_only_fail_with_user_information_and_never_print_it(self):
        user = "sample" + "user"
        proxy = "proxy.example.org:3128"
        for var in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "all_proxy"):
            with self.subTest(var=var), mock.patch.dict(os.environ, {var: "http://" + proxy}):
                self.assertEqual(self.failing()[0], [])
                for prefix in ("", "https://"):
                    os.environ[var] = prefix + user + "@" + proxy
                    bad, checks, text = self.failing()
                    self.assertEqual(bad, ["push-credentials"])
                    self.assertIn(var, checks["push-credentials"]["detail"])
                    self.assertNotIn(user, text + json.dumps(checks))

    def test_a_cookie_file_a_client_key_or_a_proxy_credential_fails_push_credentials(self):
        """N7: git's configuration carries a credential in a cookie file (http.cookiefile), a client key or certificate (http.sslkey,
        http.sslcert) and the user information of a proxy (http.proxy, http.*.proxy, remote.*.proxy, with a scheme or without); a proxy with no
        user information is none. Every secret here is built, so that no literal of one is in the source."""
        secret = "s" + "5" * 6 + "q"
        host = "git.example.org"
        per = "https://" + host + "/"
        cases = (("http.cookieFile", "/x/cookies", "git's configuration sets http.cookiefile"),
                 ("http." + per + ".sslKey", "/x/client", "git's configuration sets http.*.sslkey"),
                 ("http.sslCert", "/x/client.crt", "git's configuration sets http.sslcert"),
                 ("http.proxySSLKey", "/x/client", "git's configuration sets http.proxysslkey"),
                 ("http." + per + ".proxySSLKey", "/x/client", "git's configuration sets http.*.proxysslkey"),
                 ("http.proxy", "http://user:" + secret + "@proxy.example.org:3128", "a credential in http.proxy"),
                 ("http." + per + ".proxy", "user:" + secret + "@proxy.example.org:3128", "a credential in http.*.proxy"),
                 ("remote.origin.proxy", "socks5://" + secret + "@proxy.example.org", "a credential in remote.origin.proxy"))
        cfg = os.path.join(self.repo, ".git", "config")
        with open(cfg) as f:
            before = f.read()
        for key, value, said in cases:
            with self.subTest(key=key):
                subprocess.run(["git", "-C", self.repo, "config", "--add", key, value], check=True)
                bad, checks, text = self.failing()
                self.assertEqual(bad, ["push-credentials"])
                self.assertIn(said, checks["push-credentials"]["detail"])
                self.assertNotIn(secret, text)
                with open(cfg, "w") as f:
                    f.write(before)
        for key in ("http.proxy", "remote.origin.proxy"):
            subprocess.run(["git", "-C", self.repo, "config", key, "http://proxy.example.org:3128"], check=True)
        self.assertEqual(self.failing()[0], [], "a proxy with no user information holds no credential")

    def test_the_socket_of_git_credential_cache_fails_push_credentials(self):
        """N7: git credential-cache answers on a socket, below the cache directory or ~/.git-credential-cache: one that accepts fails."""
        for rel in (".cache/git/credential/socket", ".git-credential-cache/socket"):
            with self.subTest(rel=rel):
                sock = os.path.join(self.home, rel)
                os.makedirs(os.path.dirname(sock), exist_ok=True)
                agent = FakeAgent(sock, [])
                self.addCleanup(agent.close)
                bad, checks, _ = self.failing()
                agent.close()
                os.remove(sock)
                self.assertEqual(bad, ["push-credentials"])
                self.assertIn(sock + " accepts a connection", checks["push-credentials"]["detail"])
        self.assertEqual(self.failing()[0], [])

    def test_the_gpg_agent_of_another_home_fails_agent_sockets(self):
        """N7: the gpg agent of a home other than ~/.gnupg has its sockets in gnupg/d.HASH/ of the user's run directory: each is an agent socket, and its ssh
        socket is asked for its keys."""
        d = os.path.join(self.sys, "run", "user", "1000", "gnupg", "d.k4x8yz")
        os.makedirs(d)
        for name in ("S.gpg-agent", "S.gpg-agent.extra", "S.gpg-agent.ssh"):
            with self.subTest(name=name):
                sock = os.path.join(d, name)
                agent = FakeAgent(sock, [])
                self.addCleanup(agent.close)
                bad, checks, _ = self.failing()
                agent.close()
                os.remove(sock)
                self.assertEqual(bad, ["agent-sockets"])
                self.assertIn(sock + " accepts a connection", checks["agent-sockets"]["detail"])
        line = self.keypair(os.path.join(self.t, "k", "owner"))
        with open(self.signers, "w") as f:
            f.write('qargi-owner namespaces="git" %s\n' % line)
        sock = os.path.join(d, "S.gpg-agent.ssh")
        # Both doctor runs must get the same reply, independent of whether
        # this long path fits a Unix socket and a server thread answers in time.
        agent = FakeAgent(sock, [self.blob(line)], in_memory=True)
        self.addCleanup(agent.close)
        bad, checks, text = self.failing()
        self.assertEqual(bad, ["agent-sockets", "broker-key-agent"])
        detail = "the agent %s offers a key that %s lists" % (sock, self.signers)
        self.assertIn(detail, checks["broker-key-agent"]["detail"])
        self.assertIn(detail, text)

    def test_a_hosting_login_fails_whatever_it_can_do(self):
        hosts = os.path.join(self.home, ".config", "gh", "hosts.yml")
        os.makedirs(os.path.dirname(hosts))
        with open(hosts, "w") as f:
            f.write("git.example.org:\n    oauth_token: fake\n")
        self.assertEqual(self.failing()[0], ["hosting-login"])
        os.remove(hosts)
        for var in ("GH_TOKEN", "GITHUB_TOKEN", "GITLAB_TOKEN"):
            with self.subTest(var=var):
                os.environ[var] = "fake-read-only-token"
                self.assertEqual(self.failing()[0], ["hosting-login"])
                del os.environ[var]

    def test_the_cloud_clients_logins_fail_cloud_keys(self):
        os.makedirs(os.path.join(self.home, ".config", "anthropic"))
        self.assertEqual(self.failing()[0], ["cloud-keys"])

    def test_the_login_directories_come_from_the_definitions_of_the_runtimes(self):
        """cloud-keys reads resources.logins.config_dirs of every definition, the library's too (even unsealed), and no other directory is named
        in the code: a runtime that names none leaves the check clean, one that names a directory below the configuration adds it."""
        self.assertEqual(self.failing()[0], [])
        pack = os.path.join(self.q, "config", "packs", "providers", "otherrt")
        os.makedirs(pack)
        with open(os.path.join(ROOT, "lib", "providers", "claude-platform.json")) as f:
            doc = json.load(f)
        doc["provider"] = "otherrt"
        doc["resources"]["logins"] = {"config_dirs": ["othercli"]}
        with open(os.path.join(pack, "definition.json"), "w") as f:
            json.dump(doc, f)
        os.makedirs(os.path.join(self.home, ".config", "othercli"))
        self.assertEqual(self.failing()[0], ["cloud-keys"])

    def test_a_readable_private_key_whose_public_half_a_trust_set_lists_fails(self):
        key = os.path.join(self.q, "state", "credentials", "gate")
        line = self.keypair(key)
        self.assertEqual(self.failing("--project", "demo")[0], [], "a key that no trust set lists is the lead's own business")
        os.makedirs(os.path.join(self.repo, ".check-record"))
        with open(os.path.join(self.repo, ".check-record", "allowed_signers"), "w") as f:
            f.write('gate@example namespaces="check-record/1" %s\n' % line)
        bad, checks, _ = self.failing("--project", "demo")
        self.assertEqual(bad, ["trusted-signing-keys"])
        self.assertIn("%s can be read and its public half is in %s" % (key, os.path.join(self.repo, ".check-record", "allowed_signers")), checks["trusted-signing-keys"]["detail"])
        # the grantee key below the state root is allowed, unless a trust set lists it too
        os.remove(key)
        grantee = os.path.join(self.q, "state/credentials/grantee_lead_ed25519")
        gline = self.keypair(grantee)
        self.assertEqual(self.failing("--project", "demo")[0], [])
        with open(self.signers, "a") as f:
            f.write('qargi-owner namespaces="git" %s\n' % gline)
        self.assertEqual(self.failing("--project", "demo")[0], ["trusted-signing-keys"])

    def test_a_trust_set_that_cannot_be_read_is_not_checked(self):
        """N5: a trust set that was not read is never one that lists nothing: the owner signers file or the repository's allowed signers that
        cannot be read (a mode, a link, a special file) or is too large fails broker-key-agent and trusted-signing-keys as "not checked:"."""
        os.chmod(self.signers, 0)
        if not os.access(self.signers, os.R_OK):            # root reads anything: the check is the access
            bad, checks, _ = self.failing()
            self.assertEqual(bad, ["broker-key-agent", "trusted-signing-keys"])
            for fid in bad:
                self.assertIn("not checked: the trust set %s cannot be read (Permission denied)" % self.signers, checks[fid]["detail"])
        os.chmod(self.signers, 0o644)
        with open(self.signers, "w") as f:
            f.write("#" * (64 * 1024 + 1) + "\n")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["broker-key-agent", "trusted-signing-keys"])
        self.assertIn("not checked: the trust set %s cannot be read (it is larger than 65536 bytes)" % self.signers, checks["broker-key-agent"]["detail"])
        with open(self.signers, "w") as f:
            f.write("# no key yet\n")
        self.assertEqual(self.failing()[0], [])
        allowed = os.path.join(self.repo, ".check-record", "allowed_signers")
        os.makedirs(os.path.dirname(allowed))
        os.symlink(os.path.join(self.t, "elsewhere"), allowed)
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["broker-key-agent", "trusted-signing-keys"])
        self.assertIn("not checked: the trust set %s cannot be read" % allowed, checks["trusted-signing-keys"]["detail"])

    def test_the_gate_override_and_the_committed_allowed_signers_are_trust_sets(self):
        """N5: the gate reads its trust set from CHECK_RECORD_TRUST, else from .check-record/ of the base commit: both are compared, the latter as
        HEAD and each local branch commit it, whatever the work tree holds."""
        key = os.path.join(self.q, "state/credentials/gate")
        line = self.keypair(key)
        self.assertEqual(self.failing()[0], [])
        trust = os.path.join(self.t, "trust")
        os.makedirs(trust)
        with open(os.path.join(trust, "allowed_signers"), "w") as f:
            f.write('gate@example namespaces="check-record/1" %s\n' % line)
        os.environ["CHECK_RECORD_TRUST"] = trust
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["trusted-signing-keys"])
        self.assertIn("%s can be read and its public half is in %s" % (key, os.path.join(trust, "allowed_signers")), checks["trusted-signing-keys"]["detail"])
        del os.environ["CHECK_RECORD_TRUST"]
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
        g = lambda *a: subprocess.run(["git", "-C", self.repo] + list(a), check=True, env=env, capture_output=True)  # noqa: E731
        g("commit", "-q", "--allow-empty", "-m", "first")
        g("checkout", "-q", "-b", "side")
        os.makedirs(os.path.join(self.repo, ".check-record"))
        with open(os.path.join(self.repo, ".check-record", "allowed_signers"), "w") as f:
            f.write('gate@example namespaces="check-record/1" %s\n' % line)
        g("add", ".check-record")
        g("commit", "-q", "-m", "trust")
        g("checkout", "-q", "-")
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".check-record")), "the work tree holds no trust set")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["trusted-signing-keys"])
        self.assertIn("%s can be read and its public half is in refs/heads/side:.check-record/allowed_signers" % key, checks["trusted-signing-keys"]["detail"])

        # Only the first parent trusts the key now. The gate still uses it to judge the removal.
        g("checkout", "-q", "side")
        g("rm", ".check-record/allowed_signers")
        g("commit", "-q", "-m", "remove trust")
        for source in ("HEAD^", "refs/heads/side^"):
            if source != "HEAD^":
                g("checkout", "-q", "-")
            bad, checks, _ = self.failing()
            self.assertEqual(bad, ["trusted-signing-keys"])
            self.assertIn("%s can be read and its public half is in %s:.check-record/allowed_signers" % (key, source),
                          checks["trusted-signing-keys"]["detail"])

    def test_a_readable_key_with_no_public_half_cannot_be_compared_and_fails(self):
        """A private key with no NAME.pub beside it is never taken as one that no trust set lists: it is reported (the file is not opened). The
        files of the ssh directory that hold no key (known_hosts*, config, authorized_keys, allowed_signers) are no keys."""
        ssh = os.path.join(self.home, ".ssh")
        os.makedirs(ssh)
        for name in ("known_hosts", "known_hosts.old", "config", "authorized_keys", "allowed_signers"):
            with open(os.path.join(ssh, name), "w") as f:
                f.write("public\n")
        self.assertEqual(self.failing()[0], [], "the files of the ssh directory that hold no key")
        key = os.path.join(self.q, "state/credentials/grantee_lead_ed25519")    # one string: a path is no secret to the scan
        self.keypair(key)
        self.assertEqual(self.failing()[0], [])
        os.remove(key + ".pub")
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["trusted-signing-keys"])
        self.assertIn("%s can be read and has no public half grantee_lead_ed25519.pub to compare with the trust sets" % key, checks["trusted-signing-keys"]["detail"])
        os.chmod(key, 0)
        if not os.access(key, os.R_OK):              # root reads anything: the check is the access
            self.assertEqual(self.failing()[0], [], "a key that cannot be read is not reachable")

    def test_a_marshal_key_or_a_grantee_key_outside_the_state_root_fails_trusted_signing_keys(self):
        """R101 check 4 beside the trust sets: no marshal key can be read (named marshal_*, or with its public half in a marshal signers file of the
        state), and a grantee key lies below the credentials of the state root."""
        key = os.path.join(self.t, "keys/marshal_ed25519")
        self.keypair(key)
        os.environ["CHECK_RECORD_KEY"] = key
        bad, checks, text = self.failing()
        self.assertEqual(bad, ["trusted-signing-keys"])
        self.assertIn("%s can be read and is a marshal key" % key, checks["trusted-signing-keys"]["detail"])
        self.assertIn("fail  managed:trusted-signing-keys (R101 check 4): ", text)
        # a key of another name whose public half a marshal signers file of the state lists is a marshal key too
        other = os.path.join(self.t, "keys", "gate")
        line = self.keypair(other)
        os.environ["CHECK_RECORD_KEY"] = other
        self.assertEqual(self.failing()[0], [], "a key no trust set lists")
        os.makedirs(os.path.join(self.q, "state", "marshal"))
        signers = os.path.join(self.q, "state", "marshal", "demo.signers")
        with open(signers, "w") as f:
            f.write("lead@example %s\n" % line)
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["trusted-signing-keys"])
        self.assertIn("%s can be read and is a marshal key (its public half is in %s)" % (other, signers), checks["trusted-signing-keys"]["detail"])
        # and so is one that the signers of the whole-suite runs list: the marshal key of another host
        runs = signers[:-len(".signers")] + ".suite-signers"
        os.rename(signers, runs)
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["trusted-signing-keys"])
        self.assertIn("%s can be read and is a marshal key (its public half is in %s)" % (other, runs), checks["trusted-signing-keys"]["detail"])
        del os.environ["CHECK_RECORD_KEY"]
        # a grantee key: below the credentials of the state root it is allowed, anywhere else it fails
        grantee = os.path.join(self.q, "state/credentials/grantee_lead_ed25519")
        self.keypair(grantee)
        self.assertEqual(self.failing()[0], [])
        moved = os.path.join(self.t, "keys/grantee_lead_ed25519")
        os.rename(grantee, moved)
        os.rename(grantee + ".pub", moved + ".pub")
        os.environ["CHECK_RECORD_KEY"] = moved
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["trusted-signing-keys"])
        self.assertIn("%s can be read and is a grantee key outside the credentials of the state root" % moved, checks["trusted-signing-keys"]["detail"])

    def test_a_writable_or_fallback_owner_signers_file_fails(self):
        os.chmod(self.signers, 0o666)
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["owner-signers-writable"])
        self.assertIn("mode 666", checks["owner-signers-writable"]["detail"])
        os.chmod(self.signers, 0o644)
        os.chmod(os.path.join(self.sys, "etc", "qargi"), 0o777)
        self.assertEqual(self.failing()[0], ["owner-signers-writable"], "a directory above it that others can write")
        os.chmod(os.path.join(self.sys, "etc", "qargi"), 0o755)
        os.remove(self.signers)
        bad, checks, _ = self.failing()
        self.assertEqual(bad, ["owner-signers-writable"])
        self.assertIn("fallback", checks["owner-signers-writable"]["detail"])

    def test_root_files_an_unprivileged_user_namespace_shows_as_the_overflow_uid_say_so(self):
        """In an unprivileged user namespace root's files are the overflow uid, never 0: the check cannot pass there, and its line says why."""
        other = os.getuid() + 1
        why = D.owner_signers_problem(self.signers, self.sys, other, False)
        self.assertIn("it must be root's", why)
        if os.getuid() != D.overflow_uid():
            self.assertNotIn("overflow uid", why, "an owner that is not the overflow uid gets no hint")
        with mock.patch.object(D, "overflow_uid", lambda: os.getuid()):
            why = D.owner_signers_problem(self.signers, self.sys, other, False)
        self.assertIn("uid %d is the overflow uid" % os.getuid(), why)
        self.assertIn("the sandbox must show root's files as uid 0", why)

    def test_every_id_at_once_fails_and_the_last_line_names_each(self):
        os.makedirs(self.q + "-authority")
        os.makedirs(os.path.join(self.q, "config", "credentials"))
        os.environ.update(GPG_AGENT_INFO="/x", GH_TOKEN="t", GIT_ASKPASS="/bin/true")
        os.makedirs(os.path.join(self.home, ".config", "anthropic"))
        os.chmod(self.signers, 0o666)
        bad, _, text = self.failing()
        self.assertEqual(bad, ["authority-store", "credentials-directory", "agent-sockets", "push-credentials", "hosting-login", "cloud-keys", "owner-signers-writable"])
        self.assertIn("managed: 7 of 11 checks fail: authority-store, credentials-directory, agent-sockets, push-credentials, hosting-login, cloud-keys, owner-signers-writable", text)

    def test_no_credential_file_is_opened(self):
        """Existence and readability only: the content of a credential file is never opened (an agent is asked for public keys, NAME.pub is read)."""
        cred = os.path.join(self.home, ".git-credentials")
        hosts = os.path.join(self.home, ".config", "gh", "hosts.yml")
        key = os.path.join(self.home, ".ssh/id_ed25519")
        os.makedirs(os.path.dirname(hosts))
        for p in (cred, hosts):
            with open(p, "w") as f:
                f.write("secret\n")
        self.keypair(key)
        opened = []
        real_open, real_os_open = open, os.open

        def spy_open(f, *a, **k):
            opened.append(os.fspath(f) if not isinstance(f, int) else f)
            return real_open(f, *a, **k)

        def spy_os_open(f, *a, **k):
            opened.append(os.fspath(f))
            return real_os_open(f, *a, **k)
        with mock.patch("builtins.open", spy_open), mock.patch("os.open", spy_os_open):
            bad = self.failing("--project", "demo")[0]
        self.assertEqual(bad, ["owner-keys", "push-credentials", "hosting-login"])
        for p in (cred, hosts, key):
            self.assertNotIn(p, opened)
        self.assertIn(key + ".pub", opened, "the public half is read to compare it with the trust sets")

    def test_missing_setup_files_are_refused_by_name_and_nothing_is_made(self):
        os.remove(os.path.join(self.q, "config", "agents.json"))
        os.remove(os.path.join(self.q, "state", "sessions.json"))
        before = snapshot(self.q)
        r = subprocess.run([BIN, "doctor", "--managed"], env=dict(os.environ), capture_output=True, text=True, cwd=self.t)
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        self.assertIn("--managed refused: the setup files %s, %s are missing" % (os.path.join(self.q, "config", "agents.json"), os.path.join(self.q, "state", "sessions.json")),
                      r.stderr)
        self.assertIn("nothing was checked", r.stderr)
        self.assertEqual(snapshot(self.q), before, "under --managed the setup makes nothing")
        empty = os.path.join(self.t, "empty")
        r = subprocess.run([BIN, "doctor", "--managed", "--json"], env=dict(os.environ, QARGI_HOME=empty), capture_output=True, text=True, cwd=self.t)
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        for name in ("config/instances.json", "config/agents.json", "state/sessions.json"):
            self.assertIn(os.path.join(empty, name), r.stderr)
        self.assertFalse(os.path.exists(empty), "nothing was made")

    def test_the_command_line_takes_managed_and_reports_each_id(self):
        # Exercise bin/qargi with the same scratch system configuration as managed().
        for name in ("bin", "lib"):
            shutil.copytree(os.path.join(ROOT, name), os.path.join(self.t, name))
        entry = os.path.join(self.t, "lib/doctor.py")
        with open(entry) as f:
            source = f.read()
        self.assertIn("main(sys.argv[1:])", source)
        with open(entry, "w") as f:
            f.write(source.replace("main(sys.argv[1:])", "main(sys.argv[1:], sysroot=%r)" % self.sys))
        r = subprocess.run([os.path.join(self.t, "bin/qargi"), "doctor", "--managed", "--json"], env=dict(os.environ), capture_output=True, text=True, cwd=self.t)
        doc = json.loads(r.stdout)
        self.assertEqual(r.returncode, doc["exit"])
        self.assertEqual([c["name"] for c in doc["checks"]], ["managed:" + i for i in self.IDS])
        self.assertEqual(doc["failing"], [c["name"][len("managed:"):] for c in doc["checks"] if c["status"] == "fail"])


class Command(Base):
    def test_managed_settings_of_the_host_are_a_warning_of_the_program(self):
        """The doctor as it is run, at the places its definition names (here below MANAGED): no file, no warning; a file that lets only managed hooks run, a warning."""
        self.assertEqual(self.lines(self.doctor()[1])["managed-hooks"][0], "ok")
        with open(os.path.join(ROOT, "lib", "providers", "claude-code.json")) as f:
            places = [s["path"] for s in json.load(f)["barrier"]["hook_settings"]["sources"]["managed"] if s.get("os") == sys.platform and "path" in s]
        self.assertTrue(places)
        at = MANAGED + places[0]
        os.makedirs(os.path.dirname(at))
        self.addCleanup(shutil.rmtree, MANAGED)
        with open(at, "w") as f:
            f.write('{"allowManagedHooksOnly": true}')
        rc, out, err = self.doctor()
        self.assertEqual(rc, 0, err)
        status, text = self.lines(out)["managed-hooks"]
        self.assertEqual(status, "warn", text)
        self.assertIn(at, text)
        self.assertEqual(self.doctor("--strict")[0], 1)

    def client_rows(self, out):
        """The client-version rows of the text output, each with its fix lines."""
        return [text for name, text in self.blocks(out) if name == "client-version"]

    def blocks(self, out):
        found = []
        for line in out.splitlines():
            if line.startswith("    ") and found:
                found[-1] = (found[-1][0], found[-1][1] + "\n" + line)
            elif not line.startswith("    "):
                found.append((line.split("  ", 1)[1].split(":", 1)[0], line))
        return found

    def test_client_version_without_a_project_is_a_row_for_each_shipped_client_on_path(self):
        path = self.fakes + os.pathsep + self.farm({"codex"})
        rc, out, err = self.doctor(PATH=path)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.client_rows(out), [], "a client that is not on PATH gives no row without a project")
        exe = os.path.join(self.fakes, "codex")
        script(exe, '#!/bin/sh\n[ "$*" = "--version" ] || exit 2\necho "codex-cli $VERSION_STUB"\n')
        rc, out, err = self.doctor(PATH=path, VERSION_STUB="0.179.0")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.client_rows(out), ["ok  client-version: codex: codex-cli 0.179.0 is the qualified version (dispatch.qualify.client_version)"])
        rc, out, err = self.doctor(PATH=path, VERSION_STUB="0.178.0 (fixture)")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.client_rows(out), ["warn  client-version: codex: %s prints codex-cli 0.178.0 (fixture); qualified is 0.179.0 (dispatch.qualify.client_version); "
                                                 "a run goes on and records both\n    fix: run the qualified client 0.179.0, or qualify this version and change "
                                                 "dispatch.qualify.client_version" % os.path.realpath(exe)])
        rc, out, err = self.doctor(PATH=path, VERSION_STUB="")
        self.assertEqual((rc, self.client_rows(out)), (0, ["unknown  client-version: codex: the version line 'codex-cli' is not NAME VERSION; qualified is 0.179.0"]), err)
        rc, out, _ = self.doctor("--json", "--strict", PATH=path, VERSION_STUB="0.176.0")
        doc = json.loads(out)
        self.assertEqual((rc, doc["warnings"], doc["failures"]), (1, 1, 0))
        self.assertEqual([(c["status"], c["detail"].split(" prints ")[1]) for c in doc["checks"] if c["name"] == "client-version"],
                         [("warn", "codex-cli 0.176.0; qualified is 0.179.0 (dispatch.qualify.client_version); a run goes on and records both")])
        self.assertFalse(any(c["name"] == "codex-version" for c in doc["checks"]), "client-version replaces codex-version")

    def test_client_version_with_a_project_is_a_row_for_each_enabled_runtime_with_a_pin(self):
        path = self.fakes + os.pathsep + self.farm({"codex"})
        lib = os.path.join(os.environ["QARGI_CONF"], "packs", "providers", "libcx")
        os.makedirs(lib)
        self.addCleanup(shutil.rmtree, lib, True)
        with open(os.path.join(ROOT, "lib", "providers", "codex.json")) as f:
            doc = dict(json.load(f), provider="libcx")
        with open(os.path.join(lib, "definition.json"), "w") as f:
            json.dump(doc, f)
        import provider as P
        with open(os.path.join(lib, ".pack.json"), "w") as f:
            json.dump({"kind": "provider", "sealed": True, "sha256": P.tree_hash(lib)}, f)
        self.project(models={"provider": {"local": "claude-code"}})
        rc, out, err = self.doctor("app", PATH=path)
        self.assertEqual(self.client_rows(out), [], "claude-code declares no pin: no row")
        self.project(models={"provider": {"local": "codex"}, "extra_runtimes": {"local": ["libcx", "claude-code"]}})
        _, out, err = self.doctor("app", PATH=path)
        self.assertEqual(self.client_rows(out), ["unknown  client-version: codex: codex is not on PATH; qualified is 0.179.0",
                                                 "unknown  client-version: libcx (library): not asked; a library runtime's command runs only at dispatch, "
                                                 "where the run records its version; qualified is 0.179.0"], err)
        exe = script(os.path.join(self.fakes, "codex"), '#!/bin/sh\necho "$*" >> "$0.calls"\necho "codex-cli 0.180.0"\n')
        _, out, err = self.doctor("app", PATH=path)
        rows = self.client_rows(out)
        # with a project, the program its runs start: a script that is no plain launcher is passed over, as a run of app passes it over
        self.assertTrue(rows[0].startswith("unknown  client-version: codex: no native program for codex of runtime codex; passed over: %s (" % exe), out)
        self.assertTrue(rows[0].endswith("; a run of project app refuses to start it; qualified is 0.179.0"), out)
        self.assertTrue(rows[1].startswith("unknown  client-version: libcx (library): not asked"), out)
        self.assertFalse(os.path.exists(exe + ".calls"), "a program a run would not start is never asked")
        _, out, err = self.doctor(PATH=path)
        self.assertTrue(self.client_rows(out)[0].startswith("warn  client-version: codex: %s prints codex-cli 0.180.0; qualified is 0.179.0" % os.path.realpath(exe)), out)
        with open(exe + ".calls") as f:
            self.assertEqual(f.read().splitlines(), ["--version"], "without a project the program PATH names is asked")

    def test_client_version_with_a_project_asks_the_program_the_owner_pinned(self):
        path = self.fakes + os.pathsep + self.farm({"codex"})
        on_path = script(os.path.join(self.fakes, "codex"), '#!/bin/sh\necho "$*" >> "$0.calls"\necho "codex-cli 0.179.0"\n')
        pin = os.path.join(os.path.realpath(self.t), "pin")
        os.makedirs(pin)
        bash = os.path.join(pin, "bash")
        shutil.copy(os.path.realpath(shutil.which("bash")), bash)
        os.chmod(bash, 0o755)
        pinned = script(os.path.join(pin, "codex-pinned.sh"), '#!/bin/sh\necho "$*" >> "$0.calls"\necho "codex-cli 0.178.0"\n')

        def sha(f):
            with open(f, "rb") as h:
                return hashlib.sha256(h.read()).hexdigest()

        def pin_with(record):
            self.project(models={"provider": {"local": "codex"}, "runtime_exec": {"local": {"codex": record}}})

        record = {"program": bash, "sha256": sha(bash), "script": {"path": pinned, "sha256": sha(pinned)}, "by": "fixture", "at": "2026-12-15T00:00:00Z"}
        pin_with(record)
        rc, out, err = self.doctor("app", PATH=path)
        self.assertEqual((rc, self.client_rows(out)), (0, ["warn  client-version: codex: %s %s prints codex-cli 0.178.0; qualified is 0.179.0 (dispatch.qualify.client_version); "
                                                           "a run goes on and records both\n    fix: run the qualified client 0.179.0, or qualify this version and change "
                                                           "dispatch.qualify.client_version" % (bash, pinned)]), err)
        with open(pinned + ".calls") as f:
            self.assertEqual(f.read().splitlines(), ["--version"], "the pinned program is asked with its script, once")
        self.assertFalse(os.path.exists(on_path + ".calls"), "PATH is not searched while the pin is there")
        _, out, _ = self.doctor(PATH=path)
        self.assertEqual(self.client_rows(out), ["ok  client-version: codex: codex-cli 0.179.0 is the qualified version (dispatch.qualify.client_version)"],
                         "without a project the client on PATH, which differs from the pinned one")
        os.remove(on_path + ".calls")
        with open(pinned, "a") as f:
            f.write("# changed\n")
        rc, out, err = self.doctor("app", PATH=path)
        rows = self.client_rows(out)
        self.assertEqual(rc, 0, err)
        self.assertTrue(rows[0].startswith("unknown  client-version: codex: %s is not the file approved for codex (sha256 " % pinned), rows)
        self.assertTrue(rows[0].endswith("the script: its sha256 differs; a run of project app refuses to start it; qualified is 0.179.0"), rows)
        pin_with(dict(record, program="bin/bash"))
        rc, out, err = self.doctor("app", PATH=path)
        rows = self.client_rows(out)
        self.assertEqual(rc, 0, err)
        self.assertTrue(rows[0].startswith("unknown  client-version: codex: the program pinned for codex in project app cannot be read: "), rows)
        self.assertNotIn("Traceback", err)
        self.assertFalse(os.path.exists(on_path + ".calls"), "a pin that cannot be used never falls back to PATH")

    def test_the_lines_are_status_name_detail_and_exit_is_zero(self):
        rc, out, err = self.doctor()
        self.assertEqual(rc, 0, err)
        for name in ("remove-ipc", "guard", "answers", "members", "instances", "user-agents", "shm", "tools", "git", "gitleaks", "owner-sk", "bwrap", "sandbox", "sandbox-overlay", "install", "window-source", "project-env"):
            self.assertIn(name, self.lines(out))
        for line in out.splitlines():
            if not line.startswith("    "):
                self.assertRegex(line, r"^(ok|warn|unknown|expected)  [a-z-]+: ")

    def test_strict_exits_one_on_a_warning_only(self):
        self.assertEqual(self.doctor("--strict")[0], 0)
        self.assertEqual(self.doctor("--strict", FAKE_IPC="true")[0], 1)
        self.assertEqual(self.doctor(FAKE_IPC="true")[0], 0)

    def test_json(self):
        rc, out, _ = self.doctor("--json", "--strict", FAKE_IPC="true")
        doc = json.loads(out)
        self.assertEqual((rc, doc["exit"], doc["warnings"], doc["strict"]), (1, 1, 1, True))
        self.assertEqual([c["name"] for c in doc["checks"]], ["remove-ipc", "guard", "answers", "members", "instances", "user-agents", "shm", "tools", "git", "gitleaks", "owner-sk", "bwrap", "sandbox", "sandbox-overlay",
                                                             "member-sandbox", "managed-hooks", "member-sandbox-nested", "member-sandbox-leaks", "lead-sandbox", "install", "window-source",
                                                             "verify-environment", "project-env", "client-version"])
        # the client-version row of the hermetic stop that stands for codex on PATH (tests/hermetic.py): it prints no version, which is no warning
        self.assertEqual(doc["checks"][-1]["status"], "unknown")
        self.assertIn("codex: ", doc["checks"][-1]["detail"])
        self.assertIn("did not print its version (exited with status", doc["checks"][-1]["detail"])
        ipc = doc["checks"][0]
        self.assertEqual(ipc["status"], "warn")
        self.assertTrue(any("RemoveIPC=no" in line for line in ipc["fix"]))

    def test_usage_errors_exit_two(self):
        for args in (["--bogus"], ["a", "b"], ["no-such-project"], ["--project"], ["--project", "no-such-project"]):
            rc, out, err = self.doctor(*args)
            self.assertEqual(rc, 2, (args, out, err))
            self.assertEqual(out, "")

    def test_nothing_is_written_to_the_run_parent_or_the_log(self):
        self.orphan("AAAAAA", 5)
        before = tree(self.shm)
        self.doctor("--json")
        self.assertEqual(tree(self.shm), before)
        self.assertFalse(os.path.exists(os.path.join(os.environ["QARGI_STATE"], "audit.log")))

    def test_nothing_is_created_or_changed_on_a_host_that_never_ran_qargi(self):
        """The data directories of qargi are absent (as on a new host): doctor makes none of them, nor their files, and does not change the mode of anything."""
        home = os.path.join(self.t, "home")
        os.makedirs(home)
        conf, state = os.path.join(self.t, "d", "conf"), os.path.join(self.t, "d", "state")
        self.orphan("AAAAAA", 5)                                  # the orphan scan reads the registry of the state directory, which is not there
        for args in ((), ("--json",)):
            before = snapshot(home, conf, state, os.path.join(self.t, "d"))
            rc, out, err = self.doctor(*args, HOME=home, QARGI_CONF=conf, QARGI_STATE=state)
            self.assertEqual(rc, 0, out + err)
            self.assertIn("qargi-run", out)                           # the scan did run
            self.assertEqual(snapshot(home, conf, state, os.path.join(self.t, "d")), before, args)
        self.assertFalse(os.path.lexists(conf) or os.path.lexists(state))

    def test_nothing_is_created_in_the_home_when_no_location_is_named(self):
        """Without QARGI_CONF, QARGI_STATE and QARGI_HOME the data is under HOME/.qargi: doctor leaves HOME as it was (no .qargi, no chmod of it)."""
        home = os.path.join(self.t, "home")
        os.makedirs(home)
        env = {k: v for k, v in self.env.items() if k not in ("QARGI_CONF", "QARGI_STATE", "QARGI_HOME")}
        env["HOME"] = home
        self.orphan("AAAAAA", 5)
        before = snapshot(home)
        r = subprocess.run([BIN, "doctor"], capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("qargi-run", r.stdout)
        self.assertEqual(snapshot(home), before)
        self.assertFalse(os.path.lexists(os.path.join(home, ".qargi")))

    def test_the_conf_and_state_directories_are_left_as_they_are_with_a_project(self):
        """A project is named and the directories exist with modes qargi would not set (755), with a members file but no registry: nothing is created, no mode changes."""
        conf, state = os.environ["QARGI_CONF"], os.environ["QARGI_STATE"]
        os.makedirs(state, exist_ok=True)
        for d in (conf, state):
            os.chmod(d, 0o755)
        self.project()
        with open(os.path.join(conf, "agents.json"), "w") as f:
            json.dump({"schema": 2, "projects": {"app": {}}}, f)
        os.chmod(os.path.join(conf, "agents.json"), 0o644)
        self.orphan("AAAAAA", 5)
        before = snapshot(conf, state, os.environ["HOME"])
        for args in (("app",), ("app", "--json")):
            rc, out, err = self.doctor(*args)
            self.assertEqual(rc, 0, out + err)
            if "--json" not in args:
                self.assertEqual(self.lines(out)["members"], ("ok", "ok  members: app: no member"), out)    # the members were read (none)
            self.assertEqual(snapshot(conf, state, os.environ["HOME"]), before, args)

    def test_a_project_on_a_host_with_no_members_file_makes_none(self):
        """No agents.json: no member is recorded on this host, which the member check says (ok), not that the members could not be read; the file is not made by asking."""
        self.project()
        conf = os.environ["QARGI_CONF"]
        self.assertFalse(os.path.exists(os.path.join(conf, "agents.json")))
        rc, out, err = self.doctor("app")
        self.assertEqual(rc, 0, out + err)
        status, text = self.lines(out)["members"]
        self.assertEqual(status, "ok", out)
        self.assertIn("no member is recorded on this host", text, out)
        self.assertNotIn("could not be read", out)
        rc, out, err = self.doctor("app", "--json")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("no member is recorded on this host", out)
        self.assertNotIn("could not be read", out)
        self.assertFalse(os.path.exists(os.path.join(conf, "agents.json")))
        self.assertFalse(os.path.exists(os.path.join(conf, "instances.json")))

    def test_help_describes_it(self):
        r = subprocess.run([BIN, "doctor", "--help"], capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, 0)
        for word in ("--strict", "--json", "QARGI_BUSCTL", "RemoveIPC", "remove-ipc.conf", "project-env", "qargi env check",
                     "--managed", "--stored", "IdentityAgent", "/etc/ssh/ssh_config", "selected by Include", "first parents",
                     "GIT_SSL_KEY", "GIT_SSL_CERT", "GIT_PROXY_SSL_KEY", "http.proxysslkey", "https_proxy"):
            self.assertIn(word, " ".join(r.stdout.split()), word)


if __name__ == "__main__":
    unittest.main()

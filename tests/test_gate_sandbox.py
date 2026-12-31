#!/usr/bin/env python3
"""lib/gate_sandbox.py: the step sandbox of check-record/1 (spec 6.3, 6.4). Unit tests of the profiles (the built-in sha256 values and the
spec's `build` example, every refusal rule), the step environment, the bwrap command line of the view, the probes' switches, and the `none`
runner. Live tests run steps under bwrap and look from inside: they skip, saying why, when this host cannot set the sandbox up.
Run: python3 tests/test_gate_sandbox.py"""
import os
# hermetic removes QARGI_*, this test-only switch included.
REQUIRE = os.environ.get("QARGI_TEST_REQUIRE_SANDBOX") == "1"
import hermetic  # noqa: E402,F401  (before anything else: scrubs the caller's environment)
import ctypes, fcntl, io, json, pty, re, select, shutil, signal, socket, subprocess, sys, tempfile, threading, time, unittest, uuid
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import gate_sandbox as G  # noqa: E402

NONE_SHA = "e0f4ffffdc359d08112fb67a09518d70567589025308356e9b83ab89fbc5c9fe"
DEFAULT_SHA = "aa0e0418cd815b7c944d3867bbac32955381b8f62da30f0f14046e976fc8afac"
TERMINAL_SHA = "013d356fac1db3d3f8d953afef435a206e338ca42f618763715f63b99e93b843"
BUILD = (b'{"binds":[{"mode":"ro","path":"/opt/toolchain"},{"mode":"overlay","path":"/var/cache/build"}],"env":{"pass":["TZ"],'
         b'"set":[{"name":"LANG","value":"C.UTF-8"}]},"id":"build","network":"loopback","schema":"check-record-sandbox/1","unshare":["ipc","net","pid"]}')
BUILD_SHA = "24a3a036f40cea409ca9b8ce1ddba58e15a205555a601772fb181381109fe036"
FIX_NAMES = ["FIX_CACHE", "FIX_GID", "FIX_GONE", "FIX_HARNESS_PID", "FIX_HOME", "FIX_KEY", "FIX_LEDGER", "FIX_PORT", "FIX_PROFILES", "FIX_REPO",
             "FIX_SECRET", "FIX_SOCK", "FIX_T1", "FIX_T2", "FIX_T3", "FIX_UID"]
FIX_SHA = "569d11e4ea606c12f78748ccbcaf9352c45a6117594cdbc477d2d0b42c8674a3"
SYS_PATH = "/usr/bin:/bin"
# hermetic: allow tmp,lock (the expose roots: profile text the parser judges; the live tests write under them only in a directory they make)
RUN, VAR_RUN, TMP = "/run", "/var/run", "/tmp"
# How the helper reads a wait status, for a test that replaces its os module.
WAIT_STATUS = {n: getattr(os, n) for n in ("WIFEXITED", "WEXITSTATUS", "WIFSTOPPED", "WSTOPSIG", "WTERMSIG")}
# Shell text for a live sandbox, also of tests/test_member_sandbox.py. ENDED_ORPHAN exits 9 when an orphan that ended stays there while the
# call runs. MANY_ORPHANS does so for 200 of them, then starts 100 that end around the time the script does.
ENDED_ORPHAN = """pid=$( (sleep 0.2 >/dev/null 2>&1 & echo $!) )
n=0; while test -e "/proc/$pid"; do n=$((n + 1)); test $n -lt 100 || exit 9; sleep 0.05; done
"""
MANY_ORPHANS = """for i in $(seq 200); do (true &); done
n=0; while grep -qs ') Z ' /proc/[0-9]*/stat; do n=$((n + 1)); test $n -lt 100 || exit 9; sleep 0.05; done
for i in $(seq 100); do (sleep 0.0$((i % 10)) >/dev/null 2>&1 &); done
"""


class Held(threading.Thread):
    """Holds a process that a sandboxed command left behind on its way out, as a debugger on the host can: killed, but with its files and locks
    still open. script(d) is the command: it takes the lock d/lock, leaves a process that holds it, and ends when that one is traced. The process
    is let go secs seconds after the kill, or by let_go(). Also of tests/test_member_sandbox.py."""

    def __init__(self, d, secs=None):
        super().__init__(daemon=True)
        self.d, self.secs, self.go, self.error = str(d), secs, threading.Event(), None
        self.nap = "4300.%d" % int.from_bytes(os.urandom(4), "big")                                # this test's own among all of the host
        self.script = ('exec 9>"%s/lock"; flock 9 || exit 1; sleep %s </dev/null >/dev/null 2>&1 &\n'
                       'n=0; while test ! -e "%s/traced"; do n=$((n + 1)); test $n -lt 600 || exit 1; sleep 0.05; done') % (self.d, self.nap, self.d)
        self.start()

    def find(self):
        for n in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open("/proc/%s/cmdline" % n, "rb") as f:
                    if f.read() == b"sleep\0%s\0" % self.nap.encode():
                        return int(n)
            except OSError:
                pass

    def run(self):
        ptrace = ctypes.CDLL(None, use_errno=True).ptrace
        ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
        end = time.monotonic() + 30
        while not (pid := self.find()):
            if time.monotonic() > end:
                self.error = "the process did not start"
                return
            time.sleep(0.02)
        if ptrace(0x4206, pid, None, 0x40):                                                        # PTRACE_SEIZE, PTRACE_O_TRACEEXIT
            self.error = "a process cannot be traced on this host: " + os.strerror(ctypes.get_errno())
        with open(os.path.join(self.d, "traced"), "w"):
            pass
        if not self.error:
            os.waitpid(pid, 0x40000000)                                                            # __WALL: the stop at its exit
            self.go.wait(self.secs)
            ptrace(17, pid, None, None)                                                            # PTRACE_DETACH

    def let_go(self, test):
        """-> whether the lock was free when the call returned."""
        free = lock_free(self.d)
        self.go.set()
        self.join(60)
        if self.error and "traced" in self.error and not REQUIRE:
            test.skipTest(self.error)
        test.assertEqual((self.error, self.is_alive()), (None, False))
        return free


def lock_free(d):
    with open(os.path.join(d, "lock")) as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


def one_second_for_the_dead(helper_command=G.helper_command):
    """The helper with a deadline of one second for what it killed."""
    def command(*args, **kwargs):
        *head, source = helper_command(*args, **kwargs)
        assert source.count("time.monotonic() + %d\n" % G.GONE_SECS) == 1
        return [*head, source.replace("time.monotonic() + %d\n" % G.GONE_SECS, "time.monotonic() + 1\n")]
    return mock.patch.object(G, "helper_command", command)


def prof(binds=(), passed=(), sets=(), pid="p", network="loopback", unshare=("ipc", "net", "pid"), expose=None):
    """The canonical bytes of a profile built from the arguments (expose None: no expose key at all)."""
    obj = {"schema": G.SCHEMA, "id": pid, "network": network, "unshare": list(unshare), "binds": [dict(mode=m, path=p) for m, p in binds],
           "env": {"pass": list(passed), "set": [dict(name=n, value=v) for n, v in sets]}}
    if expose is not None:
        obj["expose"] = list(expose)
    return G.profile_bytes(obj)


def gate_vars(step="a", pins="/nonexistent"):
    return {"GATE_COMMIT": "c" * 40, "GATE_TREE": "t" * 40, "GATE_BASE": "root", "GATE_FROM": "", "GATE_PINS": pins, "GATE_ENV": "none",
            "GATE_STEP": step}


class Builtins(unittest.TestCase):
    def test_the_spec_sha256_values(self):
        self.assertEqual(G.sha256(G.NONE_BYTES), NONE_SHA)
        self.assertEqual(G.sha256(G.DEFAULT_BYTES), DEFAULT_SHA)
        self.assertEqual(G.sha256(BUILD), BUILD_SHA)
        b = G.parse_profile(BUILD, "build")
        self.assertEqual(G.MS.canonical_json(b), BUILD)
        self.assertEqual(G.overlay_binds(b), ["/var/cache/build"])

    def test_the_terminal_field_makes_another_profile(self):
        self.assertEqual(G.sha256(G.TERMINAL_BYTES), TERMINAL_SHA)
        self.assertEqual(G.profile_bytes(G.parse_profile(G.TERMINAL_BYTES)), G.TERMINAL_BYTES)
        plain = json.loads(G.TERMINAL_BYTES)
        del plain["terminal"]
        self.assertEqual(plain, dict(json.loads(G.DEFAULT_BYTES), id="terminal"))
        for bad, why in (({"terminal": "host"}, "terminal is not private"), ({"terminal": ""}, "terminal is not private"),
                         ({"terminal": True}, "terminal is not private"), ({"terminal": "private", "tty": "x"}, "fields")):
            with self.assertRaisesRegex(G.Refused, why):
                G.parse_profile(G.MS.canonical_json(dict(json.loads(G.DEFAULT_BYTES), **bad)))
        with self.assertRaisesRegex(G.Refused, "none has no terminal"):
            G.parse_profile(G.MS.canonical_json(dict(json.loads(G.NONE_BYTES), terminal="private")))

    def test_the_harness_profile_fix(self):
        data = prof(passed=FIX_NAMES, pid="fix")
        self.assertEqual(G.sha256(data), FIX_SHA)
        G.parse_profile(data, "fix")

    def test_the_builtins_parse(self):
        self.assertEqual(G.parse_profile(G.NONE_BYTES)["network"], "host")
        self.assertEqual(G.parse_profile(G.DEFAULT_BYTES)["unshare"], ["ipc", "net", "pid"])

    def test_an_absent_or_empty_expose_keeps_every_sha256(self):
        for data, sha in ((G.NONE_BYTES, NONE_SHA), (G.DEFAULT_BYTES, DEFAULT_SHA), (BUILD, BUILD_SHA), (prof(passed=FIX_NAMES, pid="fix"), FIX_SHA)):
            obj = json.loads(data)
            self.assertEqual(G.expose_paths(G.parse_profile(data)), [])
            self.assertEqual(G.profile_bytes(dict(obj, expose=[])), data)
            self.assertEqual(G.sha256(G.profile_bytes(dict(obj, expose=[]))), sha)
            self.assertEqual(G.profile_bytes(obj), data)
        self.assertEqual(prof(expose=[]), prof())
        with_expose = prof(expose=[RUN + "/a", TMP + "/b"])
        self.assertIn(('"expose":["%s/a","%s/b"],"id":' % (RUN, TMP)).encode(), with_expose)        # in the canonical form, sorted with the keys
        self.assertEqual(G.MS.canonical_json(G.parse_profile(with_expose)), with_expose)
        self.assertNotEqual(G.sha256(with_expose), G.sha256(prof()))                               # and covered by the sha256
        self.assertNotEqual(G.sha256(with_expose), G.sha256(prof(expose=[RUN + "/a"])))


class Refusals(unittest.TestCase):
    def refused(self, data, file_id=None, why=""):
        with self.assertRaises(G.Refused) as c:
            G.parse_profile(data, file_id)
        self.assertIn(why, str(c.exception))
        return str(c.exception)

    def test_non_canonical(self):
        good = prof()
        G.parse_profile(good)
        self.refused(good.replace(b'"id":', b'"id": '), why="canonical")
        self.refused(good + b"\n", why="canonical")
        self.refused(b'{"id":"p",' + good[1:].replace(b',"id":"p"', b""), why="canonical")   # keys out of order
        self.refused(good.replace(b'"network":"loopback"', b'"network":"loopback","network":"loopback"'), why="repeats")
        self.refused(good.replace(b'"binds":[]', b'"binds":1'), why="number")
        self.refused(good.replace(b'"id":"p"', b'"id":"\xc3\xa9"'), why="not JSON")
        self.refused(b"[]", why="fields")

    def test_fields_and_types(self):
        obj = json.loads(prof())
        for k in G.FIELDS:
            o = dict(obj)
            del o[k]
            self.refused(G.MS.canonical_json(o), why="fields")
        self.refused(G.MS.canonical_json(dict(obj, extra=[])), why="fields")
        self.refused(G.MS.canonical_json(dict(obj, schema="check-record-sandbox/2")), why="schema")
        self.refused(G.MS.canonical_json(dict(obj, id=True)), why="id")
        self.refused(G.MS.canonical_json(dict(obj, id="a b")), why="id")
        self.refused(G.MS.canonical_json(dict(obj, id="x" * 65)), why="id")
        self.refused(G.MS.canonical_json(dict(obj, network="none")), why="network")
        self.refused(G.MS.canonical_json(dict(obj, env={"pass": []})), why="env")
        self.refused(G.MS.canonical_json(dict(obj, env={"pass": [], "set": [{"name": "A"}]})), why="env.set")
        self.refused(G.MS.canonical_json(dict(obj, binds=[{"mode": "rw", "path": "/opt/x"}])), why="mode")
        self.refused(G.MS.canonical_json(dict(obj, binds=[{"mode": "ro", "path": "/opt/x", "x": "y"}])), why="mode, path")
        self.refused(prof(), "q", why="file name")

    def test_unshare(self):
        self.refused(prof(unshare=("ipc", "net")), why="pid")                          # T12
        self.refused(prof(unshare=("net", "ipc", "pid")), why="sorted")
        self.refused(prof(unshare=("ipc", "ipc", "net", "pid")), why="distinct")
        self.refused(prof(unshare=("mnt", "net", "pid")), why="names")
        self.refused(prof(unshare=("ipc", "pid")), why="loopback")                     # T13
        self.refused(prof(network="host"), why="host network")
        self.refused(prof(network="host", unshare=("pid",)), why="host network")      # no sandboxed profile has the host network
        self.refused(prof(network="host", unshare=("ipc", "pid"), pid="default"), "default", why="host network")
        G.parse_profile(prof(unshare=("cgroup", "ipc", "net", "pid", "uts")))
        G.parse_profile(G.NONE_BYTES)                                                  # none runs no sandbox: it keeps host

    def test_expose(self):
        a, b = RUN + "/a", RUN + "/b"
        G.parse_profile(prof(expose=[a]))
        G.parse_profile(prof(expose=[a, a + "b", TMP + "/x", VAR_RUN + "/y"]))         # a prefix is not a parent
        G.parse_profile(prof(expose=[RUN + "/user/1000/sock"]))                       # whether the runtime directory is a root is the run's to say
        self.refused(prof().replace(b'"id":', b'"expose":[],"id":'), why="canonical")   # an empty expose is left out, never written
        self.refused(prof(expose=[b, a]), why="sorted")
        self.refused(prof(expose=[a, a]), why="nested")
        self.refused(prof(expose=[a, a + "/b"]), why="nested")
        self.refused(prof(binds=[("ro", a)], expose=[a + "/b"]), why="nested")
        self.refused(prof(binds=[("ro", a + "/b")], expose=[a]), why="nested")
        self.refused(prof(binds=[("ro", a)], expose=[a]), why="nested")
        for p, why in (("run/x", "absolute"), ("/", "is /"), (a + "/", "ends in /"), (RUN + "/../etc", ".."), (RUN + "/./x", "."),
                       (RUN + "//x", "//"), (RUN + "/a b", "0x21"), (RUN + "/é", "0x21")):
            self.assertIn("an expose path", self.refused(prof(expose=[p]), why=why))
        for root in (RUN, VAR_RUN, TMP):
            self.refused(prof(expose=[root]), why="whole root")
        self.refused(prof(expose=[RUN + "/x%02d" % i for i in range(17)]), why="16")
        G.parse_profile(prof(expose=[RUN + "/x%02d" % i for i in range(16)]))
        self.refused(prof(expose=[None]), why="list of paths")
        self.refused(prof().replace(b'"id":', ('"expose":"%s","id":' % a).encode()), why="list of paths")
        self.refused(G.profile_bytes(dict(json.loads(G.NONE_BYTES), expose=[a])), why="none")

    def test_bind_paths(self):
        for p, why in (("opt/x", "absolute"), ("/", "is /"), ("/opt/x/", "ends in /"), ("/opt/../x", ".."), ("/opt/./x", "."),
                       ("/opt//x", "//"), ("/opt/a b", "0x21"), ("/opt/\t", "0x21"), ("/opt/\u00e9", "0x21")):
            self.refused(prof(binds=[("ro", p)]), why=why)
        self.refused(prof(binds=[("ro", "/opt/a"), ("ro", "/opt/a")]), why="nested")
        self.refused(prof(binds=[("ro", "/opt/a"), ("overlay", "/opt/a/b")]), why="nested")
        self.refused(prof(binds=[("ro", "/opt/b"), ("ro", "/opt/a")]), why="sorted")
        G.parse_profile(prof(binds=[("ro", "/opt/a"), ("ro", "/opt/ab")]))           # a prefix is not a parent

    def test_env(self):
        self.refused(prof(passed=["1X"]), why="match")
        self.refused(prof(passed=["X" * 65]), why="match")
        self.refused(prof(sets=[("X", "a\tb")]), why="0x20")
        self.refused(prof(sets=[("X", "\u00e9")]), why="0x20")
        self.refused(prof(sets=[("X", "a" * 4097)]), why="4096")
        G.parse_profile(prof(sets=[("X", "a" * 4096)]))
        self.refused(prof(passed=["A%02d" % i for i in range(17)]), why="16")                  # T23
        G.parse_profile(prof(passed=["A%02d" % i for i in range(16)]))
        self.refused(prof(passed=["A", "A"]), why="twice")
        self.refused(prof(passed=["A"], sets=[("A", "1")]), why="both")
        self.refused(prof(sets=[("A", "1"), ("A", "2")]), why="twice")
        self.refused(prof(passed=["B", "A"]), why="sorted")
        self.refused(prof(sets=[("B", "1"), ("A", "2")]), why="sorted")
        # hermetic: allow lock (variable names a profile may not name, no path is used)
        for bad in ("HOME", "TMPDIR", "GATE_LEDGER", "SSH_AUTH_SOCK", "XDG_RUNTIME_DIR", "GATE_X", "GIT_DIR", "CHECK_RECORD_KEY"):   # T22
            self.refused(prof(passed=[bad]), why="forbidden")
            self.refused(prof(sets=[(bad, "1")]), why="forbidden")
        self.refused(prof(passed=["PATH"]), why="PATH")
        G.parse_profile(prof(sets=[("PATH", "/usr/bin:/bin")]))

    def test_env_is_covered_by_the_sha256(self):                                                   # T21
        self.assertNotEqual(G.sha256(prof(sets=[("X", "1")])), G.sha256(prof(sets=[("X", "2")])))


class Load(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def put(self, name, data):
        with open(os.path.join(self.d, name), "wb") as f:
            f.write(data)

    def test_none_is_built_in_and_its_file_is_refused(self):
        p, data, sha = G.load_profile("none", self.d)
        self.assertEqual((p["id"], data, sha), ("none", G.NONE_BYTES, NONE_SHA))
        self.put("none.json", G.NONE_BYTES)                                                       # T16
        with self.assertRaises(G.Refused):
            G.load_profile("none", self.d)

    def test_terminal_built_in_or_replaced(self):
        self.assertEqual(G.load_profile("terminal", self.d)[1], G.TERMINAL_BYTES)
        data = prof(pid="terminal")
        self.put("terminal.json", data)
        self.assertEqual(G.load_profile("terminal", self.d)[1], data)

    def test_default_built_in_or_replaced(self):
        self.assertEqual(G.load_profile("default", self.d)[2], DEFAULT_SHA)
        self.assertEqual(G.load_profile("default", None)[2], DEFAULT_SHA)
        data = prof(binds=[("ro", "/opt/x")], pid="default")
        self.put("default.json", data)
        self.assertEqual(G.load_profile("default", self.d)[2], G.sha256(data))                    # T02: the file replaces the built-in

    def test_unknown_mismatched_and_bad_files(self):
        with self.assertRaises(G.Refused):
            G.load_profile("nosuch", self.d)                                                       # T18: never another profile
        self.put("a.json", prof(pid="b"))
        with self.assertRaises(G.Refused):
            G.load_profile("a", self.d)                                                            # T17
        os.mkdir(os.path.join(self.d, "dir.json"))
        with self.assertRaises(G.Refused):
            G.load_profile("dir", self.d)
        for bad in ("../x", "", "a/b", "x" * 65):
            with self.assertRaises(G.Refused):
                G.load_profile(bad, self.d)
        self.put("ok.json", prof(pid="ok"))
        self.assertEqual(G.load_profile("ok", self.d)[0]["id"], "ok")


class RunChecks(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp())
        self.home = os.path.join(self.d, "home")
        self.ledger = os.path.join(self.d, "ledger")
        for p in (self.home, self.ledger, os.path.join(self.home, "tool"), os.path.join(self.d, "opt")):
            os.makedirs(p)

    def tearDown(self):
        shutil.rmtree(self.d)

    def check(self, path, protected=()):
        G.check_bind_paths(G.parse_profile(prof(binds=[("ro", path)])), self.home, list(protected))

    def test_home_and_its_ancestors_are_refused_inside_is_not(self):
        for p in (self.home, self.d):
            with self.assertRaises(G.Refused):
                self.check(p)
        self.check(os.path.join(self.home, "tool"))                                               # Z03 binds a directory inside $HOME

    def test_protected_paths(self):                                                                # T14
        prot = G.protected_paths(key_file=os.path.join(self.d, "keys", "k"), ledger=self.ledger)
        self.assertEqual(prot, [os.path.join(self.d, "keys"), self.ledger])
        for p in (self.ledger, os.path.join(self.ledger, "x"), os.path.join(self.d, "keys")):
            with self.assertRaises(G.Refused):
                self.check(p, prot)
        with self.assertRaises(G.Refused):
            G.check_bind_paths(G.parse_profile(prof(binds=[("ro", self.d)])), "/nonexistent-home", prot)   # contains the ledger
        self.check(os.path.join(self.d, "opt"), prot)

    def test_a_symlink_is_resolved(self):
        link = os.path.join(self.d, "opt", "link")
        os.symlink(self.ledger, link)
        with self.assertRaises(G.Refused):
            self.check(link, [self.ledger])
        os.symlink(self.d, os.path.join(self.d, "opt", "up"))
        with self.assertRaises(G.Refused):
            self.check(os.path.join(self.d, "opt", "up"))                                          # an ancestor of $HOME through a link

    def test_expose_paths_need_the_run(self):
        # The test's own runtime directory is the only root: the test directory may lie under a fixed root (where TMPDIR is) as well.
        with mock.patch.object(G, "EXPOSE_ROOTS", ()):
            self.expose_paths_need_the_run()
        for root in (RUN, VAR_RUN, TMP):                                                           # the fixed roots, with no runtime directory
            G.check_bind_paths(G.parse_profile(prof(expose=[root + "/qargi-gate-test-absent"])), None, [], xdg_runtime_dir="")

    def expose_paths_need_the_run(self):
        xdg = os.path.join(self.d, "xdg")                     # the runtime directory: an expose root and a protected path
        os.makedirs(os.path.join(xdg, "ledger"))
        os.makedirs(os.path.join(xdg, "home"))
        os.symlink(os.path.join(self.d, "opt"), os.path.join(xdg, "out"))
        os.symlink(os.path.join(xdg, "ledger"), os.path.join(xdg, "led"))
        prot = G.protected_paths(ledger=os.path.join(xdg, "ledger"), xdg_runtime_dir=xdg)

        def check(path, home="/nonexistent-home", xdg_dir=xdg):
            G.check_bind_paths(G.parse_profile(prof(expose=[path])), home, prot, xdg_runtime_dir=xdg_dir)

        def refused(path, why, **kw):
            with self.assertRaises(G.Refused) as c:
                check(path, **kw)
            self.assertIn(why, str(c.exception))
        check(os.path.join(xdg, "sock"))                                                           # inside the runtime directory: allowed
        check(os.path.join(xdg, "home", "x"), home=os.path.join(xdg, "home"))                     # inside $HOME, as for a bind
        refused(xdg, "does not lie under")                                                         # the runtime directory itself
        refused(self.d, "does not lie under")                                                      # and what contains it
        refused(os.path.join(xdg, "ledger"), "protected")
        refused(os.path.join(xdg, "ledger", "x"), "protected")
        refused(os.path.join(xdg, "led"), "protected")                                             # a link to a protected path
        refused(os.path.join(xdg, "out"), "does not lie under")                                    # a link out of the roots
        refused(os.path.join(xdg, "home"), "$HOME", home=os.path.join(xdg, "home"))
        refused(os.path.join(xdg, "sock"), "does not lie under", xdg_dir="")                       # no runtime directory: no such root
        for outside in ("/var/tmp/x", "/srv/x", "/etc/x"):
            refused(outside, "does not lie under")
        inner = TMP + "/qargi-gate-test-absent/xdg"                                                # a runtime directory under another root
        prot2 = G.protected_paths(xdg_runtime_dir=inner)
        G.check_bind_paths(G.parse_profile(prof(expose=[inner + "/s"])), None, prot2, xdg_runtime_dir=inner)
        for bad in (inner, os.path.dirname(inner)):                                                # it, or a path that contains it
            with self.assertRaises(G.Refused):
                G.check_bind_paths(G.parse_profile(prof(expose=[bad])), None, prot2, xdg_runtime_dir=inner)

    def test_expose_paths_exist(self):
        xdg = os.path.join(self.d, "xdg")
        os.makedirs(xdg)
        sock = socket.socket(socket.AF_UNIX)
        self.addCleanup(sock.close)
        sock.bind(os.path.join(xdg, "sock"))
        os.symlink(os.path.join(xdg, "gone"), os.path.join(xdg, "dangling"))
        os.makedirs(os.path.join(xdg, "dir"))
        G.check_binds_exist(G.parse_profile(prof(expose=[os.path.join(xdg, "dir"), os.path.join(xdg, "sock")])))   # a directory, a socket
        for bad in ("gone", "dangling"):
            with self.assertRaises(G.Refused):
                G.check_binds_exist(G.parse_profile(prof(expose=[os.path.join(xdg, bad)])))

    def test_binds_exist(self):                                                                    # T26
        G.check_binds_exist(G.parse_profile(prof(binds=[("ro", os.path.join(self.d, "opt"))])))
        with self.assertRaises(G.Refused):
            G.check_binds_exist(G.parse_profile(prof(binds=[("ro", os.path.join(self.d, "gone"))])))
        open(os.path.join(self.d, "file"), "w").close()
        with self.assertRaises(G.Refused):
            G.check_binds_exist(G.parse_profile(prof(binds=[("ro", os.path.join(self.d, "file"))])))

    def test_uid_0_is_refused_under_a_sandbox_only(self):                                          # T24
        with mock.patch.object(G.os, "getuid", return_value=0):
            with self.assertRaises(G.Refused):
                G.refuse_root(G.parse_profile(G.DEFAULT_BYTES))
            G.refuse_root(G.parse_profile(G.NONE_BYTES))
        G.refuse_root(G.parse_profile(G.DEFAULT_BYTES)) if os.getuid() else None

    def test_overlay_switch_refuses_and_names_no_other_bind(self):
        with mock.patch.dict(os.environ, {G.NO_OVERLAY_SWITCH: "1"}):
            ok, why = G.probe_overlay(self.d)
            self.assertFalse(ok)
            self.assertIn("test only", why)
            self.assertEqual(sorted(os.listdir(self.d)), ["home", "ledger", "opt"], "the forced probe makes nothing")
            p = G.parse_profile(prof(binds=[("overlay", os.path.join(self.d, "opt"))]))
            with mock.patch.object(G, "probe_namespaces", return_value=(True, "")):
                with self.assertRaises(G.Refused) as c:
                    G.check_available(p, self.d)
            self.assertIn("cannot overlay", str(c.exception))
            self.assertIn("no other bind", str(c.exception))
            with mock.patch.object(G, "probe_namespaces", return_value=(True, "")):
                G.check_available(G.parse_profile(prof(binds=[("ro", os.path.join(self.d, "opt"))])), self.d)   # no overlay, no overlay probe

    def test_no_bwrap_is_refused_and_none_needs_nothing(self):                                     # T19, the qargi way
        with mock.patch.dict(os.environ, {"QARGI_BWRAP": os.path.join(self.d, "no-bwrap")}):
            self.assertIsNone(G.find_bwrap())
            with self.assertRaises(G.Refused):
                G.check_available(G.parse_profile(G.DEFAULT_BYTES), self.d)
            G.check_available(G.parse_profile(G.NONE_BYTES), self.d)

    def test_a_bwrap_that_fails_is_refused(self):
        fake = os.path.join(self.d, "bwrap")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\necho 'bwrap: setting up uid map: Permission denied' >&2\nexit 1\n")
        os.chmod(fake, 0o755)
        with mock.patch.dict(os.environ, {"QARGI_BWRAP": fake}):
            with self.assertRaises(G.Refused) as c:
                G.check_available(G.parse_profile(G.DEFAULT_BYTES), self.d)
        self.assertIn("uid map", str(c.exception))

    def test_a_bwrap_that_runs_without_namespaces_is_refused(self):
        """A fake that runs the helper on the host: the helper finds itself uncontained and says so."""
        fake = os.path.join(self.d, "bwrap")
        with open(fake, "w") as f:
            f.write('#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done; shift; exec "$@"\n')
        os.chmod(fake, 0o755)
        ok, why = G.probe_namespaces(bwrap=fake)
        self.assertFalse(ok)
        self.assertTrue(why, why)


class LinkedWorktree(unittest.TestCase):
    """--repo a linked worktree (L6): the main working tree beside the common git directory is a protected path, hidden in the view by a
    tmpfs of its own wherever it lies, and no bind may lie inside it. gate.Repo finds it with git worktree list; a bare main has none."""

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)
        self.main, self.wt = os.path.join(self.d, "main"), os.path.join(self.d, "wt")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null"]
        subprocess.run(git + ["init", "-q", self.main], check=True)
        subprocess.run(git + ["-C", self.main, "commit", "-q", "--allow-empty", "-m", "one"], check=True)
        subprocess.run(git + ["-C", self.main, "worktree", "add", "-q", "--detach", self.wt], check=True)
        self.bare, self.bwt = os.path.join(self.d, "bare.git"), os.path.join(self.d, "bwt")
        subprocess.run(git + ["clone", "-q", "--bare", self.main, self.bare], check=True)
        subprocess.run(git + ["-C", self.bare, "worktree", "add", "-q", "--detach", self.bwt], check=True)
        for n in ("home", "priv/clone/.git", "priv/home", "priv/tmp", "priv/pins"):
            os.makedirs(os.path.join(self.d, n))
        import gate
        self.gate = gate

    def test_repo_finds_the_main_working_tree(self):
        r = self.gate.Repo(self.wt)
        self.assertEqual((r.top, r.main_top, r.common), (self.wt, self.main, os.path.join(self.main, ".git")))
        r = self.gate.Repo(self.main)
        self.assertEqual((r.top, r.main_top), (self.main, self.main))
        r = self.gate.Repo(self.bwt)
        self.assertEqual((r.top, r.main_top, r.common), (self.bwt, None, self.bare))
        self.assertIsNone(self.gate.Repo(self.bare).main_top)

    def protected(self, main_worktree):
        return G.protected_paths(private_dir=os.path.join(self.d, "priv"), repo_worktree=self.wt, common_git_dir=os.path.join(self.main, ".git"),
                                 main_worktree=main_worktree)

    def test_the_main_working_tree_is_protected(self):
        prot = self.protected(self.main)
        self.assertIn(self.main, prot)
        os.makedirs(os.path.join(self.main, "tool"))
        with self.assertRaises(G.Refused) as c:
            G.check_bind_paths(G.parse_profile(prof(binds=[("ro", os.path.join(self.main, "tool"))])), os.path.join(self.d, "home"), prot)
        self.assertIn("protected path %s" % self.main, str(c.exception))
        self.assertEqual(self.protected(self.wt), self.protected(None))           # not a linked worktree: nothing more

    def test_every_worktree_of_the_list_is_protected(self):
        self.assertEqual(self.gate.Repo(self.main).worktrees, [self.main, self.wt])
        self.assertEqual(self.gate.Repo(self.wt).worktrees, [self.main, self.wt])
        self.assertEqual(self.gate.Repo(self.bwt).worktrees, [self.bare, self.bwt])
        self.assertIn(self.wt, G.protected_paths(repo_worktree=self.main, worktrees=self.gate.Repo(self.main).worktrees))

    def test_the_view_hides_it_wherever_it_lies(self):
        """With no shared area and no home above it (mocked: where the test directory lies would otherwise hide it), the main working
        tree gets a tmpfs of its own; without main_worktree it would stay visible."""
        if G.inside(self.d, "/dev"):
            self.skipTest("the temporary directory is below /dev, which the view replaces as a whole")
        priv = os.path.join(self.d, "priv")
        pw = mock.Mock(pw_dir=os.path.join(self.d, "home"))

        def hidden(main_worktree):
            view = G.View(os.path.join(priv, "clone"), os.path.join(priv, "home"), os.path.join(priv, "tmp"), os.path.join(priv, "pins"),
                          protected=self.protected(main_worktree), home=os.path.join(self.d, "home"), xdg_runtime_dir="")
            with mock.patch.object(G, "SHARED_TMP", ()), mock.patch.object(G.pwd, "getpwuid", return_value=pw):
                return G.hidden_areas(view), G.bwrap_argv("/usr/bin/bwrap", G.parse_profile(prof()), view, ["cmd"])
        areas, argv = hidden(self.main)
        self.assertIn(self.main, areas)
        self.assertIn(self.wt, areas)
        i = argv.index(self.main)
        self.assertEqual(argv[i - 1], "--tmpfs")
        areas, _ = hidden(None)
        self.assertFalse(any(self.main == a or G.inside(self.main, a) for a in areas), areas)


class Environment(unittest.TestCase):
    def test_the_allowlist(self):
        p = G.parse_profile(prof(passed=["Y", "Z"], sets=[("LANG", "C"), ("X", "1")]))
        caller = {"PATH": "/a:/b", "Y": "3", "SECRET": "s", "HOME": "/h", "GIT_DIR": "/g", "SSH_AUTH_SOCK": "/s"}
        env = G.step_env(p, caller, "/p/home", "/p/tmp", gate_vars())
        self.assertEqual(env, dict(gate_vars(), PATH="/a:/b", Y="3", LANG="C", X="1", HOME="/p/home", TMPDIR="/p/tmp"))
        p = G.parse_profile(prof(sets=[("PATH", "/usr/bin:/bin")]))
        self.assertEqual(G.step_env(p, caller, "/h", "/t", gate_vars())["PATH"], "/usr/bin:/bin")
        self.assertNotIn("PATH", G.step_env(G.parse_profile(G.NONE_BYTES), {}, "/h", "/t", gate_vars()))
        with self.assertRaises(ValueError):
            G.step_env(p, caller, "/h", "/t", dict(gate_vars(), GATE_EXTRA="x"))

    def test_path_fault(self):
        d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d)
        for n in ("tree/bin", "tools/bin", "ov/bin", "a/ovl"):
            os.makedirs(os.path.join(d, n))
        for name, to in (("cwd", "/proc/self/cwd"), ("in", "tree/bin"), ("up", d + "/tools/../in"), ("a/hop", "../tree/out"), ("tree/out", d + "/tools/bin"),
                         ("fine", "tools/bin"), ("loop", "loop"), ("o", "ov/out"), ("ov/out", "../tools/bin")):
            os.symlink(to, os.path.join(d, name))
        for good in (None, "/usr/bin", "/usr/bin:/bin/", "/process/bin", "/usr/../bin", "/dev/fdx", d + "/fine", d + "/tree/../tools/bin", d + "/tree-2/bin", d + "/loop", d + "/none"):
            self.assertIsNone(G.path_fault(good, [d + "/tree"], [d + "/run."], [d + "/ov"]), good)
        for path, bad, why in (("", "", "empty"), (":/bin", "", "empty"), ("/bin:", "", "empty"), ("/a::/b", "", "empty"), (".:/bin", ".", "relative"),
                               ("/bin:bin", "bin", "relative"), ("~/bin:/bin", "~/bin", "relative"), ("/proc/self/cwd", "/proc/self/cwd", "/proc"),
                               ("/bin://proc/1/cwd", "//proc/1/cwd", "/proc"), ("/usr/../proc/self/cwd/b", "/usr/../proc/self/cwd/b", "/proc"), ("/proc", "/proc", "/proc"),
                               ("/dev/fd/../cwd", "/dev/fd/../cwd", "/proc"), (d + "/cwd/bin", d + "/cwd/bin", "/proc"),
                               (d + "/tree", d + "/tree", "inside"), ("/bin:" + d + "/tree/bin/", d + "/tree/bin/", "inside"), (d + "/up", d + "/up", "inside"),
                               (d + "/a/hop", d + "/a/hop", "inside"), (d + "/run.x/clone/bin", d + "/run.x/clone/bin", "inside"),
                               (d + "/ov", d + "/ov", "overlay"), (d + "/ov/bin", d + "/ov/bin", "overlay"), (d, d, "overlay"), (d + "/o", d + "/o", "overlay")):
            fault = G.path_fault(path, [d + "/tree"], [d + "/run."], [d + "/ov"])
            self.assertTrue(fault and fault.startswith(ascii(bad) + " (") and why in fault, (path, fault))

    def test_shell(self):
        self.assertEqual(G.shell(SYS_PATH)[1], "bash -e -o pipefail -c" if shutil.which("bash", path=SYS_PATH) else "sh -e -c")
        self.assertEqual(G.shell("/nonexistent"), (["sh", "-e", "-c"], "sh -e -c"))
        self.assertEqual(G.shell(None)[1], "sh -e -c")


class GateGolden(unittest.TestCase):
    def invocation(self, data):
        """Capture the actual bwrap argv and memfd bytes without starting bwrap. Fix host inputs and descriptor numbers."""
        profile = G.parse_profile(data)
        view = G.View("/work/clone", "/work/home", "/work/temp", "/work/pins", objects=["/repo/objects"],
                      protected=["/work", "/repo"], home="/caller", xdg_runtime_dir="/runtime",
                      overlays={"/var/cache/build": ("/work/upper", "/work/overlay-work")})
        captured = {}

        def capture(argv, *, pass_fds, stdin, **kwargs):
            self.assertEqual(stdin, subprocess.DEVNULL)
            self.assertEqual(argv[-2:], list(map(str, pass_fds)))
            captured["argv"] = argv[:-2] + ["4", "5"]
            with os.fdopen(pass_fds[1], "rb", closefd=False) as f:
                captured["spec"] = f.read().decode("ascii")
            raise OSError("captured")

        with (mock.patch.object(os, "getuid", return_value=1001), mock.patch.object(os, "getgid", return_value=1002),
              mock.patch.object(G.pwd, "getpwuid", return_value=mock.Mock(pw_dir="/caller")),
              mock.patch.object(os.path, "isdir", return_value=True), mock.patch.object(os.path, "realpath", side_effect=lambda p: p),
              mock.patch.object(os, "readlink", side_effect=lambda p: os.path.basename(p) + ":[1]"),
              mock.patch.object(G, "_host_devs", side_effect=lambda paths: dict.fromkeys(paths, "8:1")),
              mock.patch.object(subprocess, "Popen", side_effect=capture)):
            G.run_sandboxed(profile, view, ["sh", "-c", "true"], {"PATH": SYS_PATH}, 2, bwrap="/usr/bin/bwrap", python="/usr/bin/python3")
        return captured

    def golden(self):
        cases = {"default": self.invocation(G.DEFAULT_BYTES), "build": self.invocation(BUILD)}
        return (json.dumps(cases, indent=2) + "\n").encode("ascii")

    def test_gate_invocations(self):
        with open(os.path.join(ROOT, "tests", "fixtures", "gate-sandbox.golden"), "rb") as f:
            self.assertEqual(self.golden(), f.read())


class EngineModes(unittest.TestCase):
    def setUp(self):
        self.profile = G.parse_profile(G.DEFAULT_BYTES)
        self.view = G.View("/work/clone", "/work/home", "/work/temp", "/work/pins")

    def test_only_the_requested_flag_and_expectation_change(self):
        base = G.expect(self.profile, self.view)
        argv = G.bwrap_argv("bwrap", self.profile, self.view, ["cmd"])
        self.assertEqual(G.expect(self.profile, self.view, userns="disabled", net="private", stdin="null"), base)
        for setting, flag in (({"userns": "nested-allowed"}, "--disable-userns"), ({"net": "host"}, "--unshare-net"),
                              ({"stdin": "inherit"}, None)):
            with self.subTest(setting=setting):
                exp = G.expect(self.profile, self.view, **setting)
                self.assertEqual(exp, dict(base, **setting))
                actual = G.bwrap_argv("bwrap", self.profile, self.view, ["cmd"], expect=exp)
                self.assertEqual(actual, [arg for arg in argv if arg != flag])
                with mock.patch.object(subprocess, "Popen") as start:
                    G.launch(lambda w, m: actual, {"expect": exp}, 1, 2)
                self.assertEqual(start.call_args.kwargs["stdin"], None if setting.get("stdin") == "inherit" else subprocess.DEVNULL)

    def test_unknown_values_are_refused_before_launch(self):
        for key in ("userns", "net", "stdin"):
            bad = {key: "unknown"}
            with self.subTest(key=key):
                with self.assertRaisesRegex(ValueError, key):
                    G.expect(self.profile, self.view, **bad)
                with self.assertRaisesRegex(ValueError, key):
                    G.bwrap_prefix("bwrap", self.profile, expect=bad)
                with self.assertRaisesRegex(ValueError, key):
                    G.launch(None, {"expect": bad}, 1, 2)

    def test_helper_checks_host_net_and_passes_stdin(self):
        """Exercise just the containment and step blocks with fake namespaces, mounts and processes."""
        exp = G.expect(self.profile, self.view, net="host", userns="nested-allowed", stdin="inherit")
        source = G.helper_command("python3", expect=exp)[-1]
        compile(source, "<helper>", "exec")
        checks = source[source.index("host_net ="):source.index("left = []")]
        fake = mock.Mock(ST_RDONLY=1, **WAIT_STATUS)
        fake.wait.return_value = (42, 0)
        fake.statvfs.return_value.f_flag = 1
        fake.readlink.side_effect = lambda path: exp["ns"]["net"] if path.endswith("/net") else "private"
        spec = {"expect": dict(exp, tmpfs=[]), "argv": ["cmd"], "env": {}, "cwd": "/"}

        def refuse(why):
            raise G.Refused(why)

        scope = dict(os=fake, re=re, exp=spec["expect"], spec=spec, open=mock.mock_open(read_data=b"1 0 0:1 / / ro - ext4 root ro\n"), say=mock.Mock(),
                     refuse=refuse)
        with mock.patch.object(subprocess, "Popen") as start:
            start.return_value.pid = 42
            exec(checks, scope)
            fake.fork.assert_not_called()
            start.assert_called_once_with(["cmd"], env={}, stdin=None, close_fds=True)
            del spec["expect"]["stdin"]
            exec(checks, scope)
            self.assertEqual(start.call_args.kwargs["stdin"], subprocess.DEVNULL)
            start.reset_mock()
            del spec["expect"]["net"]
            with self.assertRaisesRegex(G.Refused, "net namespace is the gate's"):
                exec(checks, scope)
            spec["expect"]["net"] = "host"
            del spec["expect"]["userns"]
            fake.waitpid.return_value = (42, 256)
            with self.assertRaisesRegex(G.Refused, "nested user namespace"):
                exec(checks, scope)
            fake.readlink.side_effect = lambda path: "private"
            with self.assertRaisesRegex(G.Refused, "net namespace is not the host's"):
                exec(checks, scope)
            start.assert_not_called()

    def test_the_status_is_the_main_process_s_whatever_orphan_ends_first(self):
        source = G.helper_command("python3")[-1]
        run = source[source.index("code = 0\nif spec"):source.index("left = []")]
        for status, code in ((0, 0), (7 << 8, 7), (signal.SIGKILL, 137), (signal.SIGTERM, 143),
                             (signal.SIGUSR1 << 8 | 0x7f, 138)):   # the last: stopped under a trace
            fake = mock.Mock(**WAIT_STATUS)
            fake.wait.side_effect = [(50, signal.SIGSEGV), (51, 3 << 8), (52, 0), (42, int(status))]
            scope = {"os": fake, "spec": {"argv": ["cmd"], "env": {}}}
            with self.subTest(code=code), mock.patch.object(subprocess, "Popen") as start:
                start.return_value.pid = 42
                exec(run, scope)
                self.assertEqual((scope["code"], fake.wait.call_count), (code, 4))

    def test_the_wait_for_what_was_killed_sleeps_and_ends(self):
        source = G.helper_command("python3")[-1]
        wait = source[source.index("signal.pthread_sigmask"):source.index('say({"phase": "done"')]
        for ends, naps in (([ChildProcessError], 0), ([(50, 9), (51, 9), ChildProcessError], 0), ([(50, 9), (0, 0), (51, 9), (0, 0), ChildProcessError], 2),
                           (None, 300)):                                                          # None: a child that never ends
            fake, clock = mock.Mock(), [100.0]
            fake._exit.side_effect = SystemExit
            fake.waitpid.side_effect = ends
            fake.waitpid.return_value = (0, 0)
            sig = mock.Mock(SIGCHLD=signal.SIGCHLD)
            sig.sigtimedwait.side_effect = lambda _, secs: clock.__setitem__(0, clock[0] + secs)
            scope = {"os": fake, "signal": sig, "time": mock.Mock(monotonic=lambda: clock[0])}
            with self.subTest(ends=ends):
                if ends is None:
                    self.assertRaises(SystemExit, exec, wait, scope)
                    fake._exit.assert_called_once_with(1)
                    self.assertAlmostEqual(clock[0], 100 + G.GONE_SECS)
                else:
                    exec(wait, scope)
                    fake._exit.assert_not_called()
                self.assertAlmostEqual(sig.sigtimedwait.call_count, naps, delta=1 if ends is None else 0)


class ViewArgv(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d)
        for n in ("home", "priv/clone/.git", "priv/home", "priv/tmp", "priv/pins", "repo/.git/objects/info", "alt/objects/info", "alt2", "xdg",
                  "cache", "tool"):
            os.makedirs(os.path.join(self.d, n))

    def test_alternates_are_followed(self):
        objs = os.path.join(self.d, "repo/.git/objects")
        with open(os.path.join(objs, "info/alternates"), "w") as f:
            f.write("# a comment\n%s\n\n" % os.path.join(self.d, "alt/objects"))
        with open(os.path.join(self.d, "alt/objects/info/alternates"), "w") as f:
            f.write("../../alt2\n\"%s\"\n" % objs)
        self.assertEqual(G.object_dirs(objs), [objs, os.path.join(self.d, "alt/objects"), os.path.join(self.d, "alt2")])

    def argv(self, profile):
        p = G.parse_profile(profile)
        priv = os.path.join(self.d, "priv")
        view = G.View(os.path.join(priv, "clone"), os.path.join(priv, "home"), os.path.join(priv, "tmp"), os.path.join(priv, "pins"),
                      objects=[os.path.join(self.d, "repo/.git/objects")], protected=[priv, os.path.join(self.d, "repo")],
                      overlays=G.prepare_overlays(p, priv), home=os.path.join(self.d, "home"), xdg_runtime_dir=os.path.join(self.d, "xdg"))
        return G.bwrap_argv("/usr/bin/bwrap", p, view, ["cmd"])

    def test_the_order_of_the_view_and_the_options(self):
        a = self.argv(prof(binds=[("overlay", os.path.join(self.d, "cache")), ("ro", os.path.join(self.d, "tool"))]))
        s = " ".join(a)
        for opt in ("--unshare-user", "--disable-userns", "--unshare-pid", "--unshare-net", "--unshare-ipc", "--die-with-parent", "--new-session",
                    "--cap-drop ALL", "--clearenv", "--uid %d" % os.getuid(), "--gid %d" % os.getgid()):
            self.assertIn(" %s " % opt, s)
        self.assertEqual(a[-2:], ["--", "cmd"])
        self.assertNotIn("--dev ", s)                                      # no devpts: the one user namespace maps uid to uid
        self.assertNotIn("/dev/tty", s)
        pos = lambda *w: next(i for i in range(len(a)) if a[i:i + len(w)] == list(w))  # noqa: E731
        priv = os.path.join(self.d, "priv")
        tmpfs = [(i, a[i + 1]) for i in range(len(a)) if a[i] == "--tmpfs"]
        for p in (os.path.join(self.d, "home"), priv, os.path.join(self.d, "xdg"), os.path.join(self.d, "repo"), os.path.join(self.d, "repo/.git"),
                  # hermetic: allow tmp (the shared areas the view must hide; only read with isdir, nothing is written there)
                  "/tmp", "/var/tmp", "/dev/shm"):
            if os.path.isdir(p):
                self.assertTrue(any(os.path.realpath(p) == t or G.inside(os.path.realpath(p), t) for _, t in tmpfs), "%s is not hidden: %s" % (p, s))
        targets = [t for _, t in tmpfs]
        self.assertFalse(any(G.inside(x, y) for x in targets for y in targets if x != y and y != "/dev"), targets)   # nothing hidden twice
        order = [pos("--ro-bind", "/", "/"), pos("--proc", "/proc"), pos("--tmpfs", "/dev"), max(i for i, _ in tmpfs),
                 pos("--ro-bind", os.path.join(self.d, "repo/.git/objects")),
                 pos("--bind", os.path.join(priv, "clone"), os.path.join(priv, "clone")),
                 pos("--ro-bind", os.path.join(priv, "clone/.git"), os.path.join(priv, "clone/.git")),
                 pos("--bind", os.path.join(priv, "home")), pos("--bind", os.path.join(priv, "tmp")), pos("--ro-bind", os.path.join(priv, "pins")),
                 pos("--overlay-src", os.path.join(self.d, "cache")), pos("--ro-bind", os.path.join(self.d, "tool"))]
        self.assertEqual(order, sorted(order), s)
        i = pos("--overlay-src", os.path.join(self.d, "cache"))
        self.assertEqual(a[i + 2], "--overlay")
        self.assertTrue(a[i + 3].startswith(priv) and a[i + 4].startswith(priv) and a[i + 5] == os.path.join(self.d, "cache"), a[i:i + 6])

    def test_only_a_private_terminal_changes_dev(self):
        plain, own = self.argv(prof()), self.argv(G.TERMINAL_BYTES)
        i = own.index("--dev")
        self.assertEqual(own[i:i + 4], ["--dev", "/dev", "--remount-ro", "/dev"])
        self.assertNotIn("--dev-bind", own)
        j, k = plain.index("/dev") - 1, plain.index("--remount-ro") + 2
        self.assertEqual(plain[:j] + plain[k:], own[:i] + own[i + 4:])

    def test_every_step_gets_a_network_namespace(self):
        """Even a profile object that never went through parse_profile (host network, net not unshared) gets a new network namespace."""
        p = dict(G.parse_profile(prof()), network="host", unshare=["pid"])
        priv = os.path.join(self.d, "priv")
        a = G.bwrap_argv("/usr/bin/bwrap", p, G.View(os.path.join(priv, "clone"), os.path.join(priv, "home"), os.path.join(priv, "tmp"),
                                                       os.path.join(priv, "pins")), ["cmd"])
        self.assertEqual((a.count("--unshare-net"), a.count("--unshare-pid")), (1, 1))
        self.assertNotIn("--unshare-ipc", a)
        self.assertEqual(self.argv(prof()).count("--unshare-net"), 1)
        self.assertIn("net", G._ns_of_gate(p))                                                    # the helper compares it with the gate's

    def test_runtime_dirs_are_hidden_and_expose_paths_bound_on_top(self):
        xdg = os.path.join(self.d, "xdg")
        os.makedirs(os.path.join(xdg, "sock-dir"))
        a = self.argv(prof(expose=[os.path.join(xdg, "sock-dir")]))
        s = " ".join(a)
        tmpfs = [(i, a[i + 1]) for i in range(len(a)) if a[i] == "--tmpfs"]
        targets = [t for _, t in tmpfs]
        for root in (RUN, VAR_RUN, TMP):
            if os.path.isdir(root):
                real = os.path.realpath(root)
                self.assertTrue(any(real == t or G.inside(real, t) for t in targets), "%s is not hidden: %s" % (root, s))
        self.assertEqual(len(targets), len(set(targets)), targets)                                 # a root that links to another (most hosts) once
        i = a.index(os.path.join(xdg, "sock-dir"))
        self.assertEqual(a[i - 1:i + 2], ["--ro-bind", os.path.join(xdg, "sock-dir"), os.path.join(xdg, "sock-dir")])
        self.assertGreater(i, max(j for j, _ in tmpfs))                                            # over the tmpfs that hides it
        self.assertLess(i, a.index(os.path.join(self.d, "repo/.git/objects")))                     # before item 4
        exp = G.expect(G.parse_profile(prof(expose=[os.path.join(xdg, "sock-dir")])), G.View("/", "/", "/", "/", xdg_runtime_dir=xdg))
        self.assertEqual(exp["expose"], [os.path.join(xdg, "sock-dir")])
        self.assertNotIn(os.path.join(xdg, "sock-dir"), exp["writable"])
        if os.path.isdir(RUN):
            self.assertIn(os.path.realpath(RUN), exp["tmpfs"])
        self.assertIn("net", exp["ns"])

    def test_remove_tree_takes_overlay_work_directories(self):
        d = os.path.join(self.d, "w")
        os.makedirs(os.path.join(d, "work", "work"))
        os.chmod(os.path.join(d, "work", "work"), 0)
        self.assertTrue(G.remove_tree(d))


def wait_gone(marker, secs=5):
    """True when no process's command line holds marker within secs."""
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if not alive(marker):
            return True
        time.sleep(0.05)
    return False


def alive(marker):
    for n in os.listdir("/proc"):
        if n.isdigit():
            try:
                with open("/proc/%s/cmdline" % n, "rb") as f:
                    cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
                with open("/proc/%s/stat" % n) as f:
                    st = f.read()
            except OSError:
                continue
            if marker in cmd and st[st.rfind(")") + 2] != "Z":
                return True
    return False


def table(*rows):
    """A mountinfo text. A row is "ID PARENT PLACE OPTIONS [TAG...]"; the type is tmpfs and the device 0:ID."""
    return "".join("%s %s 0:%s / %s %s,relatime %s- tmpfs src rw\n" % (r[0], r[1], r[0], r[2], r[3], "".join(tag + " " for tag in r[4:]))
                   for r in map(str.split, rows))


class MountTable(unittest.TestCase):
    """The helper's reading of /proc/self/mountinfo and its check of the read-write mounts, on made-up tables. Needs no namespaces."""

    # The view of bubblewrap 0.9.0 on a host with systemd: the host's /proc and the mounts on it came with /, and the view's own /proc lies on top.
    STACK = ["1 0 / ro master:1", "2 1 /proc ro master:5", "3 2 /proc/sys/fs/binfmt_misc rw master:13", "4 3 /proc/sys/fs/binfmt_misc ro master:15"]
    VIEW = STACK + ["5 2 /proc rw"]

    def setUp(self):
        self.scope = {"re": re}
        exec(G._MOUNT_TABLE, self.scope)

    def hidden(self, *rows, new=None):
        """What the table hides. Without new, every place is one where the view makes a mount of its own (and the host has the device 8:1)."""
        return self.scope["mount_table"](table(*rows), dict.fromkeys((r.split()[2] for r in rows), ("tmpfs", "8:1")) if new is None else new)[1]

    def test_mounts_under_a_mount_of_the_view_are_hidden(self):
        mounts, hidden = self.scope["mount_table"](table(*self.VIEW), {"/proc": ("tmpfs", "0:2")})
        self.assertEqual(hidden, {2, 3, 4})
        self.assertEqual(mounts[2], ("/proc/sys/fs/binfmt_misc", ["rw", "relatime"], "tmpfs", "0:3", 3, 2))
        for name, rows, want in (
                ("a child of a mount whose root is covered", ["1 0 / ro", "2 1 /a rw", "3 2 /a/b/c rw", "4 2 /a ro"], {2, 3}),
                ("the cover and a mount on it", ["1 0 / ro", "2 1 /a rw", "3 2 /a ro", "4 3 /a/b rw"], {2}),
                ("a cover on a cover", ["1 0 / ro", "2 1 /a rw", "3 2 /a ro", "4 3 /a ro"], {2, 3}),
                ("a cover on /", ["1 0 / ro", "2 1 /a rw", "3 1 / ro", "4 3 /a rw"], {1, 2}),
                ("a root that is its own parent", ["1 1 / ro", "2 1 /a rw", "3 2 /a ro"], {2}),
                ("a mount on an escaped place", ["1 0 / ro", "2 1 /a rw", "3 2 /a/x\\040y rw", "4 2 /a ro"], {2, 3})):
            with self.subTest(name):
                self.assertEqual(self.hidden(*rows), want)
        self.assertEqual(self.hidden("1 0 / ro", "2 1 /a\\040b rw", "3 2 /a\\040b ro", new={"/a b": ("tmpfs", "8:1")}), {2})
        self.assertEqual(self.scope["mount_table"](table("1 0 /a\\040b\\134 ro"), {})[0][0][0], "/a b\\")

    def test_a_mount_that_came_from_the_host_hides_nothing(self):
        # An unmount on the host takes the upper mount 3 away in the view too when 2 is a slave of the host's, although 3 has no propagation.
        stack = ["1 0 / ro master:1", "2 1 /a rw master:2", "3 2 /a ro", "4 2 /a/b rw master:4"]
        self.assertEqual(self.hidden(*stack, new={"/a": ("tmpfs", "8:1")}), {2, 4})
        for name, new in (("a place where the view makes no mount", {"/proc": ("proc", "8:1"), "/a/b": ("tmpfs", "8:1")}),
                          ("the device of the host", {"/a": ("tmpfs", "0:3")}), ("another type", {"/a": ("proc", "8:1")})):
            with self.subTest(name):
                self.assertEqual(self.hidden(*stack, new=new), set())
        # The view's own mount 5 hides the copy 3 under it, but 2 is covered by the copy only.
        self.assertEqual(self.hidden(*stack, "5 3 /a rw", new={"/a": ("tmpfs", "0:3")}), {3})

    def test_nothing_else_hides_a_mount(self):
        for name, rows in (
                ("no new /proc", self.STACK),
                ("a shared cover", self.STACK + ["5 2 /proc rw shared:9"]),
                ("a cover with a master", self.STACK + ["5 2 /proc rw master:9"]),
                ("an unbindable cover", self.STACK + ["5 2 /proc rw unbindable"]),
                ("a cover on a directory above", ["1 0 / ro", "2 1 /a/b rw", "3 1 /a ro"]),
                ("a cover on a directory of the mount", ["1 0 / ro", "2 1 /a rw", "3 2 /a/b/c rw", "4 2 /a/b ro"]),
                ("a name that only starts the same", ["1 0 / ro", "2 1 /ab/c rw", "3 1 /a ro"]),
                ("two mounts of one parent at one place", ["1 0 / ro", "2 1 /a rw", "3 2 /a ro", "4 2 /a ro"]),
                ("two roots", ["1 0 / ro", "2 1 /a rw", "3 2 /a ro", "9 8 / ro"]),
                ("a root that is not /", ["1 0 /r ro", "2 1 /r/a rw", "3 2 /r/a ro"]),
                ("a child outside its parent", ["1 0 / ro", "2 1 /a rw", "3 2 /a ro", "4 3 /b ro"]),
                ("a child whose name only starts like its parent's", ["1 0 / ro", "2 1 /a rw", "3 2 /a ro", "4 3 /ab ro"]),
                ("a loop of parents", ["1 0 / ro", "2 1 /a rw", "3 2 /a ro", "4 5 /b ro", "5 4 /b ro"])):
            with self.subTest(name):
                self.assertEqual(self.hidden(*rows), set())

    def test_an_unreadable_table_is_an_error(self):
        good = table("1 0 / ro")
        self.scope["mount_table"](good, {})
        for name, text in (
                ("no separator", good.replace(" - ", " ")), ("nothing after the separator", "1 0 0:1 / / ro -\n"), ("an empty type", "1 0 0:1 / / ro - \n"),
                ("a separator among the fields", "1 0 0:1 / / - ro t src rw\n"), ("an id that is no number", good.replace("1", "x", 1)),
                ("a signed id", "+" + good), ("a parent that is no number", good.replace(" 0 ", " x ", 1)), ("a repeated id", good + good),
                ("a relative place", table("1 0 a ro")), ("no text", ""), ("no final newline", good[:-1]), ("an empty line", good + "\n"),
                ("only an empty line", "\n")):
            with self.subTest(name), self.assertRaises((ValueError, IndexError)):
                self.scope["mount_table"](text, {})

    def check(self, *reads, writable=(), new=(), files=("", "")):
        """Run the helper's check on these reads of the table (the last one repeats); new are the places where the view makes a tmpfs of its own,
        files a pattern of paths and what a read of one gives, a text or an error. -> (the refusal or None, the mounts passed over)."""
        reads = [r if isinstance(r, bytes) else r.encode() for r in reads]

        def refuse(why):
            raise G.Refused(why)

        def fake_open(path, *args, **kw):
            if re.fullmatch(files[0], path):
                if isinstance(files[1], OSError):
                    raise files[1]
                return io.StringIO(files[1])
            if path != "/proc/self/mountinfo":
                return open(path, *args, **kw)
            return mock.mock_open(read_data=reads.pop(0) if len(reads) > 1 else reads[0])(path, *args, **kw)

        scope = {"os": os, "re": re, "open": fake_open, "refuse": refuse,
                 "exp": {"tmpfs": list(new), "expose": [], "host_dev": dict.fromkeys(new, "8:1"), "writable": list(writable)}}
        try:
            exec(G._MOUNT_TABLE + G._CHECK_MOUNTS, scope)
        except G.Refused as e:
            return str(e), None
        return None, scope["under"]

    SAID = " is mounted read-write and is not a writable part of the view"

    def test_every_refused_mount_is_named_once(self):
        a, b, c = "2 1 /a rw", "3 1 /b rw", "4 1 /c rw"
        self.assertEqual(self.check(table("1 0 / ro", a))[0], "/a (tmpfs)" + self.SAID)
        self.assertEqual(self.check(table("1 0 / ro", a, b, c), writable=["/b"])[0], "/a (tmpfs)" + self.SAID + "; the same holds for /c (tmpfs)")
        self.assertEqual(self.check(table("1 0 / ro", a), writable=["/a"]), (None, []))
        rows = ["%d 1 /%s%03d rw" % (n, "m" * 40, n) for n in range(2, 202)]
        said = self.check(table("1 0 / ro", *rows))[0]
        self.assertLess(len(said), G.WHY_MAX)
        self.assertEqual(int(re.search(r", (\d+) more$", said).group(1)) + said.count("(tmpfs)"), 200)
        lines = [json.dumps({"phase": "refused", "why": said})]
        self.assertEqual(G.parse(lines)[1], said)                                                 # nothing of it is cut on the way out

    def test_a_table_that_changes_is_read_again(self):
        one, two = table("1 0 / ro"), table("1 0 / ro", "2 1 /a ro")
        self.assertEqual(self.check(one, two, two), (None, []))
        self.assertEqual(self.check(one, two, one, two, one, two)[0], "the mount table of the view cannot be read")
        self.assertEqual(self.check("garbage\n")[0], "the mount table of the view cannot be read")

    def test_a_place_that_is_not_utf_8(self):
        name = table("1 0 / ro", "2 1 /X ro").encode().replace(b"/X", b"/\xff\r")
        self.assertEqual(self.check(name), (None, []))
        self.assertEqual(self.check(name.replace(b"\r ro", b"\r rw"))[0], "/\\udcff\r (tmpfs)" + self.SAID)

    def test_the_kernel_and_the_open_files_have_a_say(self):
        d = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        os.mkdir(d + "/sub")
        fd = os.open(d, os.O_PATH)
        self.addCleanup(os.close, fd)
        with open("/proc/self/fdinfo/%d" % fd) as f:
            here, = [int(line.split()[1]) for line in f if line.startswith("mnt_id:")]
        root, cover, low = ("%d" % (here + n) for n in (1, 2, 3))
        base = [root + " 0 / ro", "%d %s %s ro" % (here, root, d), "%s %d %s ro" % (cover, here, d)]
        # The table says hidden, and the kernel leads to the mount itself, or to a read-only one that is hidden with it.
        self.assertEqual(self.check(table(base[0], base[1].replace(" ro", " rw"), base[2]), new=[d])[0], d + " (tmpfs)" + self.SAID)
        self.assertEqual(self.check(table(*base, "%s %d %s/sub rw" % (low, here, d)), new=[d])[0], d + "/sub (tmpfs)" + self.SAID)
        # The kernel finds nothing at the place, and a file of this process (fd) is on the hidden read-only mount above it.
        gone = table(*base, "%s %d %s/gone rw" % (low, here, d))
        me, real = str(os.getpid()), os.listdir
        with mock.patch.object(os, "listdir", lambda path: [me] if path == "/proc" else real(path)):
            self.assertEqual(self.check(gone, new=[d])[0],
                             d + "/gone (tmpfs) is mounted read-write under another mount and a process of the view holds a file under that mount")
        free = table(root + " 0 / ro", "%s %s /nonexistent rw" % (low, root), "%s %s /nonexistent ro" % (cover, low))
        self.assertEqual(self.check(free)[0], "/nonexistent (tmpfs)" + self.SAID)                # the same stack, but none of it is the view's
        with mock.patch.object(os, "listdir", lambda path: [me] if path == "/proc" else real(path)):
            self.assertEqual(self.check(free, new=["/nonexistent"]), (None, ["/nonexistent (tmpfs)"]))
        for listing in ([], [me]):                                                                # the helper is not there, or its list is not readable
            with mock.patch.object(os, "listdir", side_effect=[listing, PermissionError(13, "no")]):
                self.assertEqual(self.check(free, new=["/nonexistent"])[0], "the open files of the helper cannot be listed")

    def test_a_mount_id_that_cannot_be_read_is_refused(self):
        d, me, other, real = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory())), str(os.getpid()), "99999999", os.listdir
        no_id, no_list = "the mount of an open file cannot be read", "the open files of the helper cannot be listed"
        # Ids that no mount has. The place opens, or does not: then the scan of the open files is the first to read an id.
        opens, shut = (table("1 0 / ro", "4000000001 1 %s rw" % place, "4000000002 4000000001 %s ro" % place) for place in (d, "/nonexistent"))
        bad = [("no id", "pos:\t0\n"), ("two ids", "mnt_id:\t7\nmnt_id:\t8\n"), ("an empty id", "mnt_id:\n"), ("an id that is no number", "mnt_id:\tx\n")]
        listing = {"/proc": [me, other], "/proc/%s/fdinfo" % other: ["3"]}
        self.enterContext(mock.patch.object(os, "listdir", lambda path: listing.get(path) or real(path)))
        self.assertEqual(self.check(opens, new=[d]), (None, [d + " (tmpfs)"]))
        self.assertEqual(self.check(shut, new=["/nonexistent"]), (None, ["/nonexistent (tmpfs)"]))
        own, foreign = "/proc/%s/fdinfo/[0-9]+" % me, "/proc/%s/fdinfo/3" % other
        for text, place, paths, cases in (
                (opens, d, "/proc/self/fdinfo/[0-9]+", bad + [("no permission", PermissionError(13, "no"))]),
                (shut, "/nonexistent", own, bad), (shut, "/nonexistent", foreign, bad)):
            for name, what in cases:
                with self.subTest(name, paths=paths):
                    self.assertEqual(self.check(text, new=[place], files=(paths, what)), (no_id, None))
        for paths, what, want in ((own, PermissionError(13, "no"), (no_list, None)),
                                  (own, FileNotFoundError(2, "closed"), (None, ["/nonexistent (tmpfs)"])),
                                  (foreign, PermissionError(13, "no"), (None, ["/nonexistent (tmpfs)"]))):
            with self.subTest(paths=paths, what=what):
                self.assertEqual(self.check(shut, new=["/nonexistent"], files=(paths, what)), want)
        os_open = os.open
        for link in ("cwd", "root", "exe"):
            def deny(path, *args, link=link, **kw):
                if path == ("/proc/%s/%s" % (me, link)).encode():
                    raise PermissionError(13, "no")
                return os_open(path, *args, **kw)

            with self.subTest(link), mock.patch.object(os, "open", deny):
                self.assertEqual(self.check(shut, new=["/nonexistent"]), (no_list, None))


# Runs as root of a user namespace of its own, with its own mounts and /proc: makes one layout in the directory D, then runs the helper's check.
HOLDERS = r"""
import json, os, re, shutil, signal, subprocess, sys
source, D, case = sys.argv[1:]
def mount(*args):
    subprocess.run(["mount", *args], check=True)
class Refusal(Exception):
    pass
def refuse(why):
    raise Refusal(why)
low, other = D + "/low", D + "/other"
os.mkdir(low)
os.mkdir(other)
allowed, child, keep, host_dev = [], None, None, {}
def cover(place):
    # The view's own new tmpfs at place, over whatever the "host" has there.
    dev = os.stat(place).st_dev
    host_dev[place] = "%d:%d" % (os.major(dev), os.minor(dev))
    mount("-t", "tmpfs", "-o", "ro", "K", place)
if case in ("ancestor", "rename"):
    # A read-write mount E on a directory of the read-only mount P.
    mount("-t", "tmpfs", "P", low)
    inner = low + ("/sub" if case == "ancestor" else "/a/b/e")
    os.makedirs(inner)
    mount("-t", "tmpfs", "E", inner)
    if case == "rename":
        mount("--bind", low, other)               # a second way to write in P's file system: it can move a/b out from under a cover on a
        allowed.append(other)
    mount("-o", "remount,bind,ro", low)
    if case == "ancestor":
        keep = os.open(low, os.O_RDONLY | os.O_DIRECTORY)
    cover(low if case == "ancestor" else low + "/a")
else:
    if case == "bytes":
        low = os.fsdecode(os.fsencode(D) + b"/\xff low")
        os.mkdir(low)
    mount("-t", "tmpfs", "E", low)
    if case == "descriptor":
        keep = os.open(low, os.O_RDONLY | os.O_DIRECTORY)
    elif case == "cwd":
        os.chdir(low)
    elif case == "bind":
        mount("--bind", low, other)
    elif case == "root":
        r, w = os.pipe()
        child = os.fork()
        if child == 0:
            os.chroot(low)                        # its working directory stays outside
            os.write(w, b"x")
            signal.pause()
        os.read(r, 1)
    elif case == "exe":
        shutil.copy(shutil.which("sleep"), low + "/sleep")
        child = subprocess.Popen([low + "/sleep", "60"]).pid
    if case == "host":                            # a mount of the host's own, which it can take away again
        mount("-t", "tmpfs", "-o", "ro", "U", low)
    else:
        cover(low)
    if case == "shared":
        mount("--make-shared", low)
with open("/proc/self/mountinfo", errors="surrogateescape") as f:
    for line in f:
        parts = line.split(" ")
        place = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[4])
        if "rw" in parts[5].split(",") and not place.startswith(D):
            allowed.append(place)
scope = {"os": os, "re": re, "refuse": refuse, "exp": {"tmpfs": list(host_dev), "expose": [], "host_dev": host_dev, "writable": allowed}}
try:
    exec(source, scope)
    print(json.dumps([None, scope["under"]]))
except Refusal as e:
    print(json.dumps([str(e), None]))
finally:
    if child:
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)
"""


# Plays the host, as root of a user namespace: a shared mount H with a read-write mount E on it, and a private mount U on H's root. While one step
# of the real sandbox waits, the host unmounts U; the step then writes to E's place.
GATE_SIDE = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
import gate_sandbox as G
work = "/mnt/work/"
view = G.View(work + "clone", work + "home", work + "tmp", work + "pins")
step = ": >started; n=0; while [ ! -e go ] && [ $n -lt 300 ]; do sleep 0.1; n=$((n+1)); done; echo x >/mnt/low/sub/written"
log = os.open(work + "log", os.O_WRONLY | os.O_CREAT, 0o600)
print(json.dumps(G.run_sandboxed(G.parse_profile(G.DEFAULT_BYTES), view, ["/bin/sh", "-c", step], {"PATH": "/usr/bin:/bin"}, log)))
"""
HOST = r"""
import json, os, subprocess, sys, time
def mount(*args):
    subprocess.run(["mount", *args], check=True)
mount("--make-rshared", "/")
if sys.argv[1] == "disk":                         # as on a host with a disk at /mnt: bubblewrap below 0.13 leaves it read-write under base
    mount("-t", "tmpfs", "disk", "/mnt")
mount("-t", "tmpfs", "base", "/mnt")
os.makedirs("/mnt/work/clone/.git")
for name in ("low", "work/home", "work/tmp", "work/pins"):
    os.mkdir("/mnt/" + name)
mount("-t", "tmpfs", "H", "/mnt/low")
os.mkdir("/mnt/low/sub")
mount("-t", "tmpfs", "E", "/mnt/low/sub")
mount("-t", "tmpfs", "U", "/mnt/low")
mount("--make-private", "/mnt/low")
gate = subprocess.Popen(["unshare", "--user", "--map-user=1000", "--map-group=1000", sys.executable, "-I", "-c", *sys.argv[2:]],
                        stdout=subprocess.PIPE, text=True)
while gate.poll() is None and not os.path.exists("/mnt/work/clone/started"):
    time.sleep(0.05)
started = os.path.exists("/mnt/work/clone/started")
subprocess.run(["umount", "/mnt/low"], check=True)
open("/mnt/work/clone/go", "w").close()
step = json.loads(gate.communicate()[0])
with open("/mnt/work/log") as f:
    print(json.dumps({"started": started, "step": step, "log": f.read(), "written": os.listdir("/mnt/low/sub")}))
"""


class MountHolders(unittest.TestCase):
    """The check of the read-write mounts on real mounts, in a user namespace of the test. Skipped where there is none."""

    ENTER = ["unshare", "--user", "--map-root-user", "--mount", "--pid", "--fork", "--mount-proc", "--kill-child"]

    @classmethod
    def setUpClass(cls):
        p = subprocess.run(cls.ENTER + ["mount", "-t", "tmpfs", "probe", "/proc/sys"], capture_output=True, text=True)
        if p.returncode:
            why = "no user namespace with mounts on this host: " + p.stderr.strip()
            if REQUIRE:
                raise AssertionError(why)
            raise unittest.SkipTest(why)

    def case(self, name):
        d = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        p = subprocess.run(self.ENTER + [sys.executable, "-I", "-c", HOLDERS, G._MOUNT_TABLE + G._CHECK_MOUNTS, d, name], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, (name, p.stderr))
        said, under = json.loads(p.stdout)
        return d, said, under

    def test_a_covered_mount_that_nothing_holds_is_passed_over(self):
        d, said, under = self.case("covered")
        self.assertEqual((said, under), (None, [d + "/low (tmpfs)"]))
        d, said, under = self.case("bytes")
        self.assertEqual((said, under), (None, [d + "/\\udcff low (tmpfs)"]))

    def test_a_mount_that_a_process_holds_is_refused(self):
        for name, place in (("descriptor", "/low"), ("cwd", "/low"), ("root", "/low"), ("exe", "/low"), ("ancestor", "/low/sub")):
            with self.subTest(name):
                d, said, _ = self.case(name)
                self.assertEqual(said, d + place + " (tmpfs) is mounted read-write under another mount and a process of the view holds a file under that mount")

    def test_a_mount_that_a_path_can_lead_to_is_refused(self):
        # rename: the cover lies on a directory, and a rename through the second mount would move the read-write mount out from under it.
        # host: the cover is private, but the view did not make it.
        for name, place in (("bind", "/other"), ("shared", "/low"), ("rename", "/low/a/b/e"), ("host", "/low")):
            with self.subTest(name):
                d, said, _ = self.case(name)
                self.assertEqual(said, d + place + " (tmpfs) is mounted read-write and is not a writable part of the view")

    def test_an_unmount_on_the_host_opens_nothing_to_a_step(self):
        for at_mnt in ("nothing", "disk"):
            with self.subTest(at_mnt):
                p = subprocess.run(self.ENTER[:4] + ["--kill-child", sys.executable, "-I", "-c", HOST, at_mnt, GATE_SIDE, os.path.join(ROOT, "lib")],
                                   capture_output=True, text=True)
                self.assertEqual(p.returncode, 0, p.stderr)
                r = json.loads(p.stdout)
                self.assertEqual(r["written"], [], r)
                if r["started"]:                                                                  # bubblewrap from 0.13 left nothing read-write
                    self.assertEqual(r["step"]["reason"], "exit", r)
                    self.assertIn("Read-only file system", r["log"])
                    continue
                self.assertEqual(r["step"]["reason"], "no-containment", r)
                self.assertIn(" is mounted read-write and is not a writable part of the view", r["step"]["detail"])
                # Which name comes first depends on what the host has at /mnt.
                for name in ["/mnt/low (tmpfs)", "/mnt/low/sub (tmpfs)"] + (["/mnt (tmpfs)"] if at_mnt == "disk" else []):
                    self.assertIn(name, r["step"]["detail"])


class StepBase(unittest.TestCase):
    """A real repository with one commit, its private clone (git clone --shared), the private HOME, TMPDIR and pins, as the gate makes them."""

    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp(prefix="sandbox."))
        self.addCleanup(G.remove_tree, self.d)
        self.repo, self.priv = os.path.join(self.d, "repo"), os.path.join(self.d, "priv")
        os.makedirs(self.repo)
        os.makedirs(self.priv, mode=0o700)
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null"]
        subprocess.run(git + ["init", "-q", self.repo], check=True)
        with open(os.path.join(self.repo, "tracked.txt"), "w") as f:
            f.write("tracked\n")
        subprocess.run(git + ["-C", self.repo, "add", "tracked.txt"], check=True)
        subprocess.run(git + ["-C", self.repo, "commit", "-q", "-m", "one"], check=True)
        self.commit = subprocess.run(["git", "-C", self.repo, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        self.clone = os.path.join(self.priv, "clone")
        subprocess.run(git + ["clone", "-q", "--shared", "--no-checkout", self.repo, self.clone], check=True)
        subprocess.run(git + ["-C", self.clone, "checkout", "-q", "--detach", self.commit], check=True)
        for n in ("home", "tmp", "pins"):
            os.makedirs(os.path.join(self.priv, n), mode=0o700)
        self.pins = os.path.join(self.priv, "pins")
        self.log = os.path.join(self.d, "step.log")
        self.secret = os.path.join(os.environ["HOME"], "secret.txt")
        with open(self.secret, "w") as f:
            f.write("the-secret-content\n")
        self.addCleanup(os.remove, self.secret)

    def view(self, profile, protected_extra=()):
        prot = G.protected_paths(private_dir=self.priv, repo_worktree=self.repo, common_git_dir=os.path.join(self.repo, ".git"),
                                 state_dirs=list(protected_extra))
        return G.View(self.clone, os.path.join(self.priv, "home"), os.path.join(self.priv, "tmp"), self.pins,
                      objects=G.object_dirs(os.path.join(self.repo, ".git", "objects")), protected=prot,
                      overlays=G.prepare_overlays(profile, self.priv) if G.overlay_binds(profile) else {})

    def step(self, cmd, profile=None, extra_env=None, protected_extra=(), caller=None):
        profile = profile or G.parse_profile(G.DEFAULT_BYTES)
        view = self.view(profile, protected_extra)
        env = G.step_env(profile, dict(caller or {"PATH": SYS_PATH}), view.private_home, view.private_tmp, gate_vars(pins=self.pins))
        env.update(extra_env or {})
        argv, _ = G.shell(env.get("PATH"))
        fd = os.open(self.log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            res = G.run_step(profile, view, argv + [cmd], env, fd)
        finally:
            os.close(fd)
            if view.overlays:
                G.remove_tree(os.path.join(self.priv, "overlay"))
        with open(self.log, encoding="utf-8", errors="replace") as f:
            self.logtext = f.read()
        os.remove(self.log)
        return res


class NoneRunner(StepBase):
    """The profile none: a new session, leftovers found by session id and killed. Needs no namespaces."""

    def test_pass_exit_and_environment(self):
        none = G.parse_profile(G.NONE_BYTES)
        self.assertEqual(self.step("true", none)["reason"], None)
        r = self.step("exit 3", none)
        self.assertEqual((r["reason"], r["exit"]), ("exit", 3))
        r = self.step("env | LC_ALL=C sort", none, caller={"PATH": SYS_PATH, "SECRET_VAR": "x"})
        names = sorted(l.split("=", 1)[0] for l in self.logtext.splitlines() if "=" in l)
        self.assertEqual(r["reason"], None)
        self.assertNotIn("SECRET_VAR", names)
        for n in ["HOME", "PATH", "TMPDIR"] + list(G.GATE_VARS):
            self.assertIn(n, names)
        self.assertEqual(self.step('test "$(pwd -P)" = "%s" && test "$(cat tracked.txt)" = tracked && read x || test -z "$x"' % self.clone, none)["reason"], None)

    def test_the_output_is_kept_whatever_the_step_does_with_it(self):
        none = G.parse_profile(G.NONE_BYTES)
        for profile in [none] + ([G.parse_profile(G.DEFAULT_BYTES)] if G.probe_namespaces()[0] else []):
            with self.subTest(profile["id"]):
                with open(self.log, "w") as f:
                    f.write("an earlier step\n")
                r = self.step("echo one; : > /proc/self/fd/1; truncate -s 0 /proc/self/fd/1 2>/dev/null || true; echo two > /dev/stdout; echo three >&2", profile)
                self.assertEqual((r["reason"], self.logtext), (None, "an earlier step\none\ntwo\nthree\n"))
                self.assertEqual(self.step("seq 1 200000", profile)["reason"], None)                  # more than a pipe holds
                self.assertEqual(self.logtext, "".join("%d\n" % n for n in range(1, 200001)))

    def test_a_writer_that_escaped_the_session_holds_nothing_up(self):
        word = "endless-" + uuid.uuid4().hex   # wait_gone reads the command lines of the whole machine
        r = self.step("setsid sh -c 'while echo %s; do :; done' & sleep 0.3" % word, G.parse_profile(G.NONE_BYTES))
        self.assertIn(r["reason"], (None, "left-processes"))
        self.assertTrue(wait_gone(word))   # its pipe has no reader any more; a gate that waited for it would never come here

    def test_a_log_that_takes_no_more_fails_the_step(self):
        if not os.path.exists("/dev/full"):
            self.skipTest("no /dev/full here")
        none = G.parse_profile(G.NONE_BYTES)
        view = self.view(none)
        fd = os.open("/dev/full", os.O_WRONLY)
        self.addCleanup(os.close, fd)
        env = G.step_env(none, {"PATH": SYS_PATH}, view.private_home, view.private_tmp, gate_vars(pins=self.pins))
        r = G.run_step(none, view, ["sh", "-c", "seq 1 200000; exit 0"], env, fd)
        self.assertEqual((r["reason"], r["exit"]), ("error", 0), r)
        self.assertIn("cannot be written to the log", r["detail"])
        r = G.run_step(none, view, ["sh", "-c", "echo x; exit 5"], env, fd)
        self.assertEqual((r["reason"], r["exit"]), ("exit", 5))
        self.assertIn("cannot be written to the log", r["detail"])

    def test_a_setsid_less_background_and_a_new_process_group_are_left_processes_and_killed(self):
        none = G.parse_profile(G.NONE_BYTES)
        r = self.step("sleep 4101.5 </dev/null >/dev/null 2>&1 &", none)
        self.assertEqual((r["reason"], r["left"]), ("left-processes", True))
        self.assertTrue(wait_gone("sleep 4101.5"))
        r = self.step("(sleep 4102.5 </dev/null >/dev/null 2>&1 &)", none)                      # double fork, same session
        self.assertEqual(r["reason"], "left-processes")
        self.assertTrue(wait_gone("sleep 4102.5"))
        r = self.step("set -m; sleep 4103.5 </dev/null >/dev/null 2>&1 & exit 4", none)        # another process group; exit decides the reason
        self.assertEqual((r["reason"], r["exit"], r["left"]), ("exit", 4, True))
        self.assertTrue(wait_gone("sleep 4103.5"))

    def test_a_process_whose_first_thread_ended_is_a_left_process(self):
        leave = {"x86_64": 60, "aarch64": 93}.get(os.uname().machine)
        if not leave:
            self.skipTest("the number of the system call is not known for this machine")
        with open(os.path.join(self.pins, "left.py"), "w") as f:
            f.write("import ctypes, fcntl, os, sys, threading, time\nf = open(sys.argv[1], 'w')\nfcntl.flock(f, fcntl.LOCK_EX)\nr, w = os.pipe()\n"
                    "if os.fork():\n    os.read(r, 1)\n    os._exit(0)\n"
                    "def rest():\n    while ') Z ' not in open('/proc/%%d/stat' %% os.getpid()).read():\n        time.sleep(0.01)\n"
                    "    os.write(w, b'x')\n    time.sleep(20)\n    os._exit(0)\n"
                    "threading.Thread(target=rest).start()\nctypes.CDLL(None).syscall(%d, 0)\n" % leave)
        home = os.path.join(self.priv, "home")
        r = self.step('exec python3 "$GATE_PINS/left.py" "%s/lock"' % home, G.parse_profile(G.NONE_BYTES))
        self.assertTrue(lock_free(home), r)
        self.assertEqual((r["reason"], r["left"]), ("left-processes", True))


def runtime_dir():
    """The caller's runtime directory when it is set to a writable directory, else "". The live tests that need it make a directory of their
    own in it and remove it at the end: a step must not reach a socket there."""
    # hermetic: allow lock (read only here; the tests make their own directory under it and remove it)
    d = os.environ.get("XDG_RUNTIME_DIR") or ""
    return d if d and os.path.isdir(d) and os.access(d, os.W_OK | os.X_OK) else ""


def sandbox_or_skip():
    ok, why = G.probe_namespaces()
    if not ok:
        raise unittest.SkipTest("the step sandbox cannot be set up on this host (probe: %s)" % why)


class Live(StepBase):
    """Steps under bwrap, looked at from inside. Skipped without namespaces."""

    @classmethod
    def setUpClass(cls):
        sandbox_or_skip()

    def test_a_passing_step_and_exit_status(self):
        r = self.step("true")
        self.assertEqual(r, {"reason": None, "exit": 0, "left": False, "detail": ""})
        r = self.step("exit 7")
        self.assertEqual((r["reason"], r["exit"], r["left"]), ("exit", 7, False))
        r = self.step("false; true")                                                              # bash -e
        self.assertEqual(r["reason"], "exit")
        r = self.step("false | cat")                                                              # pipefail
        self.assertEqual(r["reason"], "exit")
        r = self.step("kill -9 $$")
        self.assertEqual((r["reason"], r["exit"]), ("exit", 137))

    def test_a_file_in_home_is_unreadable(self):                                                  # Z01, Z02
        r = self.step('cat "%s"' % self.secret)
        self.assertEqual(r["reason"], "exit")
        self.assertNotIn("the-secret-content", self.logtext)
        r = self.step('test ! -e "%s" && test "$HOME" != "%s" && test -z "$(ls -A "$HOME")" && test -z "$(ls -A "%s")"'
                      % (self.secret, os.environ["HOME"], os.environ["HOME"]))
        self.assertEqual(r["reason"], None, self.logtext)

    def test_no_capability_and_no_new_privs(self):                                                # Z23
        r = self.step('grep -q "^NoNewPrivs:[[:space:]]*1$" /proc/self/status && '
                      'for c in CapInh CapPrm CapEff CapBnd CapAmb; do grep -q "^$c:[[:space:]]*0*$" /proc/self/status || exit 1; done')
        self.assertEqual(r["reason"], None, self.logtext)

    def test_own_ids_only(self):                                                                  # Z21
        r = self.step('test "$(id -u)" = %d && test "$(id -g)" = %d && test "$(wc -l < /proc/self/uid_map)" -eq 1 && grep -q deny /proc/self/setgroups '
                      '&& test "$(tr -s " " < /proc/self/uid_map | sed "s/^ //")" = "%d %d 1"' % (os.getuid(), os.getgid(), os.getuid(), os.getuid()))
        self.assertEqual(r["reason"], None, self.logtext)

    def test_mount_and_chown_fail_and_no_nested_user_namespace(self):                             # Z22, with what Linux gives for chown
        code = ("import ctypes, errno, os\nlibc = ctypes.CDLL(None, use_errno=True)\nos.mkdir(os.environ['TMPDIR'] + '/m')\n"
                "r = libc.mount(b'tmpfs', (os.environ['TMPDIR'] + '/m').encode(), b'tmpfs', 0, None)\n"
                "assert r != 0 and ctypes.get_errno() == errno.EPERM, ('mount', r, ctypes.get_errno())\n"
                "open(os.environ['HOME'] + '/f', 'w').close()\n"
                "try:\n    os.chown(os.environ['HOME'] + '/f', 0, 0)\n    raise SystemExit('chown to 0 worked')\n"
                "except OSError as e:\n    print('chown errno', errno.errorcode[e.errno])\n    assert e.errno in (errno.EPERM, errno.EINVAL)\n"
                "assert libc.unshare(0x10000000) != 0, 'a nested user namespace was made'\n")
        with open(os.path.join(self.pins, "perm.py"), "w") as f:
            f.write(code)
        r = self.step('python3 "$GATE_PINS/perm.py"')
        self.assertEqual(r["reason"], None, self.logtext)

    def test_setsid_and_double_fork_escapes_are_left_processes(self):                             # Z11, Z12
        for cmd, marker in (("setsid -f sleep 4201.5 </dev/null >/dev/null 2>&1", "sleep 4201.5"),
                            ("(sleep 4202.5 </dev/null >/dev/null 2>&1 &)", "sleep 4202.5"),
                            ("setsid sh -c '(sleep 4203.5 </dev/null >/dev/null 2>&1 &)'", "sleep 4203.5")):
            r = self.step(cmd)
            self.assertEqual((r["reason"], r["left"]), ("left-processes", True), (cmd, r, self.logtext))
            self.assertFalse(alive(marker), "%s is still alive after the step" % marker)
        r = self.step("sleep 4204.5 </dev/null >/dev/null 2>&1 & exit 5")
        self.assertEqual((r["reason"], r["exit"], r["left"]), ("exit", 5, True))
        self.assertFalse(alive("sleep 4204.5"))

    def test_a_step_ends_only_when_what_it_left_is_gone(self):
        home = os.path.join(self.priv, "home")
        held = Held(home, 1)
        r = self.step(held.script)
        self.assertTrue(held.let_go(self), "the step returned while a process of it still held a lock")
        self.assertEqual(r, {"reason": "left-processes", "exit": 0, "left": True, "detail": ""})

    def test_a_process_that_does_not_go_away_is_an_error_after_a_bounded_wait(self):
        held = Held(os.path.join(self.priv, "home"))
        with one_second_for_the_dead():
            start = time.monotonic()
            r = self.step(held.script)
            secs = time.monotonic() - start
        self.assertFalse(held.let_go(self))
        self.assertEqual(r, {"reason": "error", "exit": None, "left": False, "detail": "the helper did not report the step's end"})
        self.assertIn("a process that was left behind is still there", self.logtext)
        self.assertTrue(1 <= secs < 30, secs)

    def test_every_kind_of_leftover_is_gone_when_the_step_ends(self):
        lock = os.path.join(self.priv, "home", "lock")
        clone, leave = {"x86_64": (56, 60), "aarch64": (220, 93)}.get(os.uname().machine, (None, None))
        if not clone:
            self.skipTest("the numbers of the system calls are not known for this machine")
        start = ("import ctypes, fcntl, os, signal, sys, threading, time\nlibc = ctypes.CDLL(None)\nf = open(sys.argv[1], 'w')\n"
                 "fcntl.flock(f, fcntl.LOCK_EX)\nr, w = os.pipe()\nif os.fork():\n    os.read(r, 1)\n    os._exit(0)\n")
        for name, code in (
                ("stopped", "os.write(w, b'x')\nos.kill(os.getpid(), signal.SIGSTOP)\n"),
                ("forks", "os.write(w, b'x')\nwhile True:\n    if os.fork():\n        os._exit(0)\n"),
                # A clone that sends its parent no signal at its end; the raw system call, as fork() always asks for SIGCHLD.
                ("no signal", "if libc.syscall(%d, 0, 0, 0, 0, 0):\n    os._exit(0)\nos.write(w, b'x')\ntime.sleep(4206.5)\n" % clone),
                ("zombies", "for _ in range(50):\n    os.fork() or os._exit(0)\nos.write(w, b'x')\ntime.sleep(4207.5)\n"),
                ("leader gone", "threading.Thread(target=lambda: (time.sleep(0.2), os.write(w, b'x'), time.sleep(4208.5))).start()\n"
                                "libc.syscall(%d, 0)\n" % leave)):
            with self.subTest(name):
                with open(os.path.join(self.pins, "left.py"), "w") as f:
                    f.write(start + code)
                r = self.step('exec python3 "$GATE_PINS/left.py" "%s"' % lock)
                self.assertTrue(lock_free(os.path.dirname(lock)))
                self.assertEqual(r, {"reason": "left-processes", "exit": 0, "left": True, "detail": ""}, self.logtext)

    def test_an_orphan_that_ended_is_gone_while_the_step_runs(self):
        self.assertEqual(self.step(ENDED_ORPHAN), {"reason": None, "exit": 0, "left": False, "detail": ""})
        r = self.step(ENDED_ORPHAN + "(sleep 4205.5 </dev/null >/dev/null 2>&1 &)")                # one that still runs is left behind as before
        self.assertEqual((r["reason"], r["exit"], r["left"]), ("left-processes", 0, True))
        self.assertFalse(alive("sleep 4205.5"))

    def test_a_traced_main_process_that_a_signal_stops_is_a_failure_with_that_signal(self):
        # A step inherits what the caller of the suite does with the signal, and a blocked one stops nothing.
        r = self.step("exec python3 -c 'import ctypes, os, signal; signal.signal(10, signal.SIG_DFL); signal.pthread_sigmask(signal.SIG_UNBLOCK, {10}); "
                      "ctypes.CDLL(None).ptrace(0, 0, 0, 0); os.kill(os.getpid(), 10)'")
        self.assertEqual(r["exit"], 138)
        self.assertNotEqual(r["reason"], "error")

    def test_many_orphans_do_not_change_the_status(self):
        for end, code in (("exit 7", 7), ("kill -KILL $$", 137), ("kill -TERM $$", 143)):
            with self.subTest(end=end):
                r = self.step(MANY_ORPHANS + end)
                self.assertEqual((r["reason"], r["exit"]), ("exit", code))

    def test_loopback_is_up_and_a_host_listener_is_unreachable(self):                             # Z13, Z14
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        srv.setblocking(False)
        self.addCleanup(srv.close)
        port = srv.getsockname()[1]
        code = ("import socket, sys\ns = socket.socket()\ns.bind(('127.0.0.1', 0))\ns.listen(1)\nc = socket.create_connection(s.getsockname(), timeout=5)\n"
                "a, _ = s.accept()\nc.sendall(b'x')\nassert a.recv(1) == b'x'\n"
                "try:\n    socket.create_connection(('127.0.0.1', %d), timeout=3)\n    sys.exit('the host listener answered')\n"
                "except OSError:\n    pass\n" % port)
        with open(os.path.join(self.pins, "lo.py"), "w") as f:
            f.write(code)
        r = self.step('python3 "$GATE_PINS/lo.py" && test "$(sed 1,2d /proc/net/dev | cut -d: -f1 | tr -d " ")" = lo')
        self.assertEqual(r["reason"], None, self.logtext)
        with self.assertRaises(BlockingIOError):
            srv.accept()
        r = self.step('exec 3<>"/dev/tcp/127.0.0.1/%d"' % port)
        self.assertEqual(r["reason"], "exit")
        with self.assertRaises(BlockingIOError):
            srv.accept()

    def test_host_network_is_no_choice(self):                                                     # Z15
        """A profile asking for the host network is refused; a profile object that bypassed the parser still gets loopback only."""
        with self.assertRaises(G.Refused):
            G.parse_profile(prof(network="host", unshare=("pid",)))
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        srv.setblocking(False)
        self.addCleanup(srv.close)
        p = dict(G.parse_profile(prof()), network="host", unshare=["pid"])
        r = self.step('! { exec 3<>"/dev/tcp/127.0.0.1/%d"; } 2>/dev/null && test "$(sed 1,2d /proc/net/dev | cut -d: -f1 | tr -d " ")" = lo'
                      % srv.getsockname()[1], profile=p)
        self.assertEqual(r["reason"], None, self.logtext)
        with self.assertRaises(BlockingIOError):
            srv.accept()

    def unix_listener(self, path):
        """A unix socket listening on the host at path (a str, or bytes starting with NUL for the abstract namespace); the host reaches it."""
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(srv.close)
        srv.bind(path)
        srv.listen(4)
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.connect(path)                                                                            # the host reaches it: the step's failure counts
        srv.accept()[0].close()
        c.close()
        srv.setblocking(False)
        return srv

    def unix_unreachable(self, path, srv):
        """A step cannot connect to the unix socket at path, and the listener sees no connection."""
        with open(os.path.join(self.pins, "unix.py"), "w") as f:
            f.write("import socket, sys\np = sys.argv[1].encode()\np = b'\\0' + p[1:] if p.startswith(b'@') else p\n"
                    "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\ntry:\n    s.connect(p)\nexcept OSError as e:\n"
                    "    print('unreachable:', e.__class__.__name__)\n    sys.exit(0)\nsys.exit('the host socket answered')\n")
        name = "@" + path[1:].decode() if isinstance(path, bytes) else path
        r = self.step('python3 "$GATE_PINS/unix.py" "%s"' % name)
        self.assertEqual(r["reason"], None, self.logtext)
        self.assertIn("unreachable:", self.logtext)
        with self.assertRaises(BlockingIOError):
            srv.accept()

    def test_a_unix_socket_under_run_is_unreachable(self):                                        # group Z
        xdg = runtime_dir()
        where = None
        if os.path.isdir(RUN):
            for n in sorted(os.listdir(RUN)):
                d = os.path.join(RUN, n)
                if os.path.isdir(d) and not os.path.islink(d) and os.access(d, os.W_OK | os.X_OK) and not (
                        xdg and (d == xdg or G.inside(xdg, d) or G.inside(d, xdg))):
                    where = d
                    break
        if where is None:
            self.skipTest("no directory under %s outside the caller's runtime directory is writable here to make a socket in; "
                          "the runtime directory's case covers a socket under it" % RUN)
        d = tempfile.mkdtemp(prefix="qargi-gate-test.", dir=where)
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "s")
        self.unix_unreachable(path, self.unix_listener(path))

    def test_a_unix_socket_under_xdg_runtime_dir_is_unreachable(self):                            # group Z
        xdg = runtime_dir()
        if not xdg:
            self.skipTest("the caller's runtime directory is not set to a writable directory here")
        d = tempfile.mkdtemp(prefix="qargi-gate-test.", dir=xdg)
        self.addCleanup(shutil.rmtree, d, True)
        path = os.path.join(d, "s")
        self.unix_unreachable(path, self.unix_listener(path))

    def test_an_abstract_unix_socket_of_the_host_is_unreachable(self):                            # group Z
        name = ("\0qargi-gate-test-%d-%s" % (os.getpid(), os.urandom(6).hex())).encode()
        self.unix_unreachable(name, self.unix_listener(name))

    def test_an_expose_path_is_visible_read_only(self):                                           # group Z
        """A directory named in expose, with a file and a listening unix socket in it, is seen read-only through the tmpfs over its root; a
        directory beside it is not. Made under the test directory when that lies under an expose root (TMPDIR in the shared temporary
        directory), else under the caller's runtime directory."""
        xdg = runtime_dir()
        roots = [os.path.realpath(r) for r in (RUN, VAR_RUN, TMP) if os.path.isdir(r)]
        if any(G.inside(self.d, r) for r in roots):
            base = tempfile.mkdtemp(prefix="expose.", dir=self.d)
        elif xdg:
            base = tempfile.mkdtemp(prefix="qargi-gate-test.", dir=xdg)
            self.addCleanup(shutil.rmtree, base, True)
        else:
            self.skipTest("the test directory lies under no expose root and the caller's runtime directory is not set to a writable directory")
        shown, beside = os.path.join(base, "shown"), os.path.join(base, "beside")
        os.makedirs(shown)
        os.makedirs(beside)
        with open(os.path.join(shown, "seen"), "w") as f:
            f.write("seen-content\n")
        with open(os.path.join(beside, "hidden"), "w") as f:
            f.write("x\n")
        srv = self.unix_listener(os.path.join(shown, "s"))
        p = G.parse_profile(prof(expose=[shown]))
        prot = G.protected_paths(private_dir=self.priv, repo_worktree=self.repo, common_git_dir=os.path.join(self.repo, ".git"), xdg_runtime_dir=xdg)
        G.check_bind_paths(p, os.environ["HOME"], prot, xdg_runtime_dir=xdg)
        G.check_binds_exist(p)
        with open(os.path.join(self.pins, "conn.py"), "w") as f:
            f.write("import socket, sys\ns = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\ns.connect(sys.argv[1])\nprint('connected')\n")
        r = self.step('test "$(cat "{0}/seen")" = seen-content && ! touch "{0}/new" 2>/dev/null && ! {{ echo x >> "{0}/seen"; }} 2>/dev/null '
                      '&& ! rm -f "{0}/seen" 2>/dev/null && test ! -e "{1}" && test ! -e "{1}/hidden" && python3 "$GATE_PINS/conn.py" "{0}/s"'
                      .format(shown, beside), profile=p)
        self.assertEqual(r["reason"], None, self.logtext)
        self.assertIn("connected", self.logtext)
        self.assertEqual(sorted(os.listdir(shown)), ["s", "seen"])
        with open(os.path.join(shown, "seen")) as f:
            self.assertEqual(f.read(), "seen-content\n")
        srv.setblocking(True)
        srv.settimeout(5)
        srv.accept()[0].close()                                                                    # the step's connection, through the read-only bind

    def test_the_clone_git_is_read_only_the_repository_hidden_its_objects_readable(self):         # Z07, Z08
        self.assertEqual(self.step("git config --local x.y 1")["reason"], "exit")
        self.assertEqual(self.step("git update-ref refs/heads/evil HEAD")["reason"], "exit")
        r = self.step('echo new > tracked.txt && test "$(cat tracked.txt)" = new && '
                      'test ! -e "%s/.git/config" && test ! -e "%s/tracked.txt" && git cat-file -e "%s"'
                      % (self.repo, self.repo, self.commit))
        self.assertEqual(r["reason"], None, self.logtext)

    def test_protected_and_shared_areas_are_hidden_private_ones_are_bound(self):                  # Z06, Z10, Z17
        outside = os.path.join(self.d, "beside.txt")
        with open(outside, "w") as f:
            f.write("x\n")
        # A file beside the scratch, in the test's temporary directory and in no protected path: hidden when that directory lies in a shared
        # area (/tmp, /var/tmp, /dev/shm: how the suite runs), visible otherwise. The private HOME, TMPDIR and clone below the same area are
        # bound back after the hiding tmpfs, so they stay writable wherever TMPDIR is (the area holds their mount points, so it is not empty).
        fd, shared = tempfile.mkstemp(prefix="shared.", dir=os.path.dirname(self.d))
        os.close(fd)
        self.addCleanup(os.remove, shared)
        in_shared = any(G.inside(os.path.realpath(shared), os.path.realpath(a)) for a in G.SHARED_TMP if os.path.isdir(a))
        r = self.step('test ! -e "%s" && test ! -e "%s/info" && echo 1 > "$HOME/h" && echo 1 > "$TMPDIR/t" && echo 1 > new.txt && test -d "$GATE_PINS" '
                      # hermetic: allow tmp (inside the sandbox: /dev/shm is the step's own tmpfs, thrown away with it)
                      '&& ! touch "$GATE_PINS/w" && ! touch /usr/w 2>/dev/null && echo 1 > /dev/shm/x && %s'
                      % (outside, self.priv, ('test ! -e "%s"' if in_shared else 'test -e "%s"') % shared), protected_extra=[self.d])
        self.assertEqual(r["reason"], None, self.logtext)
        self.assertTrue(os.path.isfile(os.path.join(self.clone, "new.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.priv, "home", "h")))
        self.assertTrue(os.path.isfile(os.path.join(self.priv, "tmp", "t")))
        self.assertFalse(os.path.exists(os.path.join(self.pins, "w")))

    def test_the_environment_is_the_allowlist(self):                                              # Z19, Z20
        p = G.parse_profile(prof(passed=["Y", "Z"], sets=[("LANG", "C"), ("X", "1")]))
        r = self.step('test "$X" = 1 && test "$Y" = 3 && test -z "${Z+x}" && test "$LANG" = C && test -z "${SECRET_VAR+x}" && echo "PATH=$PATH"',
                      profile=p, caller={"PATH": SYS_PATH, "X": "2", "Y": "3", "SECRET_VAR": "s"})
        self.assertEqual(r["reason"], None, self.logtext)
        self.assertIn("PATH=%s" % SYS_PATH, self.logtext)

    def test_ro_and_overlay_binds(self):                                                          # Z04, Z05
        cache = os.path.join(self.d, "cache")
        os.makedirs(cache)
        with open(os.path.join(cache, "old"), "w") as f:
            f.write("old\n")
        ro = G.parse_profile(prof(binds=[("ro", cache)]))
        self.assertEqual(self.step('test "$(cat %s/old)" = old && echo x > "%s/new"' % (cache, cache), profile=ro)["reason"], "exit")
        self.assertEqual(sorted(os.listdir(cache)), ["old"])
        ok, why = G.probe_overlay(self.priv)
        if not ok:
            self.skipTest("bwrap cannot overlay here (probe: %s)" % why)
        ov = G.parse_profile(prof(binds=[("overlay", cache)]))
        r = self.step('echo x > "%s/new" && echo y >> "%s/old" && test -f "%s/new"' % (cache, cache, cache), profile=ov)
        self.assertEqual(r["reason"], None, self.logtext)
        self.assertEqual(sorted(os.listdir(cache)), ["old"])
        with open(os.path.join(cache, "old")) as f:
            self.assertEqual(f.read(), "old\n")
        self.assertFalse(os.path.exists(os.path.join(self.priv, "overlay")))

    def test_a_bind_gone_after_the_check_is_no_containment(self):                                 # Z24, without the timing
        gone = os.path.join(self.d, "gone")
        os.makedirs(gone)
        p = G.parse_profile(prof(binds=[("ro", gone)]))
        G.check_binds_exist(p)
        os.rmdir(gone)
        r = self.step("true", profile=p)
        self.assertEqual((r["reason"], r["exit"]), ("no-containment", None), r)

    def test_the_helper_refuses_a_view_it_cannot_prove(self):
        """The helper's own checks have teeth: an expectation the sandbox does not meet is no-containment, and the step never runs."""
        real = G.expect
        marker = os.path.join(self.priv, "home", "ran")
        for key, bad, said in (("writable", [], "read-write"), ("tmpfs", ["/usr"], "not hidden"), ("uid", os.getuid() + 1, "ids"),
                               ("expose", ["/usr/bin"], "not a read-only mount")):
            with mock.patch.object(G, "expect", lambda p, v, step=True, key=key, bad=bad: dict(real(p, v, step), **{key: bad})):
                r = self.step('touch "%s"' % marker)
            self.assertEqual(r["reason"], "no-containment", (key, r))
            self.assertIn(said, r["detail"], key)
            self.assertFalse(os.path.exists(marker), "the step ran although the helper refused (%s)" % key)
        # a bwrap line without the new network namespace, or without the tmpfs over /run, is refused from inside
        real_prefix, real_base = G.bwrap_prefix, G.view_base

        def no_net(*a, **kw):
            return [x for x in real_prefix(*a, **kw) if x != "--unshare-net"]

        def no_run_tmpfs(view, profile):
            argv, out, i = real_base(view, profile), [], 0
            while i < len(argv):
                if argv[i] == "--tmpfs" and argv[i + 1] == os.path.realpath(RUN):
                    i += 2
                    continue
                out.append(argv[i])
                i += 1
            return out
        cases = [("bwrap_prefix", no_net, "net namespace is the gate's")]
        if os.path.isdir(RUN):
            cases.append(("view_base", no_run_tmpfs, "%s is not hidden" % os.path.realpath(RUN)))
        for name, fake, said in cases:
            with mock.patch.object(G, name, fake):
                r = self.step('touch "%s"' % marker)
            self.assertEqual(r["reason"], "no-containment", (name, r))
            self.assertIn(said, r["detail"], name)
            self.assertFalse(os.path.exists(marker), "the step ran although the helper refused (%s)" % name)

    def test_a_read_write_mount_is_accepted_only_under_a_mount_of_the_view(self):
        q, area, real, marker = TMP + "/q", os.path.realpath(TMP), G.view_base, os.path.join(self.priv, "home", "ran")
        low, cover = ["--tmpfs", q], ["--tmpfs", q, "--remount-ro", q]
        said = " (tmpfs) is mounted read-write and is not a writable part of the view"
        # under: mounts made before the view's own /proc and the tmpfs of the hidden areas, which then lie over them.
        for under, over, refused in (
                (["--tmpfs", area, "--tmpfs", area + "/low"], [], None), (["--tmpfs", "/proc/tty"], [], None),
                ([], low, q + said), ([], low + cover, q + said),                                     # a cover that is not one of the view's hidden areas
                ([], ["--tmpfs", q + "/low"] + cover, q + "/low" + said),
                ([], low + ["--tmpfs", q + "2"], q + said + "; the same holds for " + q + "2 (tmpfs)")):
            def base(v, p, under=under, over=over):
                argv = real(v, p)
                return argv[:3] + under + argv[3:] + over                                         # the first three bind /

            with self.subTest(" ".join(under + over)), mock.patch.object(G, "view_base", base):
                r = self.step('touch "%s"' % marker)
                self.assertEqual((r["reason"], r["detail"]), ("no-containment", refused) if refused else (None, ""))
                self.assertEqual(os.path.exists(marker), not refused)
                if not refused:
                    os.remove(marker)

    def test_a_step_that_kills_the_helper_is_an_error_not_a_pass(self):
        r = self.step("kill -9 $PPID; sleep 5")
        self.assertEqual(r["reason"], "error", r)

    def test_the_report_cannot_be_forged_through_proc(self):
        r = self.step("for n in $(seq 0 40); do { printf '%s\\n' '{\"exit\": 0, \"left\": false, \"phase\": \"done\"}' > /proc/$PPID/fd/$n; } 2>/dev/null || true; done; "
                      "ls /proc/$PPID/fd >/dev/null 2>&1 && echo HELPER-FDS-VISIBLE; exit 9")
        self.assertEqual((r["reason"], r["exit"]), ("exit", 9), r)
        self.assertNotIn("HELPER-FDS-VISIBLE", self.logtext)

    def test_a_step_makes_terminals_and_reaches_none_of_the_callers(self):
        """The gate runs in a session whose controlling terminal is a pseudo-terminal of the test. The step tries every way to it."""
        look = os.path.join(self.pins, "look.py")
        with open(look, "w") as f:
            f.write("""import errno, fcntl, os, pty, sys, termios
def fails(call, *want):
    try:
        call()
    except OSError as e:
        assert e.errno in want, e
    else:
        raise SystemExit('not refused')
fails(lambda: os.open('/dev/tty', os.O_RDWR), errno.ENXIO)
assert os.listdir('/dev/pts') == ['ptmx'], os.listdir('/dev/pts')
assert not os.path.exists('/dev/console')
fails(lambda: os.mknod(os.environ['TMPDIR'] + '/tty', 0o20600, os.makedev(5, 0)), errno.EPERM)
for fd in range(3):
    assert not os.isatty(fd)
    fails(lambda: fcntl.ioctl(fd, termios.TIOCSTI, b'X'), errno.ENOTTY, errno.EINVAL, errno.EBADF)
for name in ('/dev/x', '/dev/pts/x'):
    fails(lambda: os.open(name, os.O_WRONLY | os.O_CREAT), errno.EROFS, errno.EACCES, errno.EPERM)
pid, master = pty.fork()
if pid == 0:
    os.write(1, os.ttyname(0).encode())
    with open('/dev/tty', 'w') as t:
        t.write(' STEP-MARK')
    os._exit(0)
got = b''
while True:
    try:
        got += os.read(master, 100)
    except OSError:
        break
assert os.waitpid(pid, 0)[1] == 0
assert got == b'/dev/pts/0 STEP-MARK', got
for n in range(5):
    m, s = pty.openpty()
    os.write(s, b'STEP-MARK')
print('terminal ok')
""")
        run = ("import json, os, sys\nsys.path.insert(0, %r)\nimport gate_sandbox as G\np = G.parse_profile(G.TERMINAL_BYTES)\n"
               "v = G.View(%r, %r, %r, %r, protected=[%r])\nfd = os.open(%r, os.O_WRONLY | os.O_CREAT, 0o600)\nopen('/dev/tty', 'w').write('GATE-MARK')\n"
               "r = G.run_step(p, v, ['python3', '-I', %r], {'PATH': %r, 'HOME': %r, 'TMPDIR': %r}, fd)\nopen(%r, 'w').write(json.dumps(r))\n"
               % (os.path.join(ROOT, "lib"), self.clone, os.path.join(self.priv, "home"), os.path.join(self.priv, "tmp"), self.pins, self.priv,
                  self.log, look, SYS_PATH, os.path.join(self.priv, "home"), os.path.join(self.priv, "tmp"), os.path.join(self.d, "result")))
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        name = os.ttyname(slave)
        gate = subprocess.Popen([sys.executable, "-I", "-c", "import os, sys; os.setsid(); fd = os.open(%r, os.O_RDWR); exec(sys.argv[1])" % name, run],
                                stdin=slave, stdout=slave, stderr=slave)
        self.assertEqual(gate.wait(60), 0)
        with open(self.log) as f:
            log = f.read()
        with open(os.path.join(self.d, "result")) as f:
            self.assertEqual(json.load(f), {"reason": None, "exit": 0, "left": False, "detail": ""}, log)
        self.assertEqual(log, "terminal ok\n")
        shown = b""
        while select.select([master], [], [], 0)[0]:
            shown += os.read(master, 4096)
        self.assertEqual(shown, b"GATE-MARK")
        self.assertEqual(select.select([slave], [], [], 0)[0], [])

    def test_a_terminal_that_is_not_the_steps_own_is_refused(self):
        p, real, marker = G.parse_profile(G.TERMINAL_BYTES), G.view_base, os.path.join(self.priv, "home", "ran")
        self.assertEqual(G.probe_namespaces(p), (True, ""))
        for args, said in ((["--dev-bind", "/dev/pts", "/dev/pts"], "/dev/pts is not a new and empty devpts"),
                           (["--dev-bind", "/dev", "/dev"], "/dev/shm is not hidden")):   # hermetic: allow tmp (the message; nothing is written there)
            with self.subTest(args), mock.patch.object(G, "view_base", lambda v, p, args=args: real(v, p) + args):
                r = self.step('touch "%s"' % marker, profile=p)
                self.assertEqual(r["reason"], "no-containment", r)
                self.assertIn(said, r["detail"])
                self.assertFalse(os.path.exists(marker))

    def test_the_default_profile_has_no_terminal(self):
        r = self.step("test ! -e /dev/ptmx && test ! -e /dev/pts && test ! -e /dev/tty")
        self.assertEqual(r["reason"], None, self.logtext)

    def test_a_private_terminal_gives_no_other_right(self):
        p = G.parse_profile(G.TERMINAL_BYTES)
        r = self.step('grep -q "^NoNewPrivs:[[:space:]]*1$" /proc/self/status && '
                      'for c in CapInh CapPrm CapEff CapBnd CapAmb; do grep -q "^$c:[[:space:]]*0*$" /proc/self/status || exit 1; done; '
                      'test "$(id -u):$(id -g)" = %d:%d && grep -q deny /proc/self/setgroups && ! unshare -Ur true && test ! -e "%s"'
                      % (os.getuid(), os.getgid(), self.secret), profile=p)
        self.assertEqual(r["reason"], None, self.logtext)

    def test_the_sandbox_dies_with_the_gate(self):                                                # Z16
        script = os.path.join(self.d, "gate.py")
        with open(script, "w") as f:
            f.write("import sys, os\nsys.path.insert(0, %r)\nimport gate_sandbox as G\np = G.parse_profile(G.DEFAULT_BYTES)\n"
                    "v = G.View(%r, %r, %r, %r)\nG.run_step(p, v, ['sh', '-c', 'sleep 4301.5'], {'PATH': %r, 'HOME': %r, 'TMPDIR': %r}, 2)\n"
                    % (os.path.join(ROOT, "lib"), self.clone, os.path.join(self.priv, "home"), os.path.join(self.priv, "tmp"), self.pins, SYS_PATH,
                       os.path.join(self.priv, "home"), os.path.join(self.priv, "tmp")))
        gate = subprocess.Popen([sys.executable, "-I", script], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 10
        while not alive("sleep 4301.5") and time.monotonic() < end:
            time.sleep(0.05)
        self.assertTrue(alive("sleep 4301.5"), "the step did not start")
        gate.send_signal(signal.SIGKILL)
        gate.wait()
        self.assertTrue(wait_gone("sleep 4301.5"), "the step outlived the gate")

    def test_the_probe_passes_and_the_namespaces_are_not_the_gates(self):
        self.assertEqual(G.probe_namespaces(G.parse_profile(prof(unshare=("cgroup", "ipc", "net", "pid", "uts")))), (True, ""))
        G.check_available(G.parse_profile(G.DEFAULT_BYTES), self.priv)
        r = self.step('test "$(readlink /proc/self/ns/pid)" != "%s" && test "$(readlink /proc/self/ns/net)" != "%s" && test ! -d /proc/%d && test -z "$(ls /proc/$PPID/fd 2>/dev/null)"'
                      % (os.readlink("/proc/self/ns/pid"), os.readlink("/proc/self/ns/net"), os.getpid()))
        self.assertEqual(r["reason"], None, self.logtext)


class Doctor(unittest.TestCase):
    def test_restriction_hints_read_the_kernel_settings(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        os.makedirs(os.path.join(d, "kernel"))
        os.makedirs(os.path.join(d, "user"))
        self.assertEqual(G.restriction_hints(d), [])
        with open(os.path.join(d, "kernel", "apparmor_restrict_unprivileged_userns"), "w") as f:
            f.write("1\n")
        with open(os.path.join(d, "user", "max_user_namespaces"), "w") as f:
            f.write("100\n")
        self.assertEqual(len(G.restriction_hints(d)), 1)
        self.assertIn("AppArmor", G.restriction_hints(d)[0])

    def test_doctor_lines(self):
        base = {"bwrap": "/usr/bin/bwrap", "version": "0.11.0", "hints": [], "overlay": (True, "")}
        self.assertEqual(G.doctor_lines(dict(base, namespaces=(True, ""))), [])
        line = G.doctor_lines(dict(base, namespaces=(False, "bwrap: setting up uid map: Permission denied"), hints=["AppArmor restricts"], overlay=None))
        self.assertEqual(len(line), 1)
        self.assertTrue(line[0].startswith("expected: bwrap cannot make") and "uid map" in line[0] and "AppArmor" in line[0], line)
        line = G.doctor_lines(dict(base, namespaces=(True, ""), overlay=(False, "forced")))
        self.assertTrue(line[0].startswith("expected: bwrap cannot overlay here (probe: forced)"), line)

    def test_the_command(self):
        env = dict(os.environ, **{G.NO_OVERLAY_SWITCH: "1"})
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "gate_sandbox.py"), "doctor"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        ok, _ = G.probe_namespaces()
        if ok:
            self.assertRegex(r.stdout, r"^expected: bwrap cannot overlay here \(probe: forced off by QARGI_GATE_TEST_NO_OVERLAY=1")
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "gate_sandbox.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()

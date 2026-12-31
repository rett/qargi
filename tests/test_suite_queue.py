#!/usr/bin/env python3
"""The queue of the whole-suite runs (lib/suite_queue.py): first in, first out with three waiters, the waiter file of a dead pid skipped, a holder killed with
SIGKILL freeing the slot, the bounded wait that refuses and names the holder, the one line of the wait that is printed again only when the holder or the position
changes, the modes of the files, `status` (text and --json against its registry file), and the expected ends and starts (from a written history, --expect and a
clock of the test's own). Hermetic, no fixed sleep: every wait is a bounded poll for a file or a
line. Run: python3 tests/test_suite_queue.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import fcntl
import io
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
SQ = os.path.join(LIB, "suite_queue.py")
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, LIB)
import suite_queue as Q  # noqa: E402
import jsonkind as K  # noqa: E402

# What the shell of a verb does (lib/suite_queue.sh), as a process of its own: it opens the lock file, asks `acquire` to take the flock on that descriptor, says when
# it holds the slot (the time of its monotonic clock, which every process of the machine shares), and holds it until it is told to let go (mode hold) or at once (auto).
HELPER = r'''
import os, subprocess, sys, time
sq, state, name, mode = sys.argv[1:5]
bound = sys.argv[5:6]
d = subprocess.run([sys.executable, "-I", sq, "prepare", "--state", state], check=True, capture_output=True, text=True).stdout.strip()
fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
cmd = [sys.executable, "-I", sq, "acquire", "--state", state, "--fd", str(fd), "--owner", str(os.getpid()), "--project", "app", "--verb", "feature verify",
       "--name", name, "--head", "a" * 40, "--poll", "0.02", "--result", os.path.join(state, "result." + name)] + (["--bound", bound[0]] if bound else [])
rc = subprocess.run(cmd, pass_fds=[fd]).returncode
print("rc=%d mono=%d" % (rc, time.monotonic_ns()), flush=True)
if rc == 0:
    if mode == "hold":
        sys.stdin.readline()
    subprocess.run([sys.executable, "-I", sq, "release", "--state", state, "--owner", str(os.getpid())], check=True)
    print("released", flush=True)
'''


def until(predicate, what, timeout=20.0):
    """Polls a condition, bounded: no fixed sleep decides anything."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.01)
    raise AssertionError("timed out waiting for " + what)


class Helper:
    """A process that waits for the slot like the shell of a verb does; its lines on standard output and standard error are kept."""

    def __init__(self, state, name, mode="hold", bound=None):
        self.start([sys.executable, "-I", "-c", HELPER, SQ, state, name, mode] + ([str(bound)] if bound is not None else []), name)

    def start(self, args, name, env=None):
        self.p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        self.name, self.out, self.err = name, [], []
        self.threads = []
        for stream, into in ((self.p.stdout, self.out), (self.p.stderr, self.err)):
            t = threading.Thread(target=lambda s=stream, i=into: [i.append(line.rstrip("\n")) for line in s], daemon=True)
            t.start()
            self.threads.append(t)

    def line(self, prefix):
        return until(lambda: next((l for l in self.out if l.startswith(prefix)), None), "%s: a line %r (have %r, stderr %r)" % (self.name, prefix, self.out, self.err))

    def taken(self):
        """The monotonic time at which it held the slot."""
        line = self.line("rc=")
        assert line.startswith("rc=0 "), "%s did not take the slot: %r %r" % (self.name, self.out, self.err)
        return int(line.split("mono=")[1])

    def let_go(self):
        self.p.stdin.write("release\n")
        self.p.stdin.flush()
        self.line("released")

    def kill(self):
        self.p.kill()

    def close(self):
        try:
            self.p.kill()
        except OSError:
            pass
        self.p.wait()
        for t in self.threads:
            t.join(10)
        for f in (self.p.stdin, self.p.stdout, self.p.stderr):
            try:
                f.close()
            except OSError:
                pass


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="sq.")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        self.dir = os.path.join(self.state, "suite-queue")
        self.helpers = []

    def tearDown(self):
        for h in self.helpers:
            h.close()
        subprocess.run(["rm", "-rf", self.tmp])

    def helper(self, name, mode="hold", bound=None):
        h = Helper(self.state, name, mode, bound)
        self.helpers.append(h)
        return h

    def waits(self, helper):
        """The waiter file of helper once it is whole: wait.PID.START, never the NAME.tmp.PID its first write is renamed from (lib/lane.py _atomic). Until the
        rename the queue has no file of the helper, so a listing, a status or a run that comes next would not find it in line."""
        if not os.path.isdir(self.dir):
            return []
        return [n for n in os.listdir(self.dir) if re.fullmatch(r"wait\.%d\.[0-9]+" % helper.p.pid, n)]

    def run_cli(self, *args, **kw):
        return subprocess.run([sys.executable, "-I", SQ] + list(args), capture_output=True, text=True, **kw)

    def status(self):
        r = self.run_cli("status", "--state", self.state, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(K.validate(K.registry_path("qargi-suite-queue"), r.stdout), [])
        return json.loads(r.stdout)


class Order(Base):
    def test_three_waiters_are_served_in_the_order_they_came(self):
        a = self.helper("holder")
        a.taken()
        waiters = []
        for name in ("first", "second", "third"):          # each is known to wait before the next starts: the order of arrival is not a race
            h = self.helper(name, "auto")
            until(lambda h=h: self.waits(h), "the waiter file of " + name)
            waiters.append(h)
        doc = self.status()
        self.assertEqual([w["name"] for w in doc["waiting"]], ["first", "second", "third"])
        self.assertEqual([w["position"] for w in doc["waiting"]], [1, 2, 3])
        a.let_go()
        times = [h.taken() for h in waiters]
        self.assertEqual(times, sorted(times), "served out of order: %r" % times)
        self.assertEqual(len(set(times)), 3)
        for h in waiters:
            h.line("released")
        self.assertEqual(self.status()["state"], "free")
        self.assertEqual([n for n in os.listdir(self.dir) if n.startswith("wait.")], [])

    def test_a_waiter_file_of_a_dead_pid_is_skipped_and_removed(self):
        dead = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
        dead.wait()
        d = Q.prepare(self.state)
        # a file that claims the head of the line: the oldest time, the pid of a process that is gone; and one of a pid that lives but with another start token (a reused pid)
        for name in ("wait.%d.123456" % dead.pid, "wait.%d.1" % os.getpid()):
            with open(os.path.join(d, name), "w") as f:
                json.dump({"schema": 1, "pid": int(name.split(".")[1]), "start": name.split(".")[2], "project": "app", "verb": "feature verify", "name": "ghost", "enqueued": 1}, f)
        self.assertEqual(Q.waiters(d), [])
        self.assertEqual(self.status()["waiting"], [])
        h = self.helper("alive", "auto")
        self.assertTrue(h.taken() > 0)
        left = [n for n in os.listdir(d) if n.startswith("wait.")]
        self.assertEqual(left, [], "the stale files stay: %r" % left)

    def test_the_owner_that_is_gone_ends_the_wait(self):
        dead = subprocess.Popen([sys.executable, "-I", "-c", "pass"])
        dead.wait()
        d = Q.prepare(self.state)
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        try:
            r = self.run_cli("acquire", "--state", self.state, "--fd", str(fd), "--owner", str(dead.pid), "--verb", "x", "--name", "y", pass_fds=[fd])
        finally:
            os.close(fd)
        self.assertEqual(r.returncode, Q.EX_GONE, r.stderr)
        self.assertEqual(os.listdir(d), ["lock"])


class Holder(Base):
    def test_a_holder_killed_with_sigkill_frees_the_slot(self):
        a = self.helper("doomed")
        a.taken()
        self.assertEqual(self.status()["holder"]["name"], "doomed")
        b = self.helper("next", "auto")
        until(lambda: self.waits(b), "the waiter file of next")
        self.assertNotIn("rc=", " ".join(b.out))
        a.kill()
        b.taken()                                           # the kernel let go of the lock when the process died: nothing else did
        b.line("released")
        self.assertEqual(self.status()["state"], "free")

    def test_the_record_of_a_killed_holder_names_nobody(self):
        a = self.helper("doomed")
        a.taken()
        a.kill()
        a.p.wait()
        until(lambda: self.status()["state"] == "free", "the slot to be free")
        self.assertTrue(os.path.exists(os.path.join(self.dir, "holder.json")), "the record of a killed run is left behind (advisory)")
        doc = self.status()
        self.assertIsNone(doc["holder"])
        self.assertEqual(Q.live_holder(self.dir), None)
        self.assertIn("free", self.run_cli("status", "--state", self.state).stdout)

    def test_release_removes_only_the_record_of_its_owner(self):
        a = self.helper("mine")
        a.taken()
        other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(30)"])
        try:
            self.assertEqual(self.run_cli("release", "--state", self.state, "--owner", str(other.pid)).returncode, 0)
            self.assertTrue(os.path.exists(os.path.join(self.dir, "holder.json")), "the record of another run was removed")
        finally:
            other.kill()
            other.wait()
        a.let_go()
        self.assertFalse(os.path.exists(os.path.join(self.dir, "holder.json")))

    def test_the_files_and_the_directory_are_private(self):
        a = self.helper("mode")
        a.taken()
        b = self.helper("mode2", "auto")
        until(lambda: self.waits(b), "the waiter file")
        self.assertEqual(stat.S_IMODE(os.stat(self.dir).st_mode), 0o700)
        for n in os.listdir(self.dir):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.dir, n)).st_mode), 0o600, n)
        with open(os.path.join(self.dir, "holder.json")) as f:
            rec = json.load(f)
        self.assertEqual({k: rec[k] for k in ("project", "verb", "name", "head")}, {"project": "app", "verb": "feature verify", "name": "mode", "head": "a" * 40})
        self.assertEqual(rec["pid"], a.p.pid)
        self.assertEqual(sorted(rec), ["head", "name", "pid", "project", "schema", "start", "started", "verb"])

    def test_pids_name_the_holder_and_the_waiters(self):
        a = self.helper("holder")
        a.taken()
        b = self.helper("waiter", "auto")
        until(lambda: self.waits(b), "the waiter file")
        pids = self.run_cli("pids", "--state", self.state).stdout.split()
        self.assertEqual(pids, [str(a.p.pid), str(b.p.pid)])


class Bound(Base):
    def test_a_bound_that_runs_out_refuses_and_names_the_holder(self):
        a = self.helper("busyone")
        a.taken()
        d = Q.prepare(self.state)
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        result = os.path.join(self.tmp, "result")
        try:
            r = self.run_cli("acquire", "--state", self.state, "--fd", str(fd), "--owner", str(os.getpid()), "--project", "app", "--verb", "release verify", "--name", "0.3.10",
                             "--bound", "0", "--result", result, pass_fds=[fd])
        finally:
            os.close(fd)
        self.assertEqual(r.returncode, Q.EX_BUSY, r.stderr)
        with open(result) as f:
            text = f.read().splitlines()
        self.assertIn("status=busy", text)
        self.assertIn("holder=app feature verify busyone", text)
        self.assertIn("position 1, holder is app feature verify busyone", r.stderr)
        self.assertEqual([n for n in os.listdir(d) if n.startswith("wait.")], [], "a refused run left its waiter file")
        self.assertEqual(self.status()["holder"]["name"], "busyone", "the holder was disturbed")

    def test_a_bound_of_zero_takes_a_free_slot(self):
        d = Q.prepare(self.state)
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        try:
            r = self.run_cli("acquire", "--state", self.state, "--fd", str(fd), "--owner", str(os.getpid()), "--verb", "feature verify", "--name", "x", "--bound", "0", pass_fds=[fd])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stderr, "", "nothing is printed when there was nothing to wait for")
            self.assertEqual(self.status()["holder"]["name"], "x")
            self.assertEqual(self.status()["state"], "held")
        finally:
            os.close(fd)                                    # the descriptor of the owner closes: the slot is free again
        until(lambda: self.status()["state"] == "free", "the slot to be free")

    def test_a_bound_of_zero_does_not_pass_a_run_that_is_ahead(self):
        a = self.helper("holder")
        a.taken()
        b = self.helper("ahead", "auto")
        until(lambda: self.waits(b), "the waiter file")
        a.let_go()
        b.line("rc=")
        # a free slot with a run ahead is not taken by a run that came later; the one ahead has finished by now, so the order is the test's, not a race: hold again and queue
        c = self.helper("holder2")
        c.taken()
        d = self.helper("ahead2", "auto")
        until(lambda: self.waits(d), "the waiter file")
        lock = os.open(os.path.join(self.dir, "lock"), os.O_RDONLY)
        try:
            r = self.run_cli("acquire", "--state", self.state, "--fd", str(lock), "--owner", str(os.getpid()), "--verb", "feature verify", "--name", "late", "--bound", "0", pass_fds=[lock])
        finally:
            os.close(lock)
        self.assertEqual(r.returncode, Q.EX_BUSY)
        self.assertIn("position 2", r.stderr)


class ProbeRace(Base):
    """A probe of the lock (`suite status`, the line of another waiter) holds it for a moment. A run that comes at that moment, with a bound that is out (--queue-wait 0, or
    the end of the bound), is not told the slot is busy: it tries again. The probe is a real flock on a descriptor of its own, let go by the test at the first pause."""

    def setUp(self):
        super().setUp()
        self.d = Q.prepare(self.state)
        self.fd = os.open(os.path.join(self.d, "lock"), os.O_RDONLY)
        self.addCleanup(lambda: os.close(self.fd))
        self.probe = os.open(os.path.join(self.d, "lock"), os.O_RDONLY)
        fcntl.flock(self.probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.open = True
        self.addCleanup(self.drop)
        self.pauses = 0
        real = time.sleep

        def pause(seconds):
            self.pauses += 1
            if self.pauses >= self.after:
                self.drop()
            real(0)
        self.after = 1
        p = mock.patch.object(Q.time, "sleep", pause)
        p.start()
        self.addCleanup(p.stop)

    def drop(self):
        if self.open:
            self.open = False
            os.close(self.probe)

    def run_acquire(self, bound):
        return Q.acquire(self.d, self.fd, os.getpid(), Q.info("app", "feature verify", "racer", ""), bound=bound, err=io.StringIO(), poll=0.01, parents=[])

    def test_a_bound_of_zero_is_not_refused_by_a_probe_that_is_there_at_that_moment(self):
        status, waited, holder = self.run_acquire(0)
        self.assertEqual((status, holder), ("ok", ""))
        self.assertEqual(self.status()["holder"]["name"], "racer")
        self.assertEqual([n for n in os.listdir(self.d) if n.startswith("wait.")], [])

    def test_the_end_of_a_bound_is_not_refused_by_a_probe_either(self):
        ticks = iter([0.0] + [30.0] * 50)                   # the run came at 0; at its first look the bound of 5 seconds is long out
        status, waited, holder = Q.acquire(self.d, self.fd, os.getpid(), Q.info("app", "feature verify", "racer", ""), bound=5, err=io.StringIO(), poll=0.01,
                                           parents=[], clock=lambda: next(ticks))
        self.assertEqual((status, waited), ("ok", 30))
        self.assertEqual(self.pauses, 1, "it took the slot at the first try after the pause, not by polling on")

    def test_a_lock_that_stays_held_is_still_busy_after_the_tries(self):
        self.after = 10 ** 6                                # the probe is never let go: another holder
        status, waited, holder = self.run_acquire(0)
        self.assertEqual(status, "busy")
        self.assertEqual(self.pauses, Q.RETRIES, "the tries are the ones named, and no more")

    def test_describe_asks_the_lock_once(self):
        calls = []
        with mock.patch.object(Q, "lock_held", side_effect=lambda d: calls.append(d) or True):
            Q.describe(self.d, 1)
        self.assertEqual(len(calls), 1, "each call of lock_held may take a probe lock")


class Reentry(Base):
    """A whole-suite run started from inside the suite that holds the slot would wait for itself: it is refused at once, with no bound given."""

    def test_the_holder_is_a_parent_of_the_run_that_waits(self):
        d = Q.prepare(self.state)
        held = os.open(os.path.join(d, "lock"), os.O_RDONLY)             # the slot is held, by a descriptor of its own
        fcntl.flock(held, fcntl.LOCK_EX)
        me = Q.who(os.getppid())                                         # the holder is a parent of this test, which is the owner of the run that waits
        Q._write(os.path.join(d, Q.RECORD), dict(Q.info("app", "feature verify", "outer", "a" * 40), schema=1, pid=me["pid"], start=me["start"], started=int(time.time())))
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        result = os.path.join(self.tmp, "result")
        try:
            r = self.run_cli("acquire", "--state", self.state, "--fd", str(fd), "--owner", str(os.getpid()), "--verb", "suite run", "--name", "inner", "--result", result,
                             pass_fds=[fd], timeout=30)
        finally:
            os.close(fd)
            os.close(held)
        self.assertEqual(r.returncode, Q.EX_REENTRY, r.stderr)
        with open(result) as f:
            text = f.read().splitlines()
        self.assertIn("status=reentry", text)
        self.assertIn("holder=app feature verify outer", text)
        self.assertEqual([n for n in os.listdir(d) if n.startswith("wait.")], [], "a refused run left its waiter file")

    def test_a_holder_that_is_no_parent_is_waited_for(self):
        self.assertNotIn(os.getpid(), Q.ancestors(os.getpid()))
        self.assertIn(os.getppid(), Q.ancestors(os.getpid()))
        a = self.helper("unrelated")
        a.taken()
        d = Q.prepare(self.state)
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        try:
            r = self.run_cli("acquire", "--state", self.state, "--fd", str(fd), "--owner", str(os.getpid()), "--verb", "suite run", "--name", "inner", "--bound", "0", pass_fds=[fd])
        finally:
            os.close(fd)
        self.assertEqual(r.returncode, Q.EX_BUSY, r.stderr)


class Line(Base):
    """The one line of the wait, with a clock and a sleep that are the test's own."""

    def hold(self):
        d = Q.prepare(self.state)
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.holder_fd = fd
        self.addCleanup(os.close, fd)
        Q._write(os.path.join(d, Q.RECORD), dict(Q.info("app", "feature verify", "one", "b" * 40), schema=1, pid=os.getpid(), start=Q.L.token(os.getpid()), started=int(time.time()) - 125))
        return d

    def test_the_line_is_printed_once_and_again_only_when_something_changes(self):
        d = self.hold()
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        self.addCleanup(os.close, fd)
        now = [0.0]
        calls = []
        other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"])      # another process that holds the slot, from the sixth poll on
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)

        def sleep(seconds):
            calls.append(seconds)
            now[0] += seconds
            if len(calls) == 6:
                Q._write(os.path.join(d, Q.RECORD), dict(Q.info("app", "release verify", "two", "c" * 40), schema=1, pid=other.pid, start=Q.L.token(other.pid), started=int(time.time())))
        err = io.StringIO()
        with mock.patch.object(Q.time, "sleep", sleep):
            status, waited, holder = Q.acquire(d, fd, os.getpid(), Q.info("app", "feature verify", "waits", ""), bound=10, err=err, poll=1.0, clock=lambda: now[0])
        self.assertEqual((status, waited, holder), ("busy", 10, "app release verify two"))
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 2, lines)
        self.assertEqual(lines[0], "qargi: suite queue: position 1, holder is app feature verify one (running 2m)")
        self.assertTrue(lines[1].startswith("qargi: suite queue: position 1, holder is app release verify two (running "), lines[1])
        self.assertGreaterEqual(len(calls), 10)

    def test_a_hand_over_is_not_a_line_but_a_holder_that_stays_unrecorded_is(self):
        """The slot passes from one holder to the next through moments with the lock held and no record: seen for less than GRACE they say nothing, seen for longer
        they are a line. A fake clock (the test's own sleep moves it) and a fake lock state; no real wait."""
        d = Q.prepare(self.state)
        away = os.open(os.path.join(d, "lock"), os.O_RDONLY)             # the descriptor of whoever holds the slot, on a description of its own
        fcntl.flock(away, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = {"away": True}
        self.addCleanup(lambda: state["away"] and os.close(away))
        record = os.path.join(d, Q.RECORD)
        other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        poll = 0.4
        self.assertLess(2 * poll, Q.GRACE, "the test needs two polls that are shorter than the grace")

        def put(pid, name):
            Q._write(record, dict(Q.info("app", "feature verify", name, "b" * 40), schema=1, pid=pid, start=Q.L.token(pid), started=int(time.time())))

        def run(script, bound=None):
            """script: {number of the sleep: what happens when it has passed}; returns (result, [(time, line)])."""
            now, calls, lines = [0.0], [], []

            class Err:
                def write(self, text):
                    lines.extend((now[0], l) for l in text.splitlines() if l)

                def flush(self):
                    pass

            def sleep(seconds):
                calls.append(seconds)
                now[0] = round(now[0] + seconds, 6)
                if len(calls) in script:
                    script[len(calls)]()
            fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)           # the waiter's own descriptor: it holds the slot once taken, so it is closed at the end
            try:
                with mock.patch.object(Q.time, "sleep", sleep), mock.patch.object(Q, "lock_held", lambda _d: state["away"]):
                    result = Q.acquire(d, fd, os.getpid(), Q.info("app", "release verify", "waits", ""), bound=bound, err=Err(), poll=poll, clock=lambda: now[0], parents=[])
            finally:
                os.close(fd)
            return result, lines

        def let_go():
            state["away"] = False
            os.close(away)
        put(os.getpid(), "one")                                         # A holds the slot ...
        gone = lambda: os.unlink(record)                                # ... lets go of its record (the lock is still held) ...
        # ... and B has the lock and writes its record two polls later; then B lets go and the waiter takes the slot
        (status, waited, holder), lines = run({2: gone, 4: lambda: put(other.pid, "two"), 6: let_go})
        self.assertEqual(status, "ok")
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("holder is app feature verify one (running ", lines[0][1])
        self.assertIn("holder is app feature verify two (running ", lines[1][1])
        self.assertFalse([t for t, l in lines if "not recorded" in l], "a hand-over was reported as a state")
        # the same hand-over, in which the record never comes back before the waiter takes the slot: still no line for it
        state["away"] = True
        away = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        fcntl.flock(away, fcntl.LOCK_EX | fcntl.LOCK_NB)
        put(os.getpid(), "three")
        (status, waited, holder), lines = run({2: gone, 4: let_go})
        self.assertEqual(status, "ok")
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("holder is app feature verify three", lines[0][1])
        # no record that lasts: the line comes once the same answer has been seen for the grace, and only once
        os.unlink(record)                                               # (the waiter that took the slot above left its own)
        state["away"] = True
        away = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        fcntl.flock(away, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (status, waited, holder), lines = run({8: let_go})
        self.assertEqual(status, "ok")
        self.assertEqual([l for t, l in lines], ["qargi: suite queue: position 1, holder is not recorded"])
        when = lines[0][0]
        self.assertGreaterEqual(when, Q.GRACE)
        self.assertLess(when, Q.GRACE + poll + 1e-6, "the line waited longer than the grace and one poll")
        # a holder that was killed (a record that names nobody alive, the lock still held) is a state that lasts: its line has no grace
        state["away"] = True
        away = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        fcntl.flock(away, fcntl.LOCK_EX | fcntl.LOCK_NB)
        dead = subprocess.Popen(["true"])
        dead.wait()
        Q._write(record, dict(Q.info("app", "feature verify", "killed", ""), schema=1, pid=dead.pid, start="1", started=int(time.time())))
        (status, waited, holder), lines = run({2: let_go})
        self.assertEqual(status, "ok")
        self.assertEqual([t for t, l in lines], [0.0])
        self.assertIn("whose verb is gone", lines[0][1])

    def test_a_poll_reads_the_record_of_the_holder_once(self):
        """The grace, the key and the line of a poll all go by one read of the record: a record written between what used to be separate reads neither skips the
        grace nor prints the new holder twice. read_holder is faked with a sequence of answers, one per call; a fake clock; no real wait."""
        d = Q.prepare(self.state)
        away = os.open(os.path.join(d, "lock"), os.O_RDONLY)             # whoever holds the slot, on a description of its own
        fcntl.flock(away, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = {"away": True}
        self.addCleanup(lambda: state["away"] and os.close(away))
        other = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)

        def rec(pid, name):
            return Q._clean(dict(Q.info("app", "feature verify", name, "b" * 40), schema=1, pid=pid, start=Q.L.token(pid), started=int(time.time())), {"started": int(time.time())})
        answers = [None, rec(other.pid, "two")]                          # the first look finds no record, every look after it finds the new holder's
        reads, now, lines = [], [0.0], []

        def read_holder(_d):
            reads.append(now[0])
            return answers[min(len(reads), len(answers)) - 1]

        class Err:
            def write(self, text):
                lines.extend(l for l in text.splitlines() if l)

            def flush(self):
                pass
        polls = []

        def sleep(seconds):
            polls.append(seconds)
            now[0] = round(now[0] + seconds, 6)
            if len(polls) == 3:
                state["away"] = False
                os.close(away)
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        try:
            with mock.patch.object(Q.time, "sleep", sleep), mock.patch.object(Q, "lock_held", lambda _d: state["away"]), mock.patch.object(Q, "read_holder", read_holder):
                status, waited, holder = Q.acquire(d, fd, os.getpid(), Q.info("app", "release verify", "waits", ""), err=Err(), poll=0.4, clock=lambda: now[0], parents=[])
        finally:
            os.close(fd)
        self.assertEqual(status, "ok")
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("holder is app feature verify two (running ", lines[0])
        self.assertNotIn("not recorded", lines[0])
        self.assertEqual(len(reads), len(polls), "the record was read more than once in a poll: %s" % reads)

    def test_a_wait_that_never_waited_prints_nothing_and_counts_zero(self):
        d = Q.prepare(self.state)
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        self.addCleanup(os.close, fd)
        err = io.StringIO()
        self.assertEqual(Q.acquire(d, fd, os.getpid(), Q.info("app", "feature verify", "n", ""), err=err), ("ok", 0, ""))
        self.assertEqual(err.getvalue(), "")

    def test_a_wait_counts_whole_seconds_rounded_up(self):
        d = self.hold()
        fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
        self.addCleanup(os.close, fd)
        now = [0.0]
        calls = []

        def sleep(seconds):
            calls.append(seconds)
            now[0] += 0.4
            if len(calls) == 3:                              # the holder lets go (its own description of the lock file) at the third poll
                fcntl.flock(self.holder_fd, fcntl.LOCK_UN)
        with mock.patch.object(Q.time, "sleep", sleep):
            result = Q.acquire(d, fd, os.getpid(), Q.info("app", "feature verify", "waits", ""), err=io.StringIO(), poll=0.4, clock=lambda: now[0])
        self.assertEqual(result, ("ok", 2, ""))              # 1.2 seconds waited: 2
        self.assertEqual(Q.live_holder(d)["name"], "waits")


class Status(Base):
    def test_status_of_a_queue_that_is_not_there_is_free(self):
        doc = self.status()
        self.assertEqual((doc["state"], doc["holder"], doc["waiting"]), ("free", None, []))
        self.assertFalse(os.path.exists(self.dir), "status made the directory")

    def snapshot(self):
        """The queue directory as a write would change it: the directory's own modification time (a name made, removed or renamed in it moves it, even when the
        name is gone again) and each name with its inode, modification time and size."""
        def look(path):
            st = os.lstat(path)
            return (st.st_ino, st.st_mtime_ns, st.st_size)
        return look(self.dir), {n: look(os.path.join(self.dir, n)) for n in sorted(os.listdir(self.dir))}

    def test_status_json_lists_the_holder_and_the_waiters(self):
        """Status writes and removes nothing. The waiter is settled before the first snapshot: its file is whole (waits) and it has printed the line of its
        wait, so it has polled once and writes nothing more while the holder holds. Before, the waiter file was looked for by a prefix that the temporary name of
        its first write also has, so the first listing could be taken before the rename. At the end the waiter is asserted to be alive and still waiting, so a
        waiter that left is told apart from a status that wrote."""
        a = self.helper("running")
        a.taken()
        b = self.helper("next", "auto")
        until(lambda: self.waits(b), "the waiter file")
        until(lambda: any("position 1, holder is app feature verify running" in l for l in b.err), "the line of the wait (have %r)" % b.err)
        before = self.snapshot()
        doc = self.status()
        self.assertEqual(doc["state"], "held")
        self.assertEqual({k: doc["holder"][k] for k in ("pid", "project", "verb", "name", "head")}, {"pid": a.p.pid, "project": "app", "verb": "feature verify", "name": "running", "head": "a" * 40})
        self.assertEqual([(w["position"], w["pid"], w["name"]) for w in doc["waiting"]], [(1, b.p.pid, "next")])
        text = self.run_cli("status", "--state", self.state).stdout
        self.assertIn("suite queue: held", text)
        self.assertRegex(text, r"holder\s+app\s+feature verify\s+running\s+a{8}\s+\d+s\s+%d" % a.p.pid)
        self.assertRegex(text, r"1\s+app\s+feature verify\s+next\s+a{8}\s+\d+s\s+%d" % b.p.pid)
        after = self.snapshot()
        self.assertIsNone(b.p.poll(), "the waiter ended during the test: out %r, err %r" % (b.out, b.err))
        self.assertEqual(b.out, [], "the waiter stopped waiting during the test (err %r)" % b.err)
        self.assertEqual(after, before, "status changed the directory")

    def test_a_document_that_breaks_its_registry_file_is_70_with_nothing_printed(self):
        with mock.patch.object(Q, "status_data", lambda state: {"schema": 1, "kind": "qargi-suite-queue", "state": "free", "holder": None, "waiting": [{"position": "one"}]}):
            err = io.StringIO()
            out = io.StringIO()
            with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
                rc = Q.main(["status", "--state", self.state, "--json"])
        self.assertEqual(rc, 70)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("defect", err.getvalue())

    def test_a_field_of_a_record_is_cut_to_plain_characters(self):
        d = Q.prepare(self.state)
        me = Q.who(os.getpid())
        Q._write(os.path.join(d, Q.RECORD), {"schema": 1, "pid": me["pid"], "start": me["start"], "project": "app", "verb": "feature\x1b[31m verify", "name": "a\nb`c`$(x)", "head": "zz", "started": 1})
        rec = Q.read_holder(d)
        self.assertEqual((rec["verb"], rec["name"], rec["head"]), ("feature31m verify", "abcx", ""))

    def test_the_kind_is_registered_and_its_writes_has_the_keys_of_its_verbs_and_one_target_of_the_setup(self):
        reg, problems = K.load_registry(K.registry_path("qargi-suite-queue"))
        self.assertEqual(problems, [])
        self.assertEqual(reg["verbs"], ["suite status --json"])
        self.assertEqual(set(reg["writes"]), set(reg["verbs"]))
        form = reg["writes"]["suite status --json"]
        self.assertEqual([w["target"] for w in form], ["qargi-setup"])
        self.assertTrue(form[0]["when"].strip())


NOW = 1796126400                                            # 2026-12-01T12:00:00Z, the clock of the tests of the expected times
CMD = "make test"


def row(pid, expected=None, approx=False, started=None):
    """A holder or a waiter as read_holder() and waiters() give it, with what forecast() reads."""
    return {"pid": pid, "start": "1", "expected": expected, "approx": approx, "started": started}


class Forecast(unittest.TestCase):
    """The sums, on rows written by hand: no process, no file."""

    def test_the_starts_add_up_what_comes_before(self):
        end, starts = Q.forecast(True, row(1, 600, started=NOW - 240), [row(2, 300), row(3, 60), row(4)], NOW)
        self.assertEqual(end, NOW + 360)
        self.assertEqual(starts, [(NOW + 360, False), (NOW + 660, False), (NOW + 720, False)])      # the last one's own length is not in its start

    def test_an_approximate_length_marks_all_that_builds_on_it_and_not_what_comes_before(self):
        self.assertEqual(Q.forecast(True, row(1, 600, started=NOW), [row(2, 300, True), row(3, 60), row(4, 60)], NOW)[1],
                         [(NOW + 600, False), (NOW + 900, True), (NOW + 960, True)])
        self.assertEqual(Q.forecast(True, row(1, 600, True, started=NOW), [row(2, 300), row(3, 60)], NOW)[1], [(NOW + 600, True), (NOW + 900, True)])

    def test_after_an_unknown_length_the_rest_is_unknown(self):
        self.assertEqual(Q.forecast(True, row(1, 600, started=NOW), [row(2, 300, True), row(3), row(4, 60), row(5, 60, True)], NOW)[1],
                         [(NOW + 600, False), (NOW + 900, True), (None, False), (None, False)])
        self.assertEqual(Q.forecast(True, row(1, started=NOW), [row(2, 300), row(3, 60)], NOW), (None, [(None, False), (None, False)]))
        self.assertEqual(Q.forecast(True, row(1, 600), [row(2, 300)], NOW), (None, [(None, False)]), "a holder that does not say when it started")

    def test_a_holder_past_its_end_keeps_it_and_the_starts_count_from_now(self):
        end, starts = Q.forecast(True, row(1, 600, started=NOW - 780), [row(2, 300), row(3, 60)], NOW)
        self.assertEqual((end, starts), (NOW - 180, [(NOW, True), (NOW + 300, True)]))

    def test_a_free_slot_is_taken_now_and_a_holder_that_is_not_known_ends_nowhere(self):
        self.assertEqual(Q.forecast(False, None, [row(2, 300), row(3, 60)], NOW), (None, [(NOW, False), (NOW + 300, False)]))
        for held in (True, None):
            self.assertEqual(Q.forecast(held, None, [row(2, 300), row(3, 60)], NOW), (None, [(None, False), (None, False)]))

    def test_a_run_that_has_just_taken_the_slot_is_counted_once(self):
        # its record is written and its waiter file is not removed yet
        self.assertEqual(Q.forecast(True, row(1, 600, started=NOW), [row(1, 600), row(2, 60)], NOW)[1][1], (NOW + 600, False))

    def test_a_time_that_cannot_be_written_is_unknown(self):
        self.assertEqual(Q.forecast(True, row(1, 600, started=2 ** 40), [row(2, 300)], NOW), (None, [(None, False)]))

    def test_the_words(self):
        self.assertEqual([Q.length_text(s, n) for s, n in ((None, False), (0, False), (60, False), (61, False), (720, True))], ["unknown", "1 min", "1 min", "2 min", "~12 min"])
        self.assertEqual([Q.clock_text(NOW + s, n, NOW) for s, n in ((0, False), (3600, True), (86399, False), (86400, True))],
                         ["12:00", "~13:00", "11:59", "~2026-12-02 12:00"])

    def test_the_time_of_day_is_local(self):
        self.addCleanup(time.tzset)
        with mock.patch.dict(os.environ, TZ="XXX-05:30"):
            time.tzset()
            self.assertEqual(Q.clock_text(NOW, False, NOW), "17:30")


class Expected(Base):
    """The expected lengths in the records, the status and the line of the wait. The holder and the waiters are processes that do nothing; their records are written
    here with the times of NOW, and the slot is held by a descriptor of the test."""

    def history(self, project, *runs, raw=b""):
        """Passes in file order: (seconds, command, environment id)."""
        d = os.path.join(self.state, "history")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, project + ".jsonl"), "wb") as f:
            for i, (seconds, command, env) in enumerate(runs):
                f.write(json.dumps({"kind": "qargi-history-entry", "entry_kind": "suite", "id": "%016x" % i, "result": "pass", "seconds": seconds, "command": command,
                                    "environment_id": env}).encode() + b"\n")
            f.write(raw)
        return f.name

    def process(self):
        p = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(600)"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return Q.who(p.pid)

    def hold(self, expect=(None, False), ago=0, **more):
        self.d = Q.prepare(self.state)
        fd = os.open(os.path.join(self.d, "lock"), os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.held = fd
        Q._write(os.path.join(self.d, Q.RECORD), dict(Q.info("app", "feature verify", "one", "b" * 40, expect), schema=1, started=NOW - ago, **dict(self.process(), **more)))

    def wait(self, name, expect=(None, False)):
        me = self.process()
        Q._write(Q.waiter_path(self.d, me), dict(Q.info("app", "feature verify", name, "", expect), schema=1, enqueued=(NOW - 60) * 10 ** 9 + len(os.listdir(self.d)), **me))

    def seen(self, now=NOW):
        """The document (checked against its registry file) and the last column of the text."""
        doc = Q.status_data(self.state, now)
        Q.document(doc)
        lines = Q.status_text(doc, now).splitlines()
        at = lines[1].index("EXPECTED")
        return doc, [line[at:] for line in lines[2:]]

    def test_the_length_comes_from_the_history_of_the_project_and_the_identity(self):
        self.history("app", (600, CMD, None), (900, CMD, None), (300, CMD, None), (50, CMD, "e1"), (40, "other", None))
        self.history("lib", (7, CMD, None))
        self.assertEqual(Q.expected_of(self.state, "app", CMD, ""), (600, False))
        self.assertEqual(Q.expected_of(self.state, "app", CMD, "e1"), (50, True))          # the last three of any identity: 300, 50, 40
        self.assertEqual(Q.expected_of(self.state, "lib", CMD, ""), (7, True))             # another project: its own passes only
        self.assertEqual(Q.expected_of(self.state, "none", CMD, ""), (None, False))
        self.assertEqual(Q.expected_of(self.state, "", CMD, ""), (None, False))

    def test_a_history_that_cannot_be_read_is_unknown_and_a_damaged_line_is_skipped(self):
        path = self.history("app", (600, CMD, None), (900, CMD, None), (300, CMD, None), raw=b'{"kind": "qargi-hist')
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            self.assertEqual(Q.expected_of(self.state, "app", CMD, ""), (600, False))
        self.assertEqual(err.getvalue(), "", "the warning of a skipped line is for qargi history")
        self.history("long", *[(10 ** 9, CMD, None)] * 3)
        self.assertEqual(Q.expected_of(self.state, "long", CMD, ""), (None, False), "no suite takes thirty years")
        os.rename(path, path + ".real")
        for make in (os.mkdir, os.mkfifo, lambda p: os.symlink(path + ".real", p)):
            make(path)
            self.assertEqual(Q.expected_of(self.state, "app", CMD, ""), (None, False))
            os.rmdir(path) if os.path.isdir(path) and not os.path.islink(path) else os.unlink(path)
        if os.getuid() != 0:
            os.rename(path + ".real", path)
            os.chmod(path, 0)
            self.assertEqual(Q.expected_of(self.state, "app", CMD, ""), (None, False))

    def test_a_run_takes_the_slot_with_its_length_in_its_record_whatever_the_history_is(self):
        d = Q.prepare(self.state)
        self.history("app", (600, CMD, None), (900, CMD, None), (300, CMD, None), (45, "other", None))
        os.mkfifo(os.path.join(self.state, "history", "bad.jsonl"))
        result = os.path.join(self.tmp, "result")
        for args, fields, words in ((["--project", "app", "--command", CMD, "--env-id", ""], (600, False), "10 min"),
                                    (["--project", "app", "--command", "new"], (300, True), "~5 min"),
                                    (["--project", "bad", "--command", CMD], (None, None), "unknown"),
                                    (["--project", "app", "--expect-minutes", "7"], (420, False), "7 min"),
                                    (["--project", "app"], (None, None), "unknown")):
            fd = os.open(os.path.join(d, "lock"), os.O_RDONLY)
            try:
                r = self.run_cli("acquire", "--state", self.state, "--fd", str(fd), "--owner", str(os.getpid()), "--verb", "feature verify", "--name", "x", "--result", result, *args,
                                 pass_fds=[fd], timeout=60)
            finally:
                os.close(fd)
            self.assertEqual((r.returncode, r.stderr), (0, ""), args)
            with open(os.path.join(d, Q.RECORD)) as f:
                rec = json.load(f)
            self.assertEqual((rec.get("expected_s"), rec.get("expected_approx")), fields, args)
            with open(result) as f:
                self.assertIn("expected=" + words, f.read().splitlines(), args)

    def test_status_shows_the_end_the_starts_the_marks_and_the_unknown(self):
        self.hold((1200, False), ago=240)
        for name, expect in (("a", (600, False)), ("b", (300, True)), ("c", (60, False)), ("d", (None, False)), ("e", (60, False))):
            self.wait(name, expect)
        doc, column = self.seen()
        self.assertEqual([w["name"] for w in doc["waiting"]], ["a", "b", "c", "d", "e"])
        # 12:00 is now; the holder began at 11:56 and takes 20 min; then 10, ~5, 1 and an unknown length
        self.assertEqual(column, ["ends about 12:16", "starts about 12:16", "starts about 12:26", "starts about ~12:31", "starts about ~12:32", "?"])
        self.assertEqual({k: doc["holder"][k] for k in ("expected_seconds", "expected_approximate", "ends_at", "overdue_seconds")},
                         {"expected_seconds": 1200, "expected_approximate": False, "ends_at": "2026-12-01T12:16:00Z", "overdue_seconds": 0})
        self.assertEqual([(w["expected_seconds"], w["expected_approximate"], w["starts_at"], w["starts_approximate"]) for w in doc["waiting"]],
                         [(600, False, "2026-12-01T12:16:00Z", False), (300, True, "2026-12-01T12:26:00Z", False), (60, False, "2026-12-01T12:31:00Z", True),
                          (None, False, "2026-12-01T12:32:00Z", True), (60, False, None, False)])
        head = Q.status_text(doc, NOW).splitlines()[1].split()
        self.assertEqual(head, ["POSITION", "PROJECT", "VERB", "NAME", "HEAD", "AGE", "PID", "EXPECTED"], "the columns there were stay as they were, in front")

    def test_a_holder_past_its_expected_end_says_by_how_many_minutes(self):
        self.hold((600, True), ago=600 + 150)
        self.wait("a", (60, False))
        self.wait("b")
        doc, column = self.seen()
        self.assertEqual(column, ["ends about ~11:57, 3 min past", "starts about ~12:00", "starts about ~12:01"])
        self.assertEqual((doc["holder"]["ends_at"], doc["holder"]["overdue_seconds"]), ("2026-12-01T11:57:30Z", 150))
        self.assertEqual(self.seen(NOW - 150)[1][0], "ends about ~11:57", "at its expected end it is not past it")

    def test_a_record_of_an_older_version_and_an_odd_length_are_unknown(self):
        for more in ({}, {"expected_s": "600"}, {"expected_s": -1}, {"expected_s": True}, {"expected_s": 10 ** 9}, {"expected_s": None, "expected_approx": True}):
            self.hold(**more)
            doc, column = self.seen()
            self.assertEqual(column, ["?"], more)
            self.assertEqual([doc["holder"][k] for k in ("expected_seconds", "expected_approximate", "ends_at", "overdue_seconds")], [None, False, None, None], more)
            self.assertEqual(doc["holder"]["name"], "one", "a record without the field is a record all the same")
            fcntl.flock(self.held, fcntl.LOCK_UN)
        self.hold(expected_s=600)
        self.assertEqual(self.seen()[1], ["ends about ~12:10"], "a length that does not say how it was found is a guess")

    def line(self, wall=NOW):
        """The lines a run that comes now prints, with a bound that is out at once: (status, lines)."""
        fd = os.open(os.path.join(self.d, "lock"), os.O_RDONLY)
        err = io.StringIO()
        try:
            status = Q.acquire(self.d, fd, os.getpid(), Q.info("app", "feature verify", "late", ""), bound=0, err=err, parents=[], wall=lambda: wall)[0]
        finally:
            os.close(fd)
        return status, err.getvalue().splitlines()

    def test_the_line_of_the_wait_names_the_expected_start(self):
        self.hold((1200, False), ago=240)
        self.assertEqual(self.line(), ("busy", ["qargi: suite queue: position 1, holder is app feature verify one (running 4m), starts about 12:16"]))
        self.wait("a", (300, True))
        self.assertEqual(self.line()[1], ["qargi: suite queue: position 2, holder is app feature verify one (running 4m), starts about ~12:21"])
        self.wait("b")
        self.assertEqual(self.line()[1], ["qargi: suite queue: position 3, holder is app feature verify one (running 4m)"], "an unknown start is not said")

    def test_a_holder_past_its_end_keeps_the_slot_and_the_waiters_their_places(self):
        self.hold((60, False), ago=86400)
        self.wait("a", (1, False))
        status, lines = self.line()
        self.assertEqual(status, "busy")
        self.assertIn("position 2, ", lines[0])
        doc, _ = self.seen()
        self.assertEqual((doc["state"], doc["holder"]["name"], [w["name"] for w in doc["waiting"]]), ("held", "one", ["a"]))

    def test_a_short_run_does_not_pass_a_long_one(self):
        self.hold((60, False))
        self.wait("long", (86400, False))
        self.wait("short", (1, False))
        self.assertEqual([w["name"] for w in self.seen()[0]["waiting"]], ["long", "short"])

    def test_the_note_of_a_member_run(self):
        self.assertEqual(Q.beside_note(self.state, NOW), "", "no queue")
        Q.prepare(self.state)
        self.assertEqual(Q.beside_note(self.state, NOW), "", "a free slot")
        self.hold((1200, True), ago=240)
        self.assertEqual(Q.beside_note(self.state, NOW), "a whole-suite run holds this host until about ~12:16: checks of this member run beside it")
        self.assertEqual(Q.beside_note(self.state, NOW + 1200), "a whole-suite run holds this host, 4 min past its expected end (about ~12:16): checks of this member run beside it")
        os.unlink(os.path.join(self.d, Q.RECORD))
        self.assertEqual(Q.beside_note(self.state, NOW), "a whole-suite run holds this host: checks of this member run beside it")
        with mock.patch.object(Q, "status_data", side_effect=OSError("no")):
            self.assertEqual(Q.beside_note(self.state, NOW), "", "it never stops a run")

    def test_the_shell_side_passes_the_command_on_and_says_the_length(self):
        """squeue_acquire and squeue_expect_line as feature verify and release verify call them (tests/test_fverify.sh has the verbs)."""
        self.history("app", (600, CMD, None), (900, CMD, None), (300, CMD, None), (45, "other", "e1"))
        script = ('set -u; fail() { echo "FAIL $*"; exit 1; }; . "$1/suite_queue.sh"; DA_STATE=$2 PROJ=$3; squeue_acquire "feature verify" x "" "" --command="$4" --env-id="$5"; '
                  'squeue_expect_line; squeue_release')
        for project, command, env, words in (("app", CMD, "", "10 min (the median"), ("app", CMD, "e1", "~5 min (approximate"), ("lib", CMD, "", "unknown (no pass of lib")):
            r = subprocess.run(["bash", "-c", script, "bash", LIB, self.state, project, command, env], capture_output=True, text=True, timeout=60)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertTrue(r.stdout.startswith("expected length: " + words), r.stdout)
            self.assertEqual(len(r.stdout.splitlines()), 1, r.stdout)


class Probe(Base):
    """What held() makes of the kernel's lock table, synthetic here, and of a probe where the table cannot decide."""

    HOLD = ("import fcntl, os, sys\nfd = os.open(sys.argv[1], os.O_RDONLY)\nfcntl.flock(fd, fcntl.LOCK_EX)\nprint('locked', flush=True)\nsys.stdin.readline()\n")

    def setUp(self):
        super().setUp()
        self.d = Q.prepare(self.state)
        self.lock = os.path.join(self.d, "lock")
        st = os.stat(self.lock)
        # a /proc/locks that has the inode of the lock file under a device that is not stat's and has no major number: the entry cannot be compared
        self.proc = os.path.join(self.tmp, "locks")
        with open(self.proc, "w") as f:
            f.write("1: FLOCK  ADVISORY  WRITE 4242 00:2c:%d 0 EOF\n" % st.st_ino)
        patch = mock.patch.object(Q.L, "PROC_LOCKS", self.proc)
        patch.start()
        self.addCleanup(patch.stop)
        with open(self.proc) as f:
            self.assertEqual(Q.L.match_flock(f.read(), st.st_dev, st.st_ino), Q.L.UNKNOWN, "the synthetic text must be one that cannot be compared")

    def child(self):
        p = subprocess.Popen([sys.executable, "-I", "-c", self.HOLD, self.lock], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdin.close(), p.stdout.close()))
        self.assertEqual(p.stdout.readline().strip(), "locked")
        return p

    def unlocked(self):
        fd = os.open(self.lock, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False
        finally:
            os.close(fd)

    def test_a_lock_that_cannot_be_compared_is_held_when_a_process_holds_it(self):
        self.child()
        self.assertIs(Q.L.held(self.lock), True)
        self.assertIs(Q.lock_held(self.d), True)
        self.assertEqual(self.status()["state"], "held")

    def test_a_lock_that_cannot_be_compared_is_free_when_nobody_holds_it_and_the_probe_leaves_it_unlocked(self):
        self.assertIs(Q.L.held(self.lock), False)
        self.assertIs(Q.lock_held(self.d), False)
        self.assertTrue(self.unlocked(), "the probe left the lock held")
        self.assertEqual(self.status()["state"], "free")
        self.assertTrue(self.unlocked())

    def test_a_probe_of_a_lock_that_was_held_is_no_lock_once_the_holder_has_ended(self):
        c = self.child()
        self.assertIs(Q.L.held(self.lock), True)
        c.kill()
        c.wait()
        self.assertIs(Q.L.held(self.lock), False)
        self.assertTrue(self.unlocked())

    def table(self, *inodes):
        dev = os.stat(self.lock).st_dev
        with open(self.proc, "w") as f:
            f.writelines("1: FLOCK  ADVISORY  WRITE 4242 %02x:%02x:%d 0 EOF\n" % (os.major(dev), os.minor(dev), n) for n in inodes)

    def test_no_entry_in_the_locks_of_the_initial_pid_namespace_is_free_and_takes_no_lock(self):
        ino = os.stat(self.lock).st_ino
        with mock.patch.object(Q.L, "probe", side_effect=AssertionError("a lock was taken where /proc/locks decided")), \
                mock.patch.object(Q.L, "lists_every_lock", return_value=True):
            self.table(ino + 1)
            self.assertIs(Q.L.held(self.lock), False)
            self.table()
            self.assertIs(Q.L.held(self.lock), False)
            self.table(ino)
            if os.major(os.stat(self.lock).st_dev):
                self.assertIs(Q.L.held(self.lock), True)

    def test_no_entry_in_the_locks_of_another_pid_namespace_is_probed(self):
        self.table()
        with mock.patch.object(Q.L, "lists_every_lock", return_value=False):
            self.assertIs(Q.L.held(self.lock), False)
            self.child()
            self.assertIs(Q.L.held(self.lock), True)
            with mock.patch.object(Q.L, "probe", return_value=None):
                self.assertIsNone(Q.L.held(self.lock), "neither the table nor the probe can say")
            if os.major(os.stat(self.lock).st_dev):
                self.table(os.stat(self.lock).st_ino)
                with mock.patch.object(Q.L, "probe", side_effect=AssertionError("an entry is held, whatever the namespace")):
                    self.assertIs(Q.L.held(self.lock), True)

    def test_the_initial_pid_namespace_is_known_by_its_fixed_inode_number(self):
        with open("/usr/include/linux/nsfs.h") if os.path.exists("/usr/include/linux/nsfs.h") else io.StringIO() as f:
            m = re.search(r"PID_NS_INIT_INO\s*=\s*(0x[0-9A-Fa-f]+)", f.read())
        if m:
            self.assertEqual(int(m[1], 16), Q.L.PID_NS_INIT)
        with mock.patch.object(Q.L, "PID_NS", os.path.join(self.tmp, "none")):
            self.assertIs(Q.L.lists_every_lock(), False, "no /proc")
        with mock.patch.object(Q.L, "PID_NS", self.lock):
            self.assertIs(Q.L.lists_every_lock(), False, "another number")

    def test_a_lock_whose_taking_process_has_ended_is_held_in_a_pid_namespace_of_its_own(self):
        """The real table: `flock FD` takes the lock and ends, the shell keeps the descriptor. Outside a namespace of its own the entry stays, inside it is gone."""
        code = ("import sys; sys.path.insert(0, %r); import lane; from unittest import mock\n"
                "p = sys.argv[1]; now = lane.held(p)\nwith mock.patch.object(lane, 'lists_every_lock', return_value=True):\n    print(now, lane.held(p))\n") % LIB
        script = 'exec 8<"$1"; flock 8; exec "$2" -I -c "$3" "$1" 8<&8'
        cmd = ["bash", "-c", script, "bash", self.lock, sys.executable, code]
        box = ["bwrap", "--unshare-user", "--unshare-pid", "--dev-bind", "/", "/", "--proc", "/proc", "--"]
        if subprocess.run(box + ["true"], capture_output=True).returncode != 0:
            self.skipTest("this host cannot make a pid namespace with bwrap")
        r = subprocess.run(box + cmd, capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, "True False\n"), r.stderr)

    def test_two_probes_at_once_do_not_take_each_other_for_a_holder(self):
        fd = os.open(self.lock, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_SH)                      # as another probe holds it
        self.assertIs(Q.L.probe(self.lock), False)

    def test_the_probe_does_not_open_a_fifo_or_a_link(self):
        """The directory of a lock file can be written by other processes of the user: a FIFO in its place must not hang a listing, a link is not followed."""
        fifo, link = os.path.join(self.tmp, "fifo"), os.path.join(self.tmp, "link")
        os.mkfifo(fifo)
        os.symlink(self.lock, link)
        code = "import sys; sys.path.insert(0, %r); import lane; print(lane.probe(%r), lane.probe(%r))" % (LIB, fifo, link)
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=30)        # a probe that blocks ends here, not the run
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "None None"), r.stderr)

    def test_a_locks_file_that_cannot_be_read_is_probed_and_a_lock_file_that_cannot_be_opened_stays_unknown(self):
        os.unlink(self.proc)
        self.assertIs(Q.L.held(self.lock), False)
        self.child()
        self.assertIs(Q.L.held(self.lock), True)
        if os.getuid() != 0:
            os.chmod(self.lock, 0)
            try:
                self.assertIsNone(Q.L.held(self.lock), "a file that cannot be opened cannot be probed")
            finally:
                os.chmod(self.lock, 0o600)

    def test_the_probe_of_a_missing_file_is_free_and_makes_nothing(self):
        gone = os.path.join(self.d, "nothing")
        self.assertIs(Q.L.held(gone), False)
        self.assertFalse(os.path.exists(gone))

    def test_an_orphaned_suite_is_a_held_slot_with_no_holder_and_the_waiter_says_whose_verb_is_gone(self):
        self.child()                                        # the descriptor of a suite whose verb was killed
        dead = subprocess.Popen(["true"])
        dead.wait()
        Q._write(os.path.join(self.d, Q.RECORD), dict(Q.info("app", "feature verify", "gone", ""), schema=1, pid=dead.pid, start="1", started=int(time.time())))
        doc = self.status()
        self.assertEqual((doc["state"], doc["holder"]), ("held", None))
        self.assertIn("holder is app feature verify gone, whose verb is gone", Q.describe(self.d, 0))


class Verbs(Base):
    """qargi suite run and qargi suite status, started as a user starts them (bin/qargi, the state of the test)."""

    def env(self):
        return dict(os.environ, QARGI_STATE=self.state)

    def qargi(self, *args, stdin=None):
        return subprocess.run([BIN] + list(args), capture_output=True, text=True, env=self.env(), input=stdin, timeout=60)

    def run_verb(self, *args):
        h = Helper.__new__(Helper)
        h.start([BIN] + list(args), "suite run", env=self.env())
        self.helpers.append(h)
        return h

    def command(self, name):
        """A bash command that says it runs (a line in NAME.started) and waits, bounded, for the file NAME.go: ($0 is the path without the suffix)."""
        base = os.path.join(self.tmp, name)
        return base, ["bash", "-c", 'echo $$ >> "$0.started"; for _ in $(seq 1500); do [ -e "$0.go" ] && break; sleep 0.02; done', base]

    def test_run_gives_the_command_its_streams_and_returns_its_status(self):
        r = self.qargi("suite", "run", "--", "sh", "-c", "echo out; echo err >&2; exit 7")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (7, "out\n", "err\n"))
        r = self.qargi("suite", "run", "--", "cat", stdin="hello\n")
        self.assertEqual((r.returncode, r.stdout), (0, "hello\n"))
        r = self.qargi("suite", "run", "--", "echo", "--json", "--help", "-h")        # what follows -- is the command's own
        self.assertEqual((r.returncode, r.stdout), (0, "--json --help -h\n"))
        self.assertEqual(self.qargi("suite", "run", "--", "no-such-command-of-qargi").returncode, 127)
        self.assertFalse(os.path.exists(os.path.join(self.state, "history")), "suite run wrote a history")
        self.assertEqual(os.listdir(self.dir), ["lock"], "a run left a file in the queue")

    def test_the_command_has_no_descriptor_of_the_slot(self):
        r = self.qargi("suite", "run", "--", "sh", "-c", "ls -l /proc/$$/fd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("suite-queue", r.stdout)

    def test_usage_errors_are_exit_2(self):
        for args in (("suite",), ("suite", "nope"), ("suite", "run"), ("suite", "run", "--"), ("suite", "run", "true"), ("suite", "run", "--json", "--", "true"),
                     ("suite", "status", "extra"), ("suite", "status", "--json", "x")):
            r = self.qargi(*args)
            self.assertEqual(r.returncode, 2, (args, r.stderr))
            self.assertIn("usage: qargi suite", r.stderr, args)
        for args in (("suite", "--help"), ("suite", "run", "--help"), ("suite", "status", "-h"), ("help", "suite")):
            r = self.qargi(*args)
            self.assertEqual(r.returncode, 0, (args, r.stderr))
            self.assertIn("qargi suite", r.stdout, args)

    def test_expect_is_a_whole_number_of_minutes_from_1_to_1440(self):
        for bad in ("0", "1441", "99999", "-1", "+5", "1.5", "5m", "", " 5", "05", "0x10"):
            r = self.qargi("suite", "run", "--expect", bad, "--", "echo", "ran")
            self.assertEqual((r.returncode, r.stdout), (2, ""), (bad, r.stderr))
            self.assertIn("--expect takes a whole number from 1 to 1440", r.stderr, bad)
        for args in (("--expect",), ("--expect", "--", "true"), ("--expect", "5"), ("--expect", "5", "true"), ("--expect", "5", "--"), ("--expect", "5", "--expect", "6", "--", "true")):
            self.assertEqual(self.qargi("suite", "run", *args).returncode, 2, args)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "holder.json")))
        for good in ("1", "1440"):
            r = self.qargi("suite", "run", "--expect", good, "--", "cat", os.path.join(self.dir, "holder.json"))
            self.assertEqual((r.returncode, r.stderr), (0, ""), good)
            rec = json.loads(r.stdout)
            self.assertEqual((rec["expected_s"], rec["expected_approx"]), (int(good) * 60, False))
        r = self.qargi("suite", "run", "--", "cat", os.path.join(self.dir, "holder.json"))
        self.assertNotIn("expected", r.stdout, "a job run by hand without --expect is unknown")
        r = self.qargi("suite", "run", "--", "echo", "--expect", "5")
        self.assertEqual((r.returncode, r.stdout), (0, "--expect 5\n"), "what follows -- is the command's own")

    def test_status_names_a_command_that_runs_and_the_one_that_waits(self):
        base, cmd = self.command("one")
        a = self.run_verb("suite", "run", "--", *cmd)
        until(lambda: os.path.exists(base + ".started"), "the command to start")
        doc = self.status()
        self.assertEqual((doc["state"], doc["holder"]["verb"], doc["holder"]["name"], doc["holder"]["pid"], doc["holder"]["project"], doc["holder"]["head"]),
                         ("held", "suite run", "bash", a.p.pid, None, None))
        base2, cmd2 = self.command("two")
        b = self.run_verb("suite", "run", "--", *cmd2)
        until(lambda: any("position 1, holder is suite run bash (running " in l for l in b.err), "the wait line: %r" % b.err)
        until(lambda: self.status()["waiting"], "the waiter")
        doc = self.status()
        self.assertEqual([(w["position"], w["verb"], w["name"], w["pid"]) for w in doc["waiting"]], [(1, "suite run", "bash", b.p.pid)])
        self.assertFalse(os.path.exists(base2 + ".started"), "the second command started while the first held the slot")
        text = self.qargi("suite", "status").stdout
        self.assertRegex(text, r"holder\s+-\s+suite run\s+bash\s+-\s+\d+s\s+%d" % a.p.pid)
        open(base + ".go", "w").close()
        until(lambda: os.path.exists(base2 + ".started"), "the second command to start once the first has ended")
        open(base2 + ".go", "w").close()
        for h in (a, b):
            self.assertEqual(h.p.wait(timeout=30), 0)
        self.assertEqual(self.status()["state"], "free")
        self.assertFalse(os.path.exists(os.path.join(self.state, "history")))

    def test_a_killed_run_leaves_the_slot_to_its_command_until_it_ends(self):
        base, cmd = self.command("orphan")
        a = self.run_verb("suite", "run", "--", *cmd)
        until(lambda: os.path.exists(base + ".started"), "the command to start")
        a.kill()
        a.p.wait()
        doc = self.status()
        self.assertEqual((doc["state"], doc["holder"]), ("held", None), "the command is still running, so the slot stays taken")
        open(base + ".go", "w").close()
        until(lambda: self.status()["state"] == "free", "the slot to be free once the command ended")

    def test_a_suite_run_started_from_inside_a_suite_run_is_refused_not_waited_for(self):
        r = subprocess.run([BIN, "suite", "run", "--", "sh", "-c", '"$0" suite run -- echo inner; echo "inner status $?"', BIN], capture_output=True, text=True, env=self.env(),
                           stdin=subprocess.DEVNULL, timeout=60)        # the bound of a hang is the test's own timeout
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("inner status 1", r.stdout)
        self.assertNotIn("inner\n", r.stdout.replace("inner status", ""), "the inner command ran")
        self.assertIn("would wait for itself for ever", r.stderr)
        self.assertIn("suite run sh", r.stderr, "the message names the holder")
        self.assertEqual(os.listdir(self.dir), ["lock"], "a run left a file in the queue")


def words(command):
    """The words of a command line as the shell reads it back (the command of a history line has each word quoted that way)."""
    return subprocess.run(["bash", "-c", 'eval "set -- $1"; printf "%s\\0" "$@"', "-", command], capture_output=True, text=True, check=True).stdout.split("\0")[:-1]


class HandLines(Base):
    """A plain qargi suite run in a stored project leaves one line of kind hand in its history: evidence of the run, never a verdict."""
    qargi, run_verb, command = Verbs.qargi, Verbs.run_verb, Verbs.command

    def setUp(self):
        super().setUp()
        self.conf = os.path.join(self.tmp, "conf")
        os.makedirs(os.path.join(self.conf, "projects"))
        with open(os.path.join(self.conf, "projects", "app.json"), "w") as f:
            f.write("{}\n")

    def env(self, project="app"):
        return dict(os.environ, QARGI_STATE=self.state, QARGI_CONF=self.conf, QARGI_PROJECT=project)

    def lines(self):
        path = os.path.join(self.state, "history", "app.jsonl")
        with open(path) as f:
            return [json.loads(l) for l in f]

    def test_each_run_leaves_a_hand_line_with_its_result_and_exit_status(self):
        r = self.qargi("suite", "run", "--", "sh", "-c", "echo out; exit 7")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (7, "out\n", ""), "the run is the command's, a word added to none of its streams")
        r = self.qargi("suite", "run", "--expect", "3", "--", "echo", "a b", "--json")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "a b --json\n", ""))
        es = self.lines()
        reg = K.registry_path("qargi-history-entry")
        for e in es:
            self.assertEqual(K.validate(reg, json.dumps(e)), [], e)
        self.assertEqual([(e["entry_kind"], e["name"], words(e["command"]), e["result"], e["status"]) for e in es],
                         [("hand", "sh", ["sh", "-c", "echo out; exit 7"], "fail", 7), ("hand", "echo a b", ["echo", "a b", "--json"], "pass", 0)])
        for e in es:
            for k in ("head", "tree", "log", "verb", "branch", "attempt"):
                self.assertNotIn(k, e, "a hand run is no run of a verify")
        self.assertFalse(os.path.exists(os.path.join(self.state, "releases")), "a hand run wrote a record of a branch")
        self.assertFalse(os.path.exists(os.path.join(self.state, "suite-logs")), "a hand run keeps no log")

    def test_a_run_stopped_while_its_command_runs_is_interrupted(self):
        base, cmd = self.command("stopped")
        a = self.run_verb("suite", "run", "--", *cmd)
        until(lambda: os.path.exists(base + ".started"), "the command to start")
        a.p.send_signal(signal.SIGTERM)
        open(base + ".go", "w").close()
        self.assertEqual(a.p.wait(timeout=30), 143)
        self.assertEqual([(e["result"], e["status"]) for e in self.lines()], [("interrupted", None)])

    def test_no_line_outside_a_stored_project_and_none_for_a_run_that_never_started(self):
        for project in ("", "other"):
            r = subprocess.run([BIN, "suite", "run", "--", "true"], capture_output=True, text=True, env=self.env(project), timeout=60)
            self.assertEqual((r.returncode, r.stderr), (0, ""), project)
        self.assertFalse(os.path.exists(os.path.join(self.state, "history")))
        r = self.qargi("suite", "run", "--", "sh", "-c", '"$0" suite run -- true', BIN)     # the inner run is refused before its command starts
        self.assertIn("would wait for itself for ever", r.stderr)
        self.assertEqual([words(e["command"]) for e in self.lines()], [["sh", "-c", '"$0" suite run -- true', BIN]], "the outer run only")


class VerifyVerbs(Base):
    """feature verify and release verify in a scratch project: the expected length each prints when it has the slot, from the history its own runs write."""

    def setUp(self):
        super().setUp()
        self.repo, conf = os.path.join(self.tmp, "app"), os.path.join(self.tmp, "conf")
        self.answers = os.path.join(conf, "projects", "app.json")
        os.makedirs(os.path.dirname(self.answers))
        who = {"GIT_%s_%s" % (a, b): v for a in ("AUTHOR", "COMMITTER") for b, v in (("NAME", "t"), ("EMAIL", "t@example.net"))}
        self.environ = dict(os.environ, QARGI_STATE=self.state, QARGI_CONF=conf, QARGI_PROJECT="app", QARGI_LEAD="lead-one", **who)
        os.makedirs(self.repo)
        for name, body in (("VERSION", "0.1.0\n"), ("CHANGELOG.md", "# Changelog\n\n## [Unreleased]\n")):
            with open(os.path.join(self.repo, name), "w") as f:
                f.write(body)
        for args in (("init", "-q", "-b", "master"), ("add", "-A"), ("commit", "-q", "-m", "one"), ("branch", "develop"), ("checkout", "-q", "-b", "parked")):
            subprocess.run(["git"] + list(args), cwd=self.repo, env=self.environ, check=True, capture_output=True)
        doc = json.loads(self.verb("project", "template", "app"))
        doc["repo"].update(url="https://github.com/acme/app", path=self.repo)
        doc["test_command"] = "true"
        with open(self.answers, "w") as f:
            json.dump(doc, f)
        self.verb("feature", "start", "f")

    def verb(self, *args):
        r = subprocess.run([BIN] + list(args), cwd=self.tmp, env=self.environ, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, (args, r.stdout, r.stderr))
        return r.stdout

    def length(self, *args):
        """The line after `running the whole suite on ...`."""
        lines = self.verb(*args).splitlines()
        i = next(i for i, l in enumerate(lines) if l.startswith("running the whole suite on "))
        self.assertEqual(sum(l.startswith("expected length: ") for l in lines), 1, lines)
        return lines[i + 1]

    def test_the_two_verbs_say_the_expected_length(self):
        self.assertEqual(self.length("feature", "verify", "f"), "expected length: unknown (no pass of app in the history that can be read)")
        self.assertEqual(self.length("release", "verify", "0.2.0"), "expected length: ~1 min (approximate: the last passes of app under any command)")
        path = os.path.join(self.state, "history", "app.jsonl")          # the entries the two runs wrote have the identity the next run looks for: with other seconds, and one more
        with open(path) as f:
            entries = [json.loads(line) for line in f]
        self.assertEqual(len(entries), 2)
        with open(path, "w") as f:
            for i, (entry, seconds) in enumerate(((entries[0], 600), (entries[1], 900), (entries[1], 300))):
                f.write(json.dumps(dict(entry, id="%016x" % i, seconds=seconds)) + "\n")
        self.assertEqual(self.length("feature", "verify", "f"), "expected length: 10 min (the median of the last three passes of this command)")


class LaneLabel(unittest.TestCase):
    """The label of the lead in a lane record: the coordinator label, else the lead identity, else `anonymous`. It names no OS user and no host and reads no instance file."""
    def test_a_lane_recorded_with_neither_label_set_has_the_lead_anonymous(self):
        import lane
        with mock.patch.dict(os.environ):
            os.environ.pop("QARGI_ACTOR", None)
            os.environ.pop("QARGI_LEAD", None)
            self.assertEqual(lane.lead_identity(), "anonymous")
            d = tempfile.mkdtemp(prefix="lane.")
            self.addCleanup(lambda: [os.unlink(os.path.join(d, n)) for n in os.listdir(d)] and None or os.rmdir(d))
            rec = lane.write_record(d, "claude-code", "verify", "run1")
            self.assertEqual(rec["lead"], "anonymous")
            self.assertEqual(lane.read_record(d)["lead"], "anonymous")

    def test_a_coordinator_label_wins_and_then_the_lead_identity(self):
        import lane
        with mock.patch.dict(os.environ, {"QARGI_ACTOR": "lead-a:coord:f1:1", "QARGI_LEAD": "lead-a"}):
            self.assertEqual(lane.lead_identity(), "lead-a:coord:f1:1")
            del os.environ["QARGI_ACTOR"]
            self.assertEqual(lane.lead_identity(), "lead-a")

    def test_the_lane_looks_up_no_user_and_no_host(self):
        with open(os.path.join(LIB, "lane.py"), encoding="utf-8") as f:
            src = f.read()
        for word in ("getuser", "gethostname", "getpwuid", "pw_name"):
            self.assertNotIn(word, src)



class QuietLines(Base):
    """The lines of the quiet start while it waits (suite_queue.py quiet_check): the end of the wait with its date on another day, and the advice line on what loads
    the host: the runs this user's qargi knows to be running, else the commands that use the most CPU, else none. The load is the stand-in QARGI_TEST_LOAD."""

    def check(self, wall, env=None, top=None):
        Q.quiet_set(self.state, "0.5", "60", None)
        load = os.path.join(self.tmp, "load")
        with open(load, "w") as f:
            f.write("0.90\n")

        def sleep(_):
            with open(load, "w") as f:
                f.write("0.10\n")
        err = io.StringIO()
        with mock.patch.dict(os.environ, dict({"QARGI_TEST_LOAD": load}, **(env or {}))):
            if not (env or {}).get("QARGI_TEST_TOP"):
                os.environ.pop("QARGI_TEST_TOP", None)
            kw = {} if top is None else {"top": top}
            got = Q.quiet_check(self.state, os.getpid(), poll=0.01, err=err, clock=lambda: 0.0, wall=lambda: wall, sleep=sleep, **kw)
        self.assertEqual(got[0], "ok")
        return err.getvalue().splitlines()

    def at(self, *hms):
        t = list(time.localtime())
        t[3:6] = hms
        return time.mktime(time.struct_time(t[:8] + [-1]))

    def test_the_end_of_the_wait_has_its_date_only_on_another_day(self):
        lines = self.check(self.at(12, 0, 0))
        self.assertRegex(lines[0], r"until 12:01:00 at the latest$")
        late = self.at(23, 59, 30)
        lines = self.check(late)
        self.assertIn("until %s at the latest" % time.strftime("%Y-%m-%d 00:00:30", time.localtime(late + 60)), lines[0])
        self.assertEqual(Q.wait_end_text(late + 10, late), time.strftime("%H:%M:%S", time.localtime(late + 10)))

    def test_the_advice_names_the_runs_this_users_qargi_knows(self):
        busy = os.path.join(self.state, "busy")
        os.makedirs(busy)
        for name, pid in (("app.verify.login", os.getppid()), ("app.release-verify.0.2.0", os.getppid()), ("app.verify-on.far", os.getppid()),
                          ("app.verify.self", os.getpid()), ("app.verify.dead", 2 ** 22 + 7)):
            with open(os.path.join(busy, name + ".pid"), "w") as f:
                f.write("%d\n" % pid)
        lines = self.check(self.at(12, 0, 0), top=lambda: self.fail("the commands are not read when a run is known"))
        self.assertEqual(lines[1], "  loading this host (advice): release verify 0.2.0 of app (pid %d), feature verify login of app (pid %d)" % (os.getppid(), os.getppid()))
        self.assertEqual(len(lines), 2)

    def test_without_a_run_it_names_the_commands_of_the_stand_in_or_none(self):
        top = os.path.join(self.tmp, "top")
        with open(top, "w") as f:
            f.write("cc1 ld make python3\n")
        lines = self.check(self.at(12, 0, 0), env={"QARGI_TEST_TOP": top})
        self.assertEqual(lines[1], "  loading this host (advice): no other whole-suite or member run of qargi; the commands that use the most CPU now: cc1, ld, make")
        self.assertEqual(len(self.check(self.at(12, 0, 0))), 1)        # the stand-in of the load and no stand-in of the commands: no line

    def test_the_commands_are_names_from_proc_never_arguments(self):
        if not os.path.isdir("/proc/self"):
            self.skipTest("no /proc")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("QARGI_TEST_LOAD", None)
            spin = subprocess.Popen([sys.executable, "-c", "import time\nend = time.time() + 5\nwhile time.time() < end: pass", "an-argument-that-is-never-shown"])
            try:
                names = Q.top_commands(sample=0.3)
            finally:
                spin.kill()
                spin.wait()
        self.assertLessEqual(len(names), 3)
        self.assertFalse([n for n in names if "an-argument" in n or len(os.fsencode(n)) > 15], names)          # comm holds 15 bytes, and a name can hold a space


if __name__ == "__main__":
    unittest.main()

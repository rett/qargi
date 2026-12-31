"""Authority fixture for injected runner failures (not a production launch path).

These unit cases assume unchanged refs; public Git comparison is exercised by
test_attempt_integration. They still take the real lock and bind pending plans
to the owning process, rather than bypassing lifecycle checks for tests.

The outcome receipt fixtures below describe a run with every recorded fact,
and plant the material a receipt must never copy: a token-like environment
variable, a credential path, task text, report text and the names of the
people a registry row may hold (PERSON).
"""
import contextlib
import ctypes
import fcntl
import hashlib
import json
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

RECEIPT_KEYS = frozenset("version run slug role class project profile runtime mode asked_model asked_effort prepared repo_profile medium base final_commit "
                         "requested observed attempts attempt_count verification apply done skips deviations disposition".split())
RECEIPT_ATTEMPT_KEYS = frozenset("n outcome started ended seconds launched usage".split())
PERSON = {"lead": "lead-person@example.invalid", "actor": "actor-person", "feature": "person-feature"}
SECRET_ENV = {"EXAMPLE_SERVICE_" + "TOKEN": "tok-fixture-" + "9f3c1d7a5b2e4680"}
SECRET_NAME = re.compile(r"token|secret|passw|cred|key|auth|cookie|env", re.I)
TASK_TEXT = "TASK TEXT: rotate the example deployment"
REPORT_TEXT = "REPORT TEXT: what the member found"


def dispatch(outcome, started, ended):
    """An ended dispatch with fixed process identities; nothing probes them once it has ended."""
    return dict(started=started, runner=dict(pid=1, token="1"), member=dict(pid=2, token="2"),
                ended=ended, outcome=outcome)


def request(bindings):
    """A prepared command request whose model alias differs from its model id."""
    return dict(schema=1, project="demo", runtime="fake", mode="command", role="build", **{"class": "write"},
                selector=None, profile="build", base="worker", model="fake-alias", model_id="fake-model-1",
                effort="high", binding={key: "a" * 64 for key in bindings})


def manifest(secret=""):
    """A member's manifest: DONE with exit status 0, one gate not run, two deviations, and text around them."""
    return dict(status="DONE", blocked_reason="", task=TASK_TEXT + " " + secret,
                done=dict(command="check --token " + secret, exit_code=0, output_tail=REPORT_TEXT + " " + secret),
                gates=[dict(name="lint", command="lint", result="pass", exit_code=0, verdict_line="0 problems " + secret),
                       dict(name="scan", command="none", result="not run", exit_code=None, verdict_line="not run")],
                commits=[], deviations=["first " + secret, "second"], noticed_not_acted_on=[REPORT_TEXT])


def applied(run, secret=""):
    """The lead's private record of a finished apply."""
    return dict(schema=1, run=run, src=run, branch="agent/example-change", base="a" * 40, status="done", steps=[],
                tip="b" * 40, auth_line="applied by " + secret, npatch=1)


def strings(value):
    """("key"|"value", text) for every key and every string value of a decoded document."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield "key", key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, str):
        yield "value", value


def looks_secret(text, planted=()):
    """A value that names a secret, is a path or an address, or holds planted material."""
    return bool(SECRET_NAME.search(text) or text.startswith("/") or "://" in text
                or any(item in text for item in planted))


class ForkAfterEnumeration:
    """Fork only after the caller captures /proc, then reap the listed leader.

    All handshakes and child waits are bounded. The fixture temporarily becomes
    a subreaper so cleanup does not depend on the host's orphan reaper.
    """
    CODE = """import os, select, sys
print('ready', flush=True)
if not select.select([0], [], [], 10)[0] or not os.read(0, 1):
    sys.exit(1)
child = os.fork()
if child == 0:
    select.select([int(sys.argv[1])], [], [], 30)
    os._exit(0)
print(child, flush=True)
os._exit(0)
"""

    def __enter__(self):
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.previous = ctypes.c_int()
        if self.libc.prctl(37, ctypes.byref(self.previous), 0, 0, 0) or self.libc.prctl(36, 1, 0, 0, 0):
            raise OSError(ctypes.get_errno(), "subreaper unavailable")
        self.child = None
        low_gate, low_release = os.pipe()
        gate = fcntl.fcntl(low_gate, fcntl.F_DUPFD_CLOEXEC, 20)
        self.release = fcntl.fcntl(low_release, fcntl.F_DUPFD_CLOEXEC, 20)
        os.close(low_gate)
        os.close(low_release)
        try:
            self.leader = subprocess.Popen([sys.executable, '-c', self.CODE, str(gate)],
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           bufsize=0, start_new_session=True, pass_fds=(gate,))
            self.pgid = self.leader.pid
            # Lifecycle fixtures reserve descriptors 7 and 8; keep handshakes
            # above them even while the caller acquires or releases its lock.
            for name, mode in (('stdin', 'wb'), ('stdout', 'rb')):
                stream = getattr(self.leader, name)
                fd = fcntl.fcntl(stream.fileno(), fcntl.F_DUPFD_CLOEXEC, 20)
                stream.close()
                setattr(self.leader, name, os.fdopen(fd, mode, buffering=0))
            if self.line() != b'ready\n':
                raise AssertionError('leader did not become ready')
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise
        finally:
            os.close(gate)

    def line(self):
        data = b''
        deadline = time.monotonic() + 10
        while not data.endswith(b'\n'):
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.leader.stdout], [], [], remaining)[0]:
                raise AssertionError('fork handshake timed out')
            part = os.read(self.leader.stdout.fileno(), 1)
            if not part:
                raise AssertionError('fork handshake closed')
            data += part
        return data

    def fork_and_exit(self):
        if self.child is None:
            self.leader.stdin.write(b'x')
            self.child = int(self.line())
            self.leader.wait(timeout=10)

    def __exit__(self, *exc):
        try:
            if hasattr(self, 'leader'):
                try:
                    os.killpg(self.pgid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.leader.wait(timeout=10)
                deadline = time.monotonic() + 10
                while True:
                    try:
                        pid, _ = os.waitpid(-self.pgid, os.WNOHANG)
                    except ChildProcessError:
                        break
                    if pid == 0:
                        if time.monotonic() >= deadline:
                            raise AssertionError('child reaping timed out')
                        time.sleep(.01)
                self.leader.stdin.close()
                self.leader.stdout.close()
        finally:
            os.close(self.release)
            self.libc.prctl(36, self.previous.value, 0, 0, 0)


@contextlib.contextmanager
def attempt(run):
    import attempts as A
    store = A.Store(run)
    fd = store.open_lock()
    if fd != 7:
        os.dup2(fd, 7)
        os.close(fd)
    fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        store.reconcile()
        gate = store.gate()
        with open(store.path + "/" + gate["baseline"], "rb") as stream:
            refs = stream.read()
        pending = {"pending": store.gate_pending(refs, epoch=int(time.time())), "refs": refs.decode()}
        with tempfile.TemporaryFile() as stream:
            stream.write(json.dumps(pending).encode())
            stream.seek(0)
            os.dup2(stream.fileno(), 8)
            try:
                yield pending
            finally:
                try:
                    os.close(8)
                except OSError:
                    pass  # main consumed the plan descriptor
    finally:
        os.close(7)


def wire(runtime):
    main, run_it = runtime.main, runtime.run_it

    def owned_main(argv):
        with attempt(argv[0]):
            return main(argv)

    def owned_run(plan, run, pending=None):
        if pending is not None:
            return run_it(plan, run, pending)
        with attempt(run) as pending:
            return run_it(plan, run, pending)

    runtime.main, runtime.run_it = owned_main, owned_run


class _LookupAsRun:
    """subprocess for lib/prepared_request.py, whose agent for lookups answer as they do in a run (as_run)."""

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def run(self, args, *a, **k):
        r = subprocess.run(args, *a, **k)
        if r.returncode == 0 and isinstance(args, list) and any(str(w).endswith("/agent.sh") for w in args) and "--json" in args:
            answer = json.loads(r.stdout)
            answer.pop("sandbox", None)
            r.stdout = json.dumps(answer)
        return r


def as_run(prepared_request):
    """In a run, lib/prepared_request.py asks agent for from lib/local_run.py or lib/prepared_request.py, and agent for leaves the member box to
    the verb that asks (request_lookup of lib/agent.sh): its answer has no `sandbox` key. A test that calls the module in its own process (python3
    -I -c, a test file) is not one of those programs, so agent for probes the box and answers with the key, and the selection digest of the
    request it makes or checks is not the one a run makes or checks. as_run(module) makes the module's lookups answer as they do in a run: the
    box is still probed (a box that cannot hold the member still refuses), and the key is dropped from the answer."""
    prepared_request.subprocess = _LookupAsRun()


class Setups:
    """The directories of a test, and the setup steps that are made once for one input.

    directories() gives every test of the process fresh empty directories under the same names. step(name, env, make) runs make() and keeps what it
    changed below them and what it returned. When a later test asks for a step of the same name with the same environment and the same files below its
    directories (type, mode, link and content of every one; anything else is another input), the change is written again instead of made again: new
    files with the kept content, mode and modification time. The record that names directories by device, inode and creation time (work.json of a run) is
    given the numbers of the new ones. A name that a process of a former test still uses is not given to another test."""

    INODES = re.compile(rb"\[(\d+),(\d+)\]")
    PATHS = re.compile(rb'"path":"([^"]+)"')
    BIRTH = re.compile(rb"(?<=,)\d+(?=\])")

    def __init__(self, parent):
        self.parent, self.kept, self.names = parent, {}, {}

    def directories(self, *prefixes):
        self.dirs = []
        for prefix in prefixes:
            if prefix in self.names:
                os.mkdir(self.names[prefix], 0o700)
            else:
                self.names[prefix] = tempfile.mkdtemp(dir=self.parent, prefix=prefix or None)
            self.dirs.append(self.names[prefix])
        return self.dirs

    def remove(self):
        used = [d.encode() for d in self.dirs]
        for d in self.dirs:
            shutil.rmtree(d, ignore_errors=True)
        if any(map(os.path.lexists, self.dirs)):
            self.names = {}
        for pid in filter(str.isdigit, os.listdir("/proc")):
            if int(pid) == os.getpid():
                continue
            with contextlib.suppress(OSError):
                said = os.fsencode(os.readlink("/proc/%s/cwd" % pid))
                for part in ("cmdline", "environ"):
                    with open("/proc/%s/%s" % (pid, part), "rb") as f:
                        said += b"\0" + f.read()
                if any(d in said for d in used):
                    self.names = {}
                    return

    def tree(self):
        """{path: (type and mode, content or link target)} below the directories, with a path in place of each inode number and creation time in a work.json."""
        found, inodes, works = {}, {}, []
        todo = list(self.dirs)
        for path in todo:
            st = os.lstat(path)
            inodes[st.st_dev, st.st_ino] = os.fsencode(path)
            data = None
            if stat.S_ISDIR(st.st_mode):
                todo.extend(sorted(e.path for e in os.scandir(path)))
            elif stat.S_ISLNK(st.st_mode):
                data = os.readlink(path)
            elif stat.S_ISREG(st.st_mode):
                with open(path, "rb") as f:
                    data = f.read()
                if path.endswith("/work.json"):
                    works.append(path)
            else:
                data = (st.st_ino, st.st_ctime_ns)       # a FIFO or a socket: never the same input
            found[path] = (st.st_mode, data)
        for path in works:
            mode, data = found[path]
            data = self.INODES.sub(lambda m: b"<%s>" % inodes[int(m[1]), int(m[2])] if (int(m[1]), int(m[2])) in inodes else m[0], data)
            born = {b"%d" % self.born(p): p for p in self.PATHS.findall(data) if os.path.isdir(p)}
            found[path] = (mode, self.BIRTH.sub(lambda m: b"<born:%s>" % born[m[0]] if m[0] in born else m[0], data))
        return found

    @staticmethod
    def born(path):
        import attempts as A
        return A.Store._dir_fs(os.fsdecode(path))[2] or 0

    def renumber(self, m):
        if m[1]:
            return b"%d" % self.born(m[2])
        st = os.lstat(m[2])
        return b"[%d,%d]" % (st.st_dev, st.st_ino)

    def step(self, name, env, make):
        before = self.tree()
        key = hashlib.sha256(repr((name, sorted(env.items()), sorted(before.items()))).encode()).digest()
        if key not in self.kept:
            result = make()
            after = self.tree()
            new = [(p, *after[p]) for p in after if after[p] != before.get(p)]     # a directory before what it holds
            gone = [p for p in before if p not in after]
            if all(stat.S_IFMT(mode) in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK) for _, mode, _ in new):
                times = {p: os.lstat(p).st_mtime_ns for p in after if not stat.S_ISLNK(after[p][0])}
                self.kept[key] = result, new, gone, times
            return result
        result, new, gone, times = self.kept[key]
        for path in reversed(gone):
            (os.rmdir if stat.S_ISDIR(before[path][0]) else os.unlink)(path)
        for path, mode, data in new:
            if path in before and (not stat.S_ISDIR(mode) or not stat.S_ISDIR(before[path][0])):
                os.unlink(path)
            if stat.S_ISLNK(mode):
                os.symlink(data, path)
                continue
            if stat.S_ISREG(mode):
                if path.endswith("/work.json"):
                    data = re.sub(rb"<(born:)?([^<>]+)>", self.renumber, data)
                with open(path, "xb") as f:
                    f.write(data)
            elif path not in before:
                os.mkdir(path)
            os.chmod(path, stat.S_IMODE(mode))
        for path in reversed(times):
            os.utime(path, ns=(times[path], times[path]))
        return result

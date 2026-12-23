#!/usr/bin/env python3
"""Public lifecycle wiring, offline fake runtime and disposable Git repositories.

The fake codex is a script, which a run passes over on PATH (lib/runtime_exec.py starts a native program): the project pins the runtime
(models.runtime_exec.local.codex, Integration.pin_fake) to a native copy of python3 with the fake as its script, and pins it again after a
test rewrites the fake. The pinned files lie outside the run's temporary parent, which a member box never binds: the fake is in a directory
of its own (self.pins), not on PATH. A member runs in the member box, which shows it the run directory read-only: the fake writes what it
tells the test into its TMPDIR, the run's temporary directory. A test of what the runner does with the process it starts itself (its start
failing, a signal to it) has no box: no_box() takes the box away, and the owner accepts a write member without one. lib/prepared_request.py
answers here as it does in a run (as_run of tests/attempt_fixture.py)."""
import hermetic  # noqa: F401
from concurrent.futures import ThreadPoolExecutor
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import attempts as A
import local_run as R
import lead_usage
from attempt_fixture import as_run, wire, ForkAfterEnumeration
from dummy_signin import signin

as_run(R.PR)   # the tests call the runner in their own process, which is not the program a run checks its request from


# The project of these tests runs members on the shipped codex definition, which says that its sandbox hides some places from a
# member (dispatch.hidden_paths: /dev, so /dev/shm too), and prepare refuses a run whose scratch or TMP lies there. The caller's
# temporary directory may be such a place (a TMPDIR under /dev/shm), and every test then failed in prepare.
HIDDEN = tuple(json.loads((ROOT / "lib/providers/codex.json").read_text())["dispatch"]["hidden_paths"]["prefixes"])
# hermetic: allow tmp (the disk directories a run moves to when the caller's TMPDIR is a place codex hides; the test makes its own directory there and removes it)
FALLBACK = ("/tmp", "/var/tmp")


def hidden(path):
    """The prefix of HIDDEN that path is or lies under (as given or with every link resolved), else None."""
    forms = (os.path.abspath(path), os.path.realpath(path))
    return next((p for f in forms for p in HIDDEN if f == p or f.startswith(p + "/")), None)


def scratch_parent():
    """(directory, note): where the tests make their repositories, state and runs.

    The temporary directory of the test when it is safe for allocation and the runtime would show it. Otherwise the first of FALLBACK that is a
    writable directory outside HIDDEN, with a note that says so (setUpModule prints it): the test leaves the temporary root
    its caller gave it only then, only for these directories, and removes them itself. (None, reason) when there is none.
    """
    own = tempfile.gettempdir()
    prefix = hidden(own)
    if prefix is None and any(R.sandbox.paths_doc.below(os.path.realpath(own), p) for p in R.sandbox.allocation_roots()):
        return own, ""
    why = ("the temporary directory %s lies under %s, which the sandbox of the codex runtime hides from a member" % (own, prefix)
           if prefix else "the temporary directory %s is outside the permanent member masks" % own)
    for candidate in FALLBACK:
        if os.path.isdir(candidate) and os.access(candidate, os.W_OK | os.X_OK) and hidden(candidate) is None:
            return candidate, "%s; the tests make their runs under %s instead" % (why, candidate)
    if prefix is None:
        raise RuntimeError(why + ", and no safe fixture directory is writable")
    return None, "%s, and none of %s is a writable directory outside it: set TMPDIR to a directory outside %s" % (
        why, ", ".join(FALLBACK), prefix)


SCRATCH, SCRATCH_NOTE = scratch_parent()


def setUpModule():
    if SCRATCH is not None and SCRATCH_NOTE:
        print("test_attempt_integration: note: " + SCRATCH_NOTE, file=sys.stderr)


class Integration(unittest.TestCase):
    """The fixture of the tests below, with no test of its own: tests/suite.txt runs each class that extends it as a step."""

    def setUp(self):
        if SCRATCH is None:
            self.skipTest(SCRATCH_NOTE)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        pins = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="pin.")   # the pinned files lie outside the run's temporary parent
        self.addCleanup(pins.cleanup)
        self.pins = Path(os.path.realpath(pins.name))
        self.python = self.pins / "python3"
        shutil.copyfile(os.path.realpath(sys.executable), self.python)
        self.python.chmod(0o755)
        self.repo = self.root / "repo"
        self.state = self.root / "state"
        self.conf = self.root / "conf"
        self.bin = self.root / "bin"
        for p in (self.repo, self.conf / "projects", self.bin):
            p.mkdir(parents=True)
        self.env = dict(os.environ, QARGI_CONF=str(self.conf), QARGI_STATE=str(self.state),
                        QARGI_RUN_TMP=str(self.root), PATH=str(self.bin) + os.pathsep + os.environ["PATH"])
        self.env.pop("CODEX_HOME", None)
        # A member run of the shipped codex definition links the members' sign-in (~/.codex-members/auth.json) and refuses a run without it:
        # the tests' home is their own, with a sign-in of nothing in it.
        self.home = self.root / "home"
        (self.home / ".codex-members").mkdir(parents=True)
        (self.home / ".codex-members/auth.json").write_text(signin())   # dummy tokens: a private copy of it is made for each run
        self.env["HOME"] = str(self.home)
        # Attribution assertions must use the fixture's configured identity.
        for key in list(self.env):
            if key.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_")):
                del self.env[key]
        self.patch = mock.patch.dict(os.environ, self.env, clear=True)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.git("init", "-q", "-b", "develop")
        self.git("config", "user.name", "Fixture Lead")
        self.git("config", "user.email", "lead@example.invalid")
        self.git("commit", "-q", "--allow-empty", "-m", "initial")
        self.sha = self.git("rev-parse", "HEAD")
        self.answers = {"schema": 1, "project": "demo", "repo": {"path": str(self.repo), "long_lived": ["develop"]},
                        "models": {"provider": {"local": "codex"}}, "roles": {"build": {"base": "develop", "push": {"mode": "none"}}},
                        "memory": {}, "review": {"scrub": "test ! -e /proc/self/fd/7"}}
        (self.conf / "projects/demo.json").write_text(json.dumps(self.answers))
        self.fake = self.pins / "codex"
        self.fake.write_text('''#!/usr/bin/env python3
import os, subprocess, sys, time
from pathlib import Path
run = Path.cwd().parent
assert not Path('/proc/self/fd/7').exists(), 'member inherited lifecycle lock'
assert not Path('/proc/self/fd/8').exists(), 'member inherited pending plan'
# The pre-launch --version probe runs in the same clone. Only exec is the member.
if sys.argv[1:2] == ['exec'] and (run / 'wait-member').exists():
    if (run / 'spawn-child').exists():
        subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    (Path(os.environ['TMPDIR']) / 'member-ready').write_text(str(os.getpid()))   # the run directory is read-only in the member box
    while not (run / 'release-member').exists():
        time.sleep(.02)
if '-o' in sys.argv:
    Path(sys.argv[sys.argv.index('-o') + 1]).write_text('fixture report\\n')
print('fixture transcript')
''')
        self.fake.chmod(0o755)
        self.pin_fake()

    def pin(self, program, script=None):
        """The owner's pin of the codex runtime (models.runtime_exec.local.codex) to the native program and the script, written with the answers."""
        digest = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
        record = {"program": str(program), "sha256": digest(program), "by": "fixture", "at": "2026-12-15T00:00:00Z"}
        if script is not None:
            record["script"] = {"path": str(script), "sha256": digest(script)}
        self.answers["models"]["runtime_exec"] = {"local": {"codex": record}}
        (self.conf / "projects/demo.json").write_text(json.dumps(self.answers))

    def pin_fake(self):
        """Pin the codex runtime to the native python3 copy with the fake as it is now as the script (a run refuses a fake changed after)."""
        self.pin(self.python, os.path.realpath(self.fake))

    def no_box(self):
        """No member box for the runs of the test (QARGI_BWRAP names nothing), and the owner's acceptance of a write member of codex without
        one (models.accept_no_sandbox.local.codex): the runner starts the member itself."""
        self.answers["models"]["accept_no_sandbox"] = {"local": {"codex": {"by": "fixture", "at": "2026-12-15T00:00:00Z", "reason": "offline test"}}}
        (self.conf / "projects/demo.json").write_text(json.dumps(self.answers))
        self.env["QARGI_BWRAP"] = os.environ["QARGI_BWRAP"] = str(self.root / "no-box")   # os.environ is the test's patch of it

    def pin_unrunnable(self):
        """Pin the codex runtime to a program the ladder takes (it starts with the native magic) and the kernel cannot execute."""
        bad = self.pins / "unrunnable"
        bad.write_bytes(b"\x7fELF not an executable format\n")
        bad.chmod(0o755)
        self.pin(bad)

    def cmd(self, *args, ok=True, input=None):
        p = subprocess.run([str(ROOT / "bin/qargi"), *map(str, args)], cwd=self.repo,
                           env=self.env, text=True, input=input, capture_output=True, timeout=30)
        if ok:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        else:
            self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def git(self, *args, repo=None):
        p = subprocess.run(["git", "-C", str(repo or self.repo), *args], env=self.env,
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def prepare(self, role="build"):
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "develop", "--slug", "example",
                       "--scratch", self.root, "--role", role)
        self.run = Path(next(l[4:] for l in out.splitlines() if l.startswith("RUN=")))
        (self.run / "task.md").write_text("TASK: offline fixture\nDONE: true\n")
        self.store = A.Store(self.run)
        self.saved = self.state / "runs" / self.run.name
        self.record = Path(self.store.path) / "state.json"
        return self.run

    def state_json(self):
        return json.loads(self.record.read_text())

    def unmark(self, **changes):
        """Reconstruct a released run, without inventing private authority."""
        shutil.rmtree(self.store.path)
        registry = self.state / 'local-runs.jsonl'
        rows = [json.loads(line) for line in registry.read_text().splitlines()]
        row = next(r for r in rows if r['run'] == str(self.run))
        del row['lifecycle']
        row.update(changes)
        registry.write_text(''.join(json.dumps(r) + '\n' for r in rows))

    def registry_row(self):
        rows = [json.loads(line) for line in (self.state / 'local-runs.jsonl').read_text().splitlines()]
        return next(r for r in rows if r['run'] == str(self.run))

    def run_prelaunch(self, pending, refs):
        """Build under the lifecycle lock so run_it checks the prepared sandbox before the injected failure."""
        row = self.store.authority(active=True)
        plan = R.build(str(self.run), row["project"], "codex", row["class"],
                       task_file=None, model=None, effort=None, timeout=None, keep=[])
        return R.run_it(plan, str(self.run), {"pending": pending, "refs": refs.decode()})

    @contextlib.contextmanager
    def locked(self):
        fd = self.store.open_lock()
        if fd != 7:
            os.dup2(fd, 7)
            os.close(fd)
        fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            os.close(7)

    def verify(self):
        return self.cmd("local", "verify", self.run)

    def dispatch(self, **kw):
        return self.cmd("local", "run", self.run, "--again", **kw)

    def commit(self):
        self.git("commit", "-q", "--allow-empty", "-m", "lead move")
        return self.git("rev-parse", "HEAD")

    def bytes_tree(self, path):
        return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file() and not p.is_symlink()}


class PrepareAndVerify(Integration):
    """Prepare, the temporary directory of a run, retry and verification, and the runs of an earlier layout."""

    def test_prepare_refuses_nested_allocations_before_creating_a_run(self):
        self.prepare()
        tmp = Path(self.registry_row()["tmpdir"])
        alias = self.root / "alias"
        alias.symlink_to(self.run / "clone")
        registry = self.state / "local-runs.jsonl"
        before = registry.read_bytes()
        for unsafe in (alias, self.run, self.run / "out", tmp):
            for fallback in (False, True):
                with self.subTest(path=unsafe, fallback=fallback):
                    scratch = unsafe if fallback else self.root
                    parent = self.root / "missing" if fallback else unsafe
                    self.env["QARGI_RUN_TMP"] = str(parent)
                    entries = set(scratch.iterdir()), set(unsafe.iterdir())
                    out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "develop",
                                   "--slug", "nested", "--scratch", scratch, ok=False)
                    self.assertIn("unsafe --scratch" if fallback else "unsafe QARGI_RUN_TMP", out)
                    self.assertEqual(registry.read_bytes(), before)
                    self.assertEqual((set(scratch.iterdir()), set(unsafe.iterdir())), entries)

    def test_launch_during_clone_cannot_restore_pending_tmp(self):
        first, later, external = (self.root / name for name in ("first", "later", "external"))
        for path in (first, later, external):
            path.mkdir()
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "develop",
                       "--slug", "first", "--scratch", first)
        self.run = Path(next(l[4:] for l in out.splitlines() if l.startswith("RUN=")))
        row = self.registry_row()
        ready, release = self.root / "ready", self.root / "release"
        self.env.update(REAL_GIT=shutil.which("git"), QARGI_RUN_TMP=str(external),
                        READY=str(ready), RELEASE=str(release))
        wrapper = self.bin / "git"
        wrapper.write_text("""#!/usr/bin/env bash
if [[ $1 == clone && $3 == --bare ]]; then
    for fd in /proc/self/fd/*; do
        if [[ $fd -ef $QARGI_STATE ]]; then exit 87; fi
    done
    touch "$READY"
    while [[ ! -f $RELEASE ]]; do
        (( SECONDS < 20 )) || exit 88
        sleep .02
    done
    if [[ -s $RELEASE ]]; then exit 89; fi
fi
exec "$REAL_GIT" "$@"
""")
        wrapper.chmod(0o700)
        project = self.conf / "projects/demo.json"
        for rollback in (True, False):
            project.write_text(json.dumps(self.answers))
            ready.unlink(missing_ok=True)
            release.unlink(missing_ok=True)
            with self.subTest(rollback=rollback), ThreadPoolExecutor(1) as pool:
                prepare = pool.submit(self.cmd, "local", "prepare", "--repo", self.repo, "--base", "develop",
                                      "--slug", "later", "--scratch", later, ok=not rollback)
                try:
                    deadline = time.monotonic() + 20
                    while not ready.exists() and not prepare.done() and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue(ready.exists(), "bare clone never reached the pause")
                    self.assertEqual(len(list(external.glob("qargi-run.*"))), 1)
                    project.write_text(json.dumps(self.answers | {"sandbox": {"member": {"binds": [str(external)]}}}))
                    box = R.sandbox.view(row, "per_call")
                    # Other prepares can share the lock. A launch has a bounded wait.
                    state = os.open(self.state, os.O_DIRECTORY)
                    try:
                        fcntl.flock(state, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    finally:
                        os.close(state)
                    with mock.patch.object(R.sandbox, "ALLOCATION_WAIT", 0), contextlib.ExitStack() as locks:
                        with self.assertRaisesRegex(R.sandbox.Refused, "allocation busy"):
                            box.hold_directories(locks)
                finally:
                    marker = release.with_suffix(".new")
                    marker.write_text("fail" if rollback else "")
                    marker.rename(release)
                output = prepare.result(timeout=20)
                with contextlib.ExitStack() as locks:
                    if rollback:
                        self.assertIn("bare copy failed", output)
                        self.assertFalse(list(later.iterdir()) or list(external.iterdir()))
                        box.hold_directories(locks)
                    else:
                        with self.assertRaisesRegex(R.sandbox.Refused, "protected path"):
                            box.hold_directories(locks)

    def test_running_member_cannot_see_later_allocations(self):
        # Distinct scratch parents. Neither B's scratch nor its TMP is in the
        # registry when A starts. The adjacent tool bind is a positive control.
        first, public = self.root / "first", self.root / "public"
        for path in (first, public):
            path.mkdir()
        self.answers["sandbox"] = {"member": {"binds": [str(public)]}}
        (self.conf / "projects/demo.json").write_text(json.dumps(self.answers))
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "develop",
                       "--slug", "first", "--scratch", first)
        self.run = Path(next(l[4:] for l in out.splitlines() if l.startswith("RUN=")))
        row = self.registry_row()
        script = """
import json, sys, time
from pathlib import Path
ready, release = map(Path, sys.argv[1:])
ready.touch()
deadline = time.monotonic() + 90
while not release.exists():
    if time.monotonic() >= deadline:
        sys.exit("no marker paths")
    time.sleep(.02)
control, *hidden = map(Path, json.loads(release.read_text()))
assert control.read_text() == "visible"
for path in hidden:
    try:
        path.read_bytes()
    except FileNotFoundError:
        continue
    sys.exit("foreign marker visible")
"""
        for shape, modes in (("per_call", None), ("process", dict(net="host", dev="full", userns="nested"))):
            with self.subTest(shape=shape), ThreadPoolExecutor(max_workers=1) as pool:
                later, external = self.root / ("later-" + shape), self.root / ("temporary-" + shape)
                later.mkdir()
                external.mkdir()
                ready = self.run / "out" / (shape + ".ready")
                release = self.run / "out" / (shape + ".paths")
                command = ["/usr/bin/python3", "-I", "-c", script, str(ready), str(release)]
                result = pool.submit(R.sandbox.run, row, command if modes else shlex.join(command),
                                     shape, modes, timeout=110)
                try:
                    deadline = time.monotonic() + 20
                    while not ready.exists() and not result.done() and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue(ready.exists(), "member never reported ready")
                    markers = []
                    for name, parent in (("external", external), ("internal", self.root / "unavailable")):
                        self.env["QARGI_RUN_TMP"] = str(parent)
                        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "develop",
                                       "--slug", name, "--scratch", later)
                        run = Path(next(l[4:] for l in out.splitlines() if l.startswith("RUN=")))
                        tmp = Path(next(l[4:] for l in out.splitlines() if l.startswith("TMP=")))
                        if name == "internal":
                            self.assertEqual(tmp, run / "tmp")
                        else:
                            self.assertEqual(tmp.parent, external)
                        for directory in (run / "clone", run / "home", tmp):
                            markers.append(directory / "marker")
                            markers[-1].write_text("private")
                    control = public / shape
                    control.write_text("visible")
                    staged = release.with_suffix(".new")
                    staged.write_text(json.dumps([str(control), *map(str, markers)]))
                    staged.rename(release)
                    self.assertEqual(result.result(timeout=20), 0)
                    for marker in markers:
                        self.assertEqual(marker.read_text(), "private")
                finally:
                    release.touch()

    def test_default_temporary_parent_hidden_by_codex(self):
        self.env.pop("QARGI_RUN_TMP")
        self.prepare()
        self.assertEqual(self.registry_row()["tmpdir"], str(self.run / "tmp"))

    def test_default_prepare_with_cleaned_pre_lifecycle_snapshot(self):
        # Use the CLI's normal config, state and temporary parent selection.
        for key in ("QARGI_HOME", "QARGI_CONF", "QARGI_STATE", "QARGI_RUN_TMP"):
            self.env.pop(key, None)
        root = self.home / ".qargi"
        state = root / "state"
        state.mkdir(parents=True)
        self.conf.rename(root / "config")
        scratch = self.home / ".cache/qargi-runs"
        scratch.mkdir(parents=True)
        old = {"run": str(scratch / "qargi.Old123"), "slug": "old", "ability": "build", "profile": "",
               "base": "develop", "started": "2025-01-01T00:00:00Z", "lead": None,
               "tmpdir": f"{self.root}/./qargi-run.Old456", "repo": str(self.repo),
               "class": "write", "project": "demo", "answers": {"repo": {"long_lived": ["develop"]}},
               "cleaned": "2025-01-02T00:00:00Z"}
        registry = state / "local-runs.jsonl"
        original = json.dumps(old) + "\n"
        registry.write_text(original)
        registry.chmod(0o600)  # prepare and the cleanup rewrite keep the registry private
        output = self.cmd("local", "prepare", "--repo", self.repo, "--base", "develop",
                          "--slug", "new", "--scratch", scratch)
        run = Path(next(line[4:] for line in output.splitlines() if line.startswith("RUN=")))
        self.assertTrue(registry.read_text().startswith(original))
        self.assertEqual(run.parent, scratch)
        self.assertTrue((run / "tmp").is_dir())
        self.assertFalse((state / "attempts/qargi.Old123").exists())

    def test_runs_are_made_where_a_member_of_the_runtime_sees_them(self):
        self.prepare()
        for path in (self.root, self.run, Path((self.run / "tmpdir").read_text().strip())):
            self.assertIsNone(hidden(str(path)), path)
        # A temporary directory the runtime shows is used as it is.
        with mock.patch.object(tempfile, "gettempdir", return_value=str(self.root)):
            self.assertEqual(scratch_parent(), (str(self.root), ""))
        # One it hides is left for the first usable directory outside, and the note says so.
        there = HIDDEN[0] + "/example-tmp"
        with mock.patch.object(tempfile, "gettempdir", return_value=there):
            with mock.patch(__name__ + ".FALLBACK", (HIDDEN[0], str(self.root / "missing"), str(self.root))):
                parent, note = scratch_parent()
            self.assertEqual(parent, str(self.root))
            self.assertIn("%s lies under %s" % (there, HIDDEN[0]), note)
            self.assertIn("make their runs under %s instead" % self.root, note)
            # With no such directory there is a reason to skip with, never a run that prepare refuses.
            with mock.patch(__name__ + ".FALLBACK", (HIDDEN[0], str(self.root / "missing"))):
                parent, note = scratch_parent()
            self.assertIsNone(parent)
            self.assertIn("set TMPDIR to a directory outside " + HIDDEN[0], note)

    def test_legacy_discard_recovers_without_adoption_and_ignores_member_tmp(self):
        self.prepare()
        tmp = Path((self.run / 'tmpdir').read_text().strip())
        decoy = self.root / 'qargi-run.Decoy1'
        decoy.mkdir()
        (decoy / 'keep').write_text('not registered')
        (self.run / 'tmpdir').write_text(str(decoy))
        self.unmark()
        registry = self.state / 'local-runs.jsonl'
        row = self.registry_row()
        del row['class']  # classless discard remains the explicit recovery route
        registry.write_text(json.dumps(row) + '\n')
        out = self.cmd('local', 'clean', self.run, '--discard')
        self.assertIn('unmarked legacy run', out)
        self.assertIn('no proof of process quiescence', out)
        self.assertFalse(self.run.exists() or tmp.exists())
        self.assertEqual((decoy / 'keep').read_text(), 'not registered')
        self.assertNotIn('lifecycle', self.registry_row())
        self.assertTrue(self.registry_row().get('cleaned'))
        self.assertFalse(Path(self.store.path).exists())

    def test_legacy_discard_preserves_unconfined_or_linked_tmp(self):
        for form in ('outside-parent', 'link'):
            with self.subTest(form=form):
                self.prepare()
                elsewhere = self.root / ('elsewhere-' + form)
                elsewhere.mkdir()
                decoy = elsewhere / 'qargi-run.Decoy2'
                decoy.mkdir()
                (decoy / 'keep').write_text('another run')
                named = decoy
                if form == 'link':
                    named = self.root / 'qargi-run.Link01'
                    named.symlink_to(decoy)
                self.unmark(tmpdir=str(named))
                out = self.cmd('local', 'clean', self.run, '--discard')
                self.assertIn('left %s alone' % named, out)
                self.assertFalse(self.run.exists())
                self.assertEqual((decoy / 'keep').read_text(), 'another run')
                self.assertTrue(named.is_symlink() if form == 'link' else named.is_dir())

    def test_legacy_stale_and_applied_batches_and_retained_evidence(self):
        for route in ('stale', 'applied', 'gone-kept', 'gone-empty'):
            with self.subTest(route=route):
                self.prepare('build' if route == 'applied' else 'review')
                tmp = Path((self.run / 'tmpdir').read_text().strip())
                (self.run / 'out/report.md').write_text('# Findings\nNo findings.\nverdict: accept\n')
                if route == 'applied':
                    (self.run / 'out/manifest.json').write_text(json.dumps({'status': 'DONE', 'commits': []}))
                self.unmark(started='2020-01-01T00:00:00Z')
                self.verify()  # exercise the actual legacy save helper
                self.assertFalse((self.saved / 'attempt').exists())
                self.assertFalse(Path(self.store.path).exists())
                if route == 'applied':
                    self.cmd('local', 'close', self.run, '--applied-by-am')
                    out = self.cmd('local', 'clean', '--applied', '--scratch', self.root)
                else:
                    if route.startswith('gone'):
                        shutil.rmtree(self.run)
                        if route == 'gone-empty':
                            shutil.rmtree(self.saved)
                    plan = self.cmd('local', 'clean', '--stale', '0', '--scratch', self.root)
                    self.assertIn(str(self.run), plan)
                    out = self.cmd('local', 'clean', '--stale', '0', '--scratch', self.root,
                                   '--yes', ok=route != 'gone-kept')
                if route == 'gone-kept':
                    self.assertIn('work that was never applied', out)
                    self.assertTrue((self.saved / 'out/report.md').exists())
                    self.cmd('local', 'clean', self.run, '--discard')
                else:
                    self.assertIn('unmarked legacy run', out)
                self.assertFalse(self.run.exists() or self.saved.exists())
                self.assertFalse(Path(self.store.path).exists())
                if route.startswith('gone'):
                    # Released recovery drops the absent RUN's row; TMP is left as an orphan.
                    self.assertTrue(tmp.exists())
                    with self.assertRaises(StopIteration):
                        self.registry_row()
                else:
                    self.assertFalse(tmp.exists())
                    self.assertTrue(self.registry_row().get('cleaned'))

    def test_legacy_internal_tmp_and_failed_one_filesystem_removal(self):
        self.env['QARGI_RUN_TMP'] = str(self.root / 'unavailable')
        self.prepare()
        tmp = self.run / 'tmp'
        self.assertTrue(tmp.is_dir())
        (tmp / 'keep').write_text('mounted evidence')
        self.unmark()
        shim = self.bin / 'rm'
        real_rm = shutil.which('rm')
        shim.write_text(f'#!{sys.executable}\nimport os, sys\n'
                        f'if {str(tmp)!r} in sys.argv:\n'
                        "    assert '--one-file-system' in sys.argv\n"
                        '    sys.exit(1)\n'
                        f'os.execv({real_rm!r}, [{real_rm!r}, *sys.argv[1:]])\n')
        shim.chmod(0o755)
        out = self.cmd('local', 'clean', self.run, '--discard', ok=False)
        self.assertIn('not recorded as cleaned', out)
        self.assertEqual((tmp / 'keep').read_text(), 'mounted evidence')
        self.assertFalse(self.registry_row().get('cleaned'))
        shim.unlink()
        self.cmd('local', 'clean', self.run, '--discard')
        self.assertFalse(self.run.exists())

    def test_prepare_canonical_tmp_paths_and_repointed_alias_cleanup(self):
        parent = self.root / 'real-tmp'
        parent.mkdir()
        alias = self.root / 'alias-tmp'
        alias.symlink_to(parent, target_is_directory=True)
        decoy = self.root / 'decoy-tmp'
        decoy.mkdir()
        task = self.root / 'input-task'
        task.write_text('Offline canonical path fixture')
        for spelling in ('alias', 'relative', 'dotdot'):
            for role in ('build', 'review'):
                with self.subTest(spelling=spelling, role=role):
                    named = {'alias': str(alias), 'relative': '../real-tmp',
                             'dotdot': str(self.repo / '../real-tmp') + '/'}[spelling]
                    self.env['QARGI_RUN_TMP'] = named
                    out = self.cmd('local', 'prepare', '--repo', self.repo, '--base', 'develop',
                                   '--slug', 'canonical', '--scratch', self.root, '--role', role,
                                   '--task-file', task, '--done', 'true')
                    run = Path(next(l[4:] for l in out.splitlines() if l.startswith('RUN=')))
                    tmp = Path(next(l[4:] for l in out.splitlines() if l.startswith('TMP=')))
                    self.assertEqual(tmp.parent, parent)
                    self.assertEqual((run / 'tmpdir').read_text().strip(), str(tmp))
                    self.assertIn('TMP: ' + str(tmp), (run / 'task.md').read_text())
                    rows = [json.loads(l) for l in (self.state / 'local-runs.jsonl').read_text().splitlines()]
                    self.assertEqual(next(r for r in rows if r['run'] == str(run))['tmpdir'], str(tmp))
                    work = json.loads((Path(A.Store(run).path) / 'work.json').read_text())
                    self.assertEqual(work['tmp']['path'], str(tmp))
                    if spelling == 'alias':
                        alias.unlink()
                        alias.symlink_to(decoy, target_is_directory=True)
                        other = decoy / tmp.name
                        other.mkdir()
                        (other / 'keep').write_text('decoy')
                    self.cmd('local', 'clean', run, '--discard')
                    self.assertFalse(tmp.exists() or run.exists())
                    if spelling == 'alias':
                        self.assertEqual((other / 'keep').read_text(), 'decoy')
                        alias.unlink()
                        alias.symlink_to(parent, target_is_directory=True)

    def test_prepare_stamps_the_generation_of_tmp_and_clean_needs_no_token(self):
        seen = set()
        for role in ('build', 'review'):
            with self.subTest(role=role):
                run = self.prepare(role)
                work = json.loads((Path(A.Store(run).path) / 'work.json').read_text())
                tmp = Path(work['tmp']['path'])
                token = tmp / '.qargi-generation'
                self.assertRegex(work['tmp']['generation'], r'^[0-9a-f]{32}$')
                self.assertEqual(token.read_text(), work['tmp']['generation'] + '\n')
                self.assertEqual((token.stat().st_mode & 0o7777, token.stat().st_uid), (0o600, os.geteuid()))
                self.assertNotIn('generation', work['run'])             # the run directory has none
                fd = os.open(tmp, os.O_RDONLY | os.O_DIRECTORY)
                self.addCleanup(os.close, fd)
                self.assertEqual(A.Store.tmp_generation(fd), work['tmp']['generation'])
                seen.add(work['tmp']['generation'])                      # a new value for each directory
                self.cmd('local', 'clean', run, '--discard')
                self.assertFalse(tmp.exists() or run.exists())
        self.assertEqual(len(seen), 2)
        # cleanup reads no token: a record without one is cleaned, and one with a malformed value is refused as a corrupt record
        self.prepare()
        path = Path(self.store.path) / 'work.json'
        work = json.loads(path.read_text())
        tmp = Path(work['tmp']['path'])
        work['tmp']['generation'] = 'not a token'
        path.write_text(json.dumps(work))
        self.cmd('local', 'clean', self.run, '--discard', ok=False)
        self.assertTrue(tmp.exists() and self.run.exists())
        del work['tmp']['generation']
        path.write_text(json.dumps(work))
        self.cmd('local', 'clean', self.run, '--discard')
        self.assertFalse(tmp.exists() or self.run.exists())

    def test_a_run_prepared_before_tmp_evidence_was_taken_at_creation_still_launches(self):
        """A run prepared before prepare read TMP's identity in the step that makes it: initialization read the identity of the
        directory it found (Store._work_identity) and wrote the token then. Its record has the fields a record of today has but fs, and
        both launch checks (the build of the plan and the one directly before the member starts) take it."""
        self.prepare()
        path = Path(self.store.path) / 'work.json'
        work = json.loads(path.read_text())
        tmp = work['tmp']['path']
        self.assertEqual(set(work['tmp']), {'path', 'inode', 'parent', 'generation', 'fs'})
        os.unlink(os.path.join(tmp, A.TMP_TOKEN))
        earlier = A.Store._work_identity(tmp)                    # what initialization recorded then
        fd = os.open(tmp, os.O_RDONLY | os.O_DIRECTORY)
        try:
            earlier['generation'] = A.Store._stamp_generation(fd)
        finally:
            os.close(fd)
        work['tmp'] = earlier
        path.write_text(json.dumps(work))
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.cmd('local', 'run', self.run)
        self.assertEqual(json.loads((self.run / 'dispatch.json').read_text())['outcome'], 'ok')

    def test_retry_strict_and_original_authority_immutable(self):
        self.prepare()
        original = self.state_json()["prepared"]
        self.verify()
        self.dispatch()
        self.assertEqual(self.state_json()["current"], 2)
        self.assertFalse((self.run / "verified").exists())
        self.commit()
        # Both mirror forgeries must be irrelevant to strict retry acceptance.
        forged = f"local refs/heads/develop {self.git('rev-parse', 'HEAD')}\n"
        (self.run / "verified").write_text(forged)
        (self.run / "refs.before").write_text(forged)
        (self.run / "started").write_text("0\n")
        self.assertIn("REFS CHANGED", self.cmd("local", "verify", self.run, ok=False))
        self.assertEqual(self.state_json()["prepared"], original)
        self.assertEqual(self.state_json()["attempts"][-1]["gate"], "strict")
        self.assertTrue((Path(self.store.path) / "a1.saved.1").is_dir())

    def test_forged_first_verification_and_feature_gate(self):
        self.prepare()
        self.commit()
        forged = f"local refs/heads/develop {self.git('rev-parse', 'HEAD')}\n"
        (self.run / "verified").write_text(forged)
        (self.run / "refs.before").write_text(forged)
        (self.run / "applied").write_text(f"agent/forged {self.sha}\n")
        self.assertIn("REFS CHANGED", self.cmd("local", "verify", self.run, ok=False))
        runs = lead_usage.open_runs(str(self.state), str(self.repo), "")
        self.assertEqual(runs[0][4], "prepared, not verified")

    def test_between_attempt_and_journaled_moves(self):
        self.prepare()
        self.verify()
        self.commit()  # relaxed observation before the new strict baseline
        self.dispatch()
        old = self.git("rev-parse", "HEAD")
        new = self.commit()
        p = subprocess.run(["bash", "-c", '. "$1/lib/lib.sh"; . "$1/lib/gitflow.sh"; journal_line "$2" refs/heads/develop "$3" "$4" fixture "" ""',
                            "fixture", str(ROOT), str(self.repo), old, new], env=self.env, text=True, capture_output=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.verify()
        before = self.record.read_bytes()
        self.verify()
        self.assertEqual(before, self.record.read_bytes(), "observation must not burn a retention slot")

    def test_remote_change_refused(self):
        remote = self.root / "remote.git"
        self.git("init", "--bare", "-q", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.git("push", "-q", "origin", "develop")
        self.prepare()
        self.verify()
        self.dispatch()
        self.commit()
        self.git("push", "-q", "origin", "develop")
        self.assertIn("ref of origin moved", self.cmd("local", "verify", self.run, ok=False))

    def test_repeated_verification_advances_refs_without_replacing_generation(self):
        for saved in (False, True):
            with self.subTest(saved=saved):
                self.prepare()
                self.dispatch()
                self.verify()
                first = self.state_json()["attempts"][-1]["verified"]
                marker = (self.saved / "attempt").read_bytes()
                output = self.bytes_tree(self.saved / "out")
                old = self.git("rev-parse", "HEAD")
                tip = self.commit()
                self.git("branch", "agent/new2")
                args = ("local", "verify", "--saved", self.run.name) if saved else ("local", "verify", self.run)
                self.cmd(*args)
                accepted = self.state_json()["attempts"][-1]
                self.assertEqual(accepted["verified"]["nonce"], first["nonce"])
                self.assertNotEqual(accepted["verified"]["sha256"], first["sha256"])
                self.assertEqual(len(accepted["history"]), 1)
                self.assertEqual(marker, (self.saved / "attempt").read_bytes())
                self.assertEqual(output, self.bytes_tree(self.saved / "out"))
                self.assertEqual(accepted["saved"], [])
                before = self.record.read_bytes()
                self.cmd(*args)
                self.assertEqual(before, self.record.read_bytes())
                self.git("branch", "-D", "agent/new2")
                self.assertIn("REFS CHANGED", self.cmd(*args, ok=False))
                self.git("branch", "agent/new2", tip)
                self.git("reset", "--hard", old)
                self.assertIn("REFS CHANGED", self.cmd(*args, ok=False))
                self.git("commit", "-q", "--allow-empty", "-m", "unrelated rewrite")
                self.assertIn("REFS CHANGED", self.cmd(*args, ok=False))
                self.git("reset", "--hard", tip)
                self.git("branch", "-D", "agent/new2")

    def test_dry_and_preflight_preserve_bytes(self):
        self.prepare()
        self.dispatch()
        self.verify()
        run_before, private_before = self.bytes_tree(self.run), self.bytes_tree(Path(self.store.path))
        saved_before = self.bytes_tree(self.saved)
        self.cmd("local", "run", self.run, "--again", "--dry-run")
        self.cmd("local", "run", self.run, "--again", "--model", "not-a-model", ok=False)
        self.assertEqual(run_before, self.bytes_tree(self.run))
        self.assertEqual(private_before, self.bytes_tree(Path(self.store.path)))
        self.assertEqual(saved_before, self.bytes_tree(self.saved))
        (self.run / "out/transcript").unlink()
        (self.run / "out/transcript").symlink_to(self.root / "nonexistent")
        self.dispatch(ok=False)
        self.assertEqual(private_before, self.bytes_tree(Path(self.store.path)))
        self.assertEqual(saved_before, self.bytes_tree(self.saved))

    def test_active_public_verbs_refuse_and_member_fds_closed(self):
        self.prepare()
        (self.run / "wait-member").touch()
        ready = Path((self.run / "tmpdir").read_text().strip()) / "member-ready"   # the fake member writes it into its TMPDIR
        p = subprocess.Popen([str(ROOT / "bin/qargi"), "local", "run", str(self.run)],
                             env=self.env, cwd=self.repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 15
            while not ready.exists() and p.poll() is None and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(ready.exists())
            for args in [("local", "verify", self.run), ("review", "apply", self.run, "--project", "demo"),
                         ("local", "close", self.run, "--applied-by-am"), ("local", "clean", self.run, "--discard")]:
                self.assertIn("lifecycle lock", self.cmd(*args, ok=False))
            (self.run / "release-member").touch()
            out, err = p.communicate(timeout=15)
            self.assertEqual(p.returncode, 0, out + err)
            self.verify()
        finally:
            (self.run / "release-member").touch()
            if p.poll() is None:
                p.terminate()
            p.communicate(timeout=15)

    def test_missing_state_is_not_legacy_and_legacy_dispatch_refused(self):
        self.prepare()
        original = self.record.read_bytes()
        self.record.unlink()
        for args in [("local", "verify", self.run), ("local", "run", self.run), ("local", "clean", self.run, "--discard")]:
            self.cmd(*args, ok=False)
        self.record.write_bytes(original)
        self.record.chmod(0o600)
        self.record.write_text("{broken")
        self.cmd("local", "verify", self.run, ok=False)
        self.record.write_bytes(original)
        reg = self.state / "local-runs.jsonl"
        row = json.loads(reg.read_text())
        del row["lifecycle"]
        reg.write_text(json.dumps(row) + "\n")
        self.assertIn("legacy run", self.cmd("local", "verify", self.run))
        self.assertIn("legacy run", self.cmd("local", "run", self.run, ok=False))
        before = self.bytes_tree(self.run)
        tmp = Path((self.run / 'tmpdir').read_text().strip())
        self.assertIn('ownership unavailable', self.cmd('local', 'clean', self.run, '--discard', ok=False))
        self.assertEqual(before, self.bytes_tree(self.run))
        self.assertTrue(tmp.is_dir())

    def test_external_read_only_report_without_dispatch(self):
        self.prepare("review")
        self.cmd("review", "save", self.run, input="# Findings\nNo findings.\nverdict: accept\n")
        self.verify()
        self.assertIsNone(self.state_json()["attempts"][-1]["dispatch"])
        self.cmd("local", "clean", self.run)
        self.assertFalse(Path(self.store.path).exists())


class ApplyAndSignals(Integration):
    """Clean receipts, saved generations, apply, signals to a running attempt and a clean that resumes."""

    def test_local_clean_writes_the_outcome_receipt_or_exits_3_with_the_run_kept(self):
        self.prepare("review")
        self.cmd("review", "save", self.run, input="# Findings\nNo findings.\nverdict: accept\n")
        self.verify()
        receipts = self.state / "attempts" / ".receipts"
        receipt = receipts / ("%s.%s.json" % (self.run.name, self.state_json()["prepared"]["identity"]))
        # The receipt cannot be written: its directory is not private to the lead.
        receipts.mkdir()
        receipts.chmod(0o755)
        kept = lambda: [self.bytes_tree(p) for p in (Path(self.store.path), self.saved)]
        before = kept()
        p = subprocess.run([str(ROOT / "bin/qargi"), "local", "clean", str(self.run)], cwd=self.repo, env=self.env,
                           text=True, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("qargi: lifecycle: outcome receipt %s cannot be written (lifecycle state must be lead-owned with "
                      "private permissions); nothing was removed: correct the cause and rerun local clean, or --discard "
                      "drops the run without a receipt" % receipt, p.stderr)
        self.assertNotIn("cleaned", p.stdout)
        self.assertEqual(kept(), before)
        self.assertEqual(os.listdir(receipts), [])
        self.assertTrue((self.run / "out/report.md").is_file())
        self.assertTrue(Path((self.run / "tmpdir").read_text().strip()).is_dir())
        self.assertFalse((Path(self.store.area) / self.store.clean_name).exists())
        self.assertFalse(self.registry_row().get("cleaned"))
        # The cause corrected, the same clean goes through and leaves the receipt and nothing else of the run.
        receipts.chmod(0o700)
        self.assertIn("cleaned " + str(self.run), self.cmd("local", "clean", self.run))
        self.assertEqual(os.listdir(receipts), [receipt.name])
        st = receipt.stat()
        self.assertEqual((st.st_mode & 0o7777, st.st_nlink), (0o600, 1))
        doc = json.loads(receipt.read_text())
        self.assertEqual({k: doc[k] for k in ("version", "run", "slug", "role", "class", "base", "apply", "disposition")},
                         {"version": 1, "run": self.run.name, "slug": "example", "role": "review", "class": "read-only",
                          "base": {"branch": "develop", "commit": self.sha}, "apply": "none", "disposition": "cleaned"})
        self.assertEqual((doc["verification"]["state"], doc["attempt_count"]), ("verified", 1))
        self.assertFalse(self.run.exists() or self.saved.exists() or Path(self.store.path).exists())
        self.assertTrue(self.registry_row().get("cleaned"))
        self.assertIn("cleaned already", self.cmd("local", "clean", self.run))
        self.assertEqual(os.listdir(receipts), [receipt.name])

    def test_saved_generation_failure_recovery_and_identity(self):
        self.prepare()
        (self.run / "out/report.md").write_text("C1")
        self.verify()
        r1 = self.state_json()["attempts"][-1]["verified"]
        with self.locked():
            marker = self.store.prepare_save()
            self.saved.mkdir(mode=0o700)
            (self.saved / "attempt").write_text(marker)
            (self.saved / "attempt").chmod(0o600)
            (self.saved / "out").mkdir()
            (self.saved / "out/report.md").write_text("failed C2")
            (self.saved / "refs.before").write_bytes((Path(self.store.path) / "prepared.refs").read_bytes())
            with self.assertRaises(A.Refuse):
                self.store.saved_copy()
        self.cmd("local", "verify", "--saved", self.run.name, ok=False)
        self.assertEqual(self.state_json()["attempts"][-1]["verified"], r1)
        self.assertEqual((Path(self.store.path) / "a1.saved.2/out/report.md").read_text(), "failed C2")
        (self.run / "out/report.md").write_text("C2 accepted")
        self.verify()
        self.assertNotEqual(self.state_json()["attempts"][-1]["verified"]["nonce"], r1["nonce"])
        self.assertEqual((self.saved / "out/report.md").read_text(), "C2 accepted")
        (self.saved / "attempt").write_text("0" * 32 + " 1 " + "0" * 32 + "\n")
        self.cmd("local", "verify", "--saved", self.run.name, ok=False)

    def test_setup_and_spawn_failures_keep_prior_products(self):
        self.prepare()
        self.dispatch()
        self.verify()
        report = (self.saved / "out/report.md").read_bytes()
        transcript = (self.saved / "out/transcript").read_bytes()
        # Valid executable selection, but the kernel cannot execute this format. The runner starts it itself only without the member box (in the
        # box the box starts and the program in it fails).
        with mock.patch.dict(os.environ), mock.patch.dict(self.env), mock.patch.dict(self.answers["models"]):
            self.no_box()
            self.pin_unrunnable()
            self.dispatch(ok=False)
        self.pin_fake()  # Restore the boxed runtime for the separate setup failure.
        a = self.state_json()["attempts"][-1]
        self.assertIsNone(a["verified"])
        self.assertEqual(a["dispatch"]["outcome"], "not-started")
        retained = Path(self.store.path) / "a1.saved.1/out"
        self.assertEqual((retained / "report.md").read_bytes(), report)
        self.assertEqual((retained / "transcript").read_bytes(), transcript)
        # Exercise setup failure after begin via the same owning runtime function.
        with self.locked():
            refs = (Path(self.store.path) / a["baseline"]).read_bytes()
            pending = self.store.gate_pending(refs, epoch=int(time.time()))
            with mock.patch.object(R, "run_started", side_effect=OSError("setup failed")) as started:
                with self.assertRaisesRegex(OSError, "setup failed"):
                    self.run_prelaunch(pending, refs)
                started.assert_called_once()
        self.assertEqual(self.state_json()["attempts"][-1]["dispatch"]["outcome"], "not-started")

    def test_injected_runner_fixture_uses_real_authority(self):
        self.prepare()
        with mock.patch.object(R, "main", R.main), mock.patch.object(R, "run_it", R.run_it):
            wire(R)
            self.assertEqual(R.main([str(self.run), "--project", "demo", "--runtime", "codex", "--class", "write"]), 0)
        self.assertEqual(self.state_json()["attempts"][-1]["dispatch"]["outcome"], "ok")
        for fd in (7, 8):
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_runtime_failure_timeout_and_unknown_probe_cannot_complete_ok(self):
        for mode in ('failure', 'timeout', 'unknown-probe'):
            with self.subTest(mode=mode):
                self.prepare()
                code = {'failure': 'raise SystemExit(7)',
                        'timeout': 'import time; time.sleep(30)',
                        'unknown-probe': 'pass'}[mode]
                self.fake.write_text('#!/usr/bin/env python3\n' + code + '\n')
                self.pin_fake()
                with mock.patch.object(R, 'main', R.main), mock.patch.object(R, 'run_it', R.run_it):
                    wire(R)
                    probe = (mock.patch.object(R, 'group_left', side_effect=PermissionError('unknown group'))
                             if mode == 'unknown-probe' else contextlib.nullcontext())
                    with probe:
                        rc = R.main([str(self.run), '--project', 'demo', '--runtime', 'codex',
                                     '--class', 'write', '--timeout', '1'])
                self.assertNotEqual(rc, 0)
                dispatch = json.loads((self.run / 'dispatch.json').read_text())
                self.assertEqual(dispatch['timed_out'], mode == 'timeout')
                self.assertEqual(dispatch['outcome'], 'refused' if mode == 'unknown-probe' else 'failed')
                if mode == 'unknown-probe':
                    self.assertIsNone(dispatch['group_left'])
                self.assertEqual(self.state_json()['attempts'][-1]['dispatch']['outcome'], 'failed')
                self.assertIsNone(self.state_json()['attempts'][-1]['verified'])
                self.assertFalse(R.group_left(dispatch['member']))

    def collect(self):
        clone = self.run / "clone"
        (clone / "result.txt").write_text("result\n")
        self.git("-c", "user.name=Fixture Member", "-c", "user.email=member@example.invalid", "add", "result.txt", repo=clone)
        self.git("-c", "user.name=Fixture Member", "-c", "user.email=member@example.invalid", "commit", "-q", "-m", "Add result", "-m",
                 "Record the offline fixture result for integration testing.", repo=clone)
        sha = self.git("rev-parse", "HEAD", repo=clone)
        patches = self.run / "out/patches"
        patches.mkdir()
        self.git("format-patch", "--binary", "-o", str(patches), self.sha + "..HEAD", repo=clone)
        manifest = {"status": "DONE", "commits": [{"sha": sha, "subject": "Add result"}],
                    "done": {"command": "true", "exit_code": 0},
                    "gates": [{"name": "secret-scan", "command": "qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", "result": "pass",
                               "exit_code": 0, "verdict_line": "secret-scan pass 1 commits, 0 allowed"}],
                    "commit_advice": [{"sha": sha, "why_separate": "fixture", "depends_on": [], "builds_alone": True}],
                    "patch_groups": [{"name": "fixture", "why": "fixture", "commits": [sha]}]}
        (self.run / "out/manifest.json").write_text(json.dumps(manifest))
        (self.run / "out/series.md").write_text("One fixture patch.\n")

    def test_apply_uses_prepared_base_nested_verify_scrub_and_clean(self):
        self.prepare()
        self.collect()
        self.verify()
        # Legitimate lead move after verification cannot change the patch base.
        new = self.commit()
        (self.run / "refs.before").write_text(f"local refs/heads/develop {new}\n")
        self.cmd("review", "apply", self.run, "--project", "demo")
        self.assertEqual(self.git("rev-parse", "agent/example^"), self.sha)
        self.assertEqual(self.git("show", "-s", "--format=%an <%ae>", "agent/example"), "Fixture Lead <lead@example.invalid>")
        (self.run / "applied").unlink()  # the private apply record still refuses retry
        self.assertIn("apply record", self.dispatch(ok=False))
        self.git("merge", "--no-edit", "agent/example")
        self.cmd("local", "clean", self.run)
        self.assertFalse(self.run.exists())
        self.assertFalse(Path(self.store.path).exists())

    def test_closed_and_cleaned_retry_refused(self):
        self.prepare()
        self.collect()
        self.verify()
        self.cmd("local", "close", self.run, "--applied-by-am")
        self.assertIn("closed", self.dispatch(ok=False))
        self.cmd("local", "clean", self.run)
        self.cmd("local", "run", self.run, "--again", ok=False)

    def test_saved_apply_after_directory_loss(self):
        self.prepare()
        self.collect()
        self.verify()
        shutil.rmtree(self.run)
        self.cmd("local", "verify", "--saved", self.run.name)
        self.cmd("review", "apply", "--from-saved", self.run.name, "--project", "demo")
        self.assertEqual(self.git("rev-parse", "agent/example^"), self.sha)
        self.git("merge", "--no-edit", "agent/example")
        self.cmd("local", "clean", self.run)

    def test_a_keep_view_a_killed_clean_left_is_ignored_by_apply_from_saved_and_clean(self):
        # a clean killed while it kept a file under a second name leaves its .keep-view.XXXXXX (a hard link of the file) beside the OUT it
        # copied from: in RUN, and in the saved copy. Neither stops review apply --from-saved, nor the clean that comes after, which keeps
        # the side file and removes the view with the copy it is in.
        self.prepare()
        self.collect()
        (self.run / "out/proposed.diff").write_text("proposed\n")
        self.verify()
        saved = self.state / "runs" / self.run.name
        for parent in (self.run, saved):
            view = parent / ".keep-view.Ab12Cd"
            view.mkdir(mode=0o700)
            os.link(parent / "out/proposed.diff", view / "proposed.diff.saved")
        self.cmd("local", "verify", self.run)
        shutil.rmtree(self.run)
        self.cmd("local", "verify", "--saved", self.run.name)
        self.cmd("review", "apply", "--from-saved", self.run.name, "--project", "demo")
        self.assertEqual(self.git("rev-parse", "agent/example^"), self.sha)
        self.git("merge", "--no-edit", "agent/example")
        out = self.cmd("local", "clean", self.run)
        kept = self.state / "runs-kept" / self.run.name
        self.assertEqual((kept / "proposed.diff").read_text(), "proposed\n")
        self.assertEqual(sorted(p.name for p in kept.iterdir()), ["proposed.diff"], out)
        self.assertFalse(saved.exists())

    def test_replacement_during_scrub_is_scrubbed_at_apply(self):
        scrub = self.root / "scrub.py"
        self.answers["review"]["scrub"] = "python3 " + shlex.quote(str(scrub))
        (self.conf / "projects/demo.json").write_text(json.dumps(self.answers))
        self.prepare()
        self.collect()
        patch = next((self.run / "out/patches").glob("*.patch"))
        scrub.write_text("from pathlib import Path\n"
                         "assert Path('result.txt').read_text() == 'result\\n', 'reject replacement'\n"
                         f"p = Path({str(patch)!r})\n"
                         "p.write_text(p.read_text().replace('+result\\n', '+BAD\\n'))\n")
        self.cmd("review", "check", self.run / "out")
        self.assertIn("scrub", self.cmd("review", "apply", self.run, "--project", "demo", ok=False))
        self.assertEqual(self.git("branch", "--list", "agent/example"), "")

    def test_changed_accepted_output_refused_by_verify_check_apply(self):
        self.prepare()
        self.collect()  # External/session output: no local dispatch.
        self.verify()
        original = self.bytes_tree(self.saved / "out")
        patch = next((self.run / "out/patches").glob("*.patch"))
        patch.write_text(patch.read_text().replace('+result\n', '+changed\n'))
        for args in [("local", "verify", self.run), ("review", "check", self.run / "out"),
                     ("review", "apply", self.run, "--project", "demo")]:
            self.assertIn("OUT changed since acceptance", self.cmd(*args, ok=False))
        self.assertEqual(original, self.bytes_tree(self.saved / "out"))
        self.assertEqual(self.git("branch", "--list", "agent/example"), "")

    def test_historical_runs_directory_permissions_upgrade(self):
        self.prepare()
        runs = self.state / "runs"
        runs.mkdir(mode=0o755)
        runs.chmod(0o755)
        self.verify()
        self.assertEqual(runs.stat().st_mode & 0o777, 0o700)

    def test_failed_retry_stale_cleanup_keeps_retained_product(self):
        self.prepare()
        (self.run / "out/report.md").write_text("C1")
        self.verify()
        self.pin_unrunnable()
        self.dispatch(ok=False)
        self.assertIn("cannot be attributed", self.cmd("local", "verify", self.run, ok=False))
        retained = Path(self.store.path) / "a1.saved.1/out/report.md"
        shutil.rmtree(self.run)
        self.cmd("local", "clean", "--stale", "0", "--scratch", self.root, "--yes", ok=False)
        self.assertEqual(retained.read_text(), "C1")
        self.assertTrue(self.record.exists())

    def test_forked_group_refuses_public_retry_and_cleanup_preserving_evidence(self):
        self.prepare('review')
        self.cmd('review', 'save', self.run, input='# Findings\nNo findings.\nverdict: accept\n')
        self.verify()
        with ForkAfterEnumeration() as group:
            with self.locked():
                refs = (Path(self.store.path) / 'prepared.refs').read_bytes()
                self.store.begin(self.store.gate_pending(refs, epoch=int(time.time())), refs)
                self.store.member(group.pgid)
                original = os.listdir
                def enumerate_then_fork(path):
                    names = original(path)
                    if path == '/proc':
                        group.fork_and_exit()
                        self.assertNotIn(str(group.child), names)
                    return names
                with mock.patch.object(os, 'listdir', side_effect=enumerate_then_fork):
                    with self.assertRaisesRegex(A.Refuse, 'quiescence unknown'):
                        self.store.end('ok')
                record = self.state_json()
                record['attempts'][-1]['dispatch']['runner']['token'] = '0'
                self.record.write_bytes(A.encode(record))
            tmp = Path((self.run / 'tmpdir').read_text().strip())
            (tmp / 'evidence').write_text('keep')
            snapshot = lambda: [self.bytes_tree(p) for p in (self.run, tmp, Path(self.store.path))]
            before = snapshot()
            for args in (('run', self.run, '--again'), ('clean', self.run), ('clean', self.run, '--discard')):
                self.assertIn('busy', self.cmd('local', *args, ok=False))
                self.assertEqual(before, snapshot())
        self.cmd('local', 'clean', self.run, '--discard')

    def test_real_prelaunch_signal_records_not_started(self):
        self.prepare()
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=signum), self.locked():
                refs = (Path(self.store.path) / "prepared.refs").read_bytes()
                pending = self.store.gate_pending(refs, epoch=int(time.time()))
                original = A.Store.begin
                def begin(store, *args):
                    result = original(store, *args)
                    os.kill(os.getpid(), signum)
                    return result
                with mock.patch.object(A.Store, "begin", begin), mock.patch.object(R, "run_started") as started:
                    rc = self.run_prelaunch(pending, refs)
                self.assertEqual(rc, 128 + signum)
                started.assert_not_called()
                self.assertEqual(self.state_json()["attempts"][-1]["dispatch"]["outcome"], "not-started")
        self.cmd("local", "clean", self.run, "--discard")

    def test_late_signal_preserves_completed_attempt_for_verify(self):
        self.prepare()
        self.collect()
        original = R.clear_home
        def late(*args):
            result = original(*args)
            os.kill(os.getpid(), signal.SIGTERM)
            return result
        with mock.patch.object(R, "main", R.main), mock.patch.object(R, "run_it", R.run_it), \
                mock.patch.object(R, "clear_home", side_effect=late):
            wire(R)
            rc = R.main([str(self.run), "--project", "demo", "--runtime", "codex", "--class", "write"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads((self.run / "dispatch.json").read_text())["outcome"], "ok")
        self.assertEqual(self.state_json()["attempts"][-1]["dispatch"]["outcome"], "ok")
        self.verify()
        self.assertIsNotNone(self.state_json()["attempts"][-1]["verified"])

    def test_running_signal_cancels_attempt_and_stops_group(self):
        for linked in (False, True):
            with self.subTest(symlink=linked):
                if linked:
                    target = self.fake.with_suffix('.real')
                    self.fake.rename(target)
                    self.fake.symlink_to(target)
                    self.assertNotEqual(str(self.fake), os.path.realpath(self.fake))
                    self.pin_fake()                      # a pinned script is its own real path
                self.check_running_signal_cancels_attempt_and_stops_group()

    def check_running_signal_cancels_attempt_and_stops_group(self):
        self.no_box()                                            # the signal reaches the member the runner started, not a box
        self.prepare()
        (self.run / "wait-member").touch()
        (self.run / "spawn-child").touch()
        original = subprocess.Popen.wait
        signalled = []
        def interrupt(proc, *args, **kwargs):
            # Profile resolution also waits for subprocesses before run_it. Target
            # only this runtime child, once, even if it is ready before wait starts.
            if proc.args[2:3] == ["exec"] and kwargs.get("timeout") and not signalled:
                # Fail immediately on a dispatch-path mismatch rather than waiting
                # for the looping member's full run timeout without an injection.
                self.assertEqual(proc.args[:3], [str(self.python), os.path.realpath(self.fake), "exec"])
                deadline = time.monotonic() + 10
                # The member creates member-ready before it writes its pid into it: wait for a whole integer.
                ready = None
                while ready is None and time.monotonic() < deadline:
                    try:
                        ready = int((Path((self.run / "tmpdir").read_text().strip()) / "member-ready").read_text())
                    except (FileNotFoundError, ValueError):
                        time.sleep(.01)
                self.assertIsNotNone(ready, "member-ready never held a complete pid")
                self.assertEqual(ready, proc.pid)
                signalled.append(proc.pid)
                os.kill(os.getpid(), signal.SIGTERM)
            return original(proc, *args, **kwargs)
        with mock.patch.object(R, "main", R.main), mock.patch.object(R, "run_it", R.run_it), \
                mock.patch.object(subprocess.Popen, "wait", interrupt):
            wire(R)
            rc = R.main([str(self.run), "--project", "demo", "--runtime", "codex", "--class", "write"])
        self.assertEqual(rc, 128 + signal.SIGTERM)
        dispatch = json.loads((self.run / "dispatch.json").read_text())
        self.assertEqual(signalled, [dispatch["member"]])
        self.assertEqual(dispatch["outcome"], "interrupted")
        self.assertFalse(R.group_left(dispatch["member"]))
        self.assertEqual(self.state_json()["attempts"][-1]["dispatch"]["outcome"], "cancelled")

    def test_failed_retry_cannot_accept_prior_external_output(self):
        self.prepare()
        self.collect()
        self.verify()
        original = self.bytes_tree(self.saved / "out")
        self.fake.write_text("#!/usr/bin/env python3\nraise SystemExit(1)\n")
        self.pin_fake()
        self.dispatch(ok=False)
        self.assertEqual(self.state_json()["attempts"][-1]["dispatch"]["outcome"], "failed")
        check = self.cmd("review", "check", self.run / "out")
        self.assertIn("structural validation of unsuccessful-attempt output is not acceptance", check)
        for args in [("local", "verify", self.run), ("review", "apply", self.run, "--project", "demo")]:
            self.assertIn("cannot be attributed", self.cmd(*args, ok=False))
        self.assertIsNone(self.state_json()["attempts"][-1]["verified"])
        self.assertEqual(original, self.bytes_tree(Path(self.store.path) / "a1.saved.1/out"))

    def test_dead_apply_parent_keeps_live_hook_worktree(self):
        self.prepare()
        self.collect()
        hook = self.repo / ".git/hooks/applypatch-msg"
        hook_ready, release = self.root / "hook-ready", self.root / "hook-release"
        hook.write_text(f"#!{sys.executable}\nimport os, time\nfrom pathlib import Path\n"
                        "assert not Path('/proc/self/fd/7').exists()\n"
                        f"Path({str(hook_ready)!r}).write_text(str(os.getpid()))\n"
                        f"while not Path({str(release)!r}).exists(): time.sleep(.02)\n")
        hook.chmod(0o755)
        p = subprocess.Popen([str(ROOT / "bin/qargi"), "review", "apply", str(self.run), "--project", "demo"],
                             cwd=self.repo, env=self.env, start_new_session=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 20
            while not hook_ready.exists() and p.poll() is None and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertTrue(hook_ready.exists())
            record = self.state / "apply" / (self.run.name + ".json")
            apply = json.loads(record.read_text())
            os.kill(apply["pid"], signal.SIGKILL)
            p.wait(timeout=5)
            hook_pid = int(hook_ready.read_text())
            os.kill(hook_pid, 0)
            worktrees = list(self.state.glob("apply-wt.*"))
            self.assertEqual(len(worktrees), 1)
            for args in [("local", "clean", self.run), ("local", "clean", self.run, "--discard"),
                         ("review", "apply", self.run, "--project", "demo")]:
                self.assertIn("Git-child liveness is unknown", self.cmd(*args, ok=False))
                self.assertTrue(worktrees[0].exists())
                self.assertTrue(record.exists())
                self.assertTrue(self.run.exists())
                os.kill(hook_pid, 0)
        finally:
            release.touch()
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.communicate(timeout=10)

    def test_built_apply_bookkeeping_can_resume(self):
        self.prepare()
        self.collect()
        self.cmd("review", "apply", self.run, "--project", "demo")
        tip = self.git("rev-parse", "agent/example")
        record = self.state / "apply" / (self.run.name + ".json")
        row = json.loads(record.read_text())
        row.update(status="built", pid=2**31 - 1, ptoken="0")
        record.write_text(json.dumps(row))
        self.assertIn("finishing it", self.cmd("review", "apply", self.run, "--project", "demo"))
        self.assertEqual(json.loads(record.read_text())["status"], "done")
        self.assertEqual(self.git("rev-parse", "agent/example"), tip)

    def test_sigkill_during_save_recovers_single_owned_stage(self):
        self.prepare()
        (self.run / "out/report.md").write_text("product")
        ready = self.root / "copy-ready"
        code = '''import sys, os, fcntl, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import attempts as A
s = A.Store(sys.argv[2]); fd = s.open_lock()
if fd != 7: os.dup2(fd, 7); os.close(fd)
fcntl.flock(7, fcntl.LOCK_EX)
copy = A.copy_product
def stop_after_copy(src, dst):
    copy(src, dst)
    Path(sys.argv[3]).touch()
    while True: time.sleep(.02)
A.copy_product = stop_after_copy
A.save_product(s, Path(s.path + '/prepared.refs').read_bytes())
'''
        for _ in range(2):
            p = subprocess.Popen([sys.executable, "-c", code, str(ROOT / "lib"), str(self.run), str(ready)], env=self.env)
            try:
                deadline = time.monotonic() + 10
                while not ready.exists() and p.poll() is None and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(ready.exists())
            finally:
                p.kill()
                p.wait(timeout=5)
            self.assertTrue((Path(self.store.path) / "save.stage/out/report.md").exists())
            ready.unlink()
        self.verify()
        self.assertEqual((self.saved / "out/report.md").read_text(), "product")
        self.assertFalse((Path(self.store.path) / "save.stage").exists())
        self.assertFalse((Path(self.store.path) / "save-stage.json").exists())

    def test_interrupted_clean_resumes_at_each_private_boundary(self):
        for boundary in ("intent", "saved-rename", "staged", "registry", "marker-removed", "state-removed"):
            with self.subTest(boundary=boundary):
                self.prepare()
                tmp = Path((self.run / 'tmpdir').read_text().strip())
                (tmp / 'evidence').write_text('temporary evidence')
                (self.run / "out/report.md").write_text("retained product")
                self.verify()
                with self.locked():
                    self.store.clean_begin(discard=True)
                    if boundary == "saved-rename":
                        rename = A.os.rename
                        def interrupted_rename(*args, **kw):
                            rename(*args, **kw)
                            raise OSError("interrupted after rename")
                        with mock.patch.object(A.os, "rename", side_effect=interrupted_rename):
                            with self.assertRaises(OSError):
                                self.store.clean_stage()
                    elif boundary != "intent":
                        self.store.clean_stage()
                    if boundary in ("registry", "marker-removed", "state-removed"):
                        p = subprocess.run(["bash", "-c", '. "$1/lib/lib.sh"; reg_edit "$2" cleaned',
                                            "test", str(ROOT), str(self.run)], env=self.env, capture_output=True)
                        self.assertEqual(p.returncode, 0, p.stderr)
                        if boundary != "registry":
                            remove = A.shutil.rmtree
                            def interrupted_remove(name, **kw):
                                if boundary == "marker-removed":
                                    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=kw["dir_fd"])
                                    try:
                                        os.unlink("attempt", dir_fd=fd)
                                    finally:
                                        os.close(fd)
                                    raise OSError("interrupted after marker deletion")
                                remove(name, **kw)
                                if name == self.run.name + ".clean":
                                    raise OSError("interrupted after state removal")
                            with mock.patch.object(A.shutil, "rmtree", side_effect=interrupted_remove) as removal:
                                removal.avoids_symlink_attacks = True
                                with self.assertRaises(OSError):
                                    self.store.clean_finish()
                    else:
                        with self.assertRaisesRegex(A.Refuse, "registry must commit"):
                            self.store.clean_finish()
                self.assertIn("finished interrupted cleanup", self.cmd("local", "clean", self.run))
                self.assertFalse(self.run.exists())
                self.assertFalse(tmp.exists())
                self.assertFalse(self.saved.exists())
                self.assertFalse(Path(self.store.path).exists())
                self.assertFalse(Path(self.store.path + ".clean").exists())
                self.assertFalse((Path(self.store.area) / self.store.clean_name).exists())
                self.assertIn("cleaned already", self.cmd("local", "clean", self.run))


class Cleanup(Integration):
    """Cleanup of the temporary directory and of replaced, removed or foreign runs, and dead owners."""

    def test_refused_clean_preserves_tmp_run_and_retained_review_generation(self):
        self.prepare('review')
        self.cmd('review', 'save', self.run, input='# Findings\nNo findings.\nverdict: accept\n')
        self.verify()
        with self.locked():
            refs = (Path(self.store.path) / 'prepared.refs').read_bytes()
            pending = self.store.gate_pending(refs, epoch=int(time.time()))
            original = A.Store.begin
            def begin(store, *args):
                result = original(store, *args)
                os.kill(os.getpid(), signal.SIGTERM)
                return result
            with mock.patch.object(A.Store, 'begin', begin), mock.patch.object(R, 'run_started') as started:
                rc = self.run_prelaunch(pending, refs)
        self.assertEqual(rc, 128 + signal.SIGTERM)
        started.assert_not_called()
        self.assertEqual(self.state_json()['attempts'][-1]['dispatch']['outcome'], 'not-started')
        tmp = Path((self.run / 'tmpdir').read_text().strip())
        (tmp / 'wanted-evidence').write_text('keep')
        self.assertTrue((Path(self.store.path) / 'a1.saved.1/out').is_dir())
        snapshot = lambda: [self.bytes_tree(p) for p in (tmp, self.run, Path(self.store.path))]
        kept = snapshot()
        self.assertIn('explicit discard', self.cmd('local', 'clean', self.run, ok=False))
        self.assertEqual(kept, snapshot())
        self.assertEqual((tmp / 'wanted-evidence').read_text(), 'keep')
        self.assertFalse((Path(self.store.area) / self.store.clean_name).exists())
        self.cmd('local', 'clean', self.run, '--discard')
        self.assertFalse(tmp.exists())
        self.assertFalse(self.run.exists())

    def test_clean_keeps_the_side_files_of_every_retained_generation_it_deletes(self):
        self.prepare('review')
        (self.run / 'out/report.md').write_text('# Findings\nNo findings.\nverdict: accept\n')
        (self.run / 'out/only-retained.diff').write_text('retained bytes')
        (self.run / 'out/both.diff').write_text('both bytes')
        self.verify()
        with self.locked():
            self.store.prepare_save()   # the verified copy is retained as a1.saved.1: the state holds it, runs/ID is gone
        retained = Path(self.store.path) / 'a1.saved.1/out'
        self.assertTrue((retained / 'only-retained.diff').is_file())
        (self.run / 'out/only-retained.diff').unlink()
        (self.run / 'out/both.diff').write_text('other bytes')
        out = self.cmd('local', 'clean', self.run, '--discard')
        kept = self.state / 'runs-kept' / self.run.name
        self.assertEqual((kept / 'only-retained.diff').read_text(), 'retained bytes')
        self.assertEqual((kept / 'both.diff').read_text(), 'other bytes')
        self.assertEqual((kept / 'both.diff.a1.saved.1').read_text(), 'both bytes')
        self.assertIn('kept only-retained.diff (retained copy a1.saved.1): copied to %s' % (kept / 'only-retained.diff'), out)
        self.assertFalse(retained.exists() or self.run.exists())

    def test_resumed_clean_keeps_the_side_files_of_the_run_it_moved_aside(self):
        # A clean stopped after it moved RUN to its tombstone: the resume keeps what that OUT holds (a file written after verify, which
        # the saved copy does not hold) before it deletes it, and a replacement made at RUN's name since is neither kept nor removed.
        self.prepare('review')
        (self.run / 'out/report.md').write_text('# Findings\nNo findings.\nverdict: accept\n')
        self.verify()
        (self.run / 'out/late.diff').write_text('late bytes')
        source, tomb = self.interrupted_work_cleanup('run', 'rename')
        self.assertEqual((tomb / 'out/late.diff').read_text(), 'late bytes')
        source.mkdir(mode=0o700)
        (source / 'out').mkdir()
        (source / 'out/foreign.diff').write_text('not this run')
        out = self.cmd('local', 'clean', self.run, '--discard')
        kept = self.state / 'runs-kept' / self.run.name
        self.assertIn('finished interrupted cleanup', out)
        self.assertEqual((kept / 'late.diff').read_text(), 'late bytes')
        self.assertFalse((kept / 'foreign.diff').exists())
        self.assertFalse(tomb.exists())
        self.assertEqual((source / 'out/foreign.diff').read_text(), 'not this run')

    def test_interrupted_clean_uses_owned_tmp_never_member_named_directory(self):
        self.prepare()
        tmp = Path((self.run / 'tmpdir').read_text().strip())
        decoy = self.root / 'qargi-run.Decoy1'
        decoy.mkdir(mode=0o700)
        (decoy / 'keep').write_text('another run')
        (self.run / 'tmpdir').write_text(str(decoy) + '\n')
        with self.locked():
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
        self.assertIn('finished interrupted cleanup', self.cmd('local', 'clean', self.run))
        self.assertFalse(tmp.exists())
        self.assertFalse(self.run.exists())
        self.assertEqual((decoy / 'keep').read_text(), 'another run')

    def test_cleanup_refuses_replaced_tmp_before_staging(self):
        for boundary in ('before-intent', 'after-intent'):
            with self.subTest(boundary=boundary):
                self.prepare('review')
                self.cmd('review', 'save', self.run, input='# Findings\nNo findings.\nverdict: accept\n')
                self.verify()
                tmp = Path((self.run / 'tmpdir').read_text().strip())
                if boundary != 'before-intent':
                    with self.locked():
                        self.store.clean_begin(discard=True)
                        self.store.clean_stage()
                if tmp.exists():
                    tmp.rename(tmp.with_name(tmp.name + '.kept'))
                tmp.mkdir(mode=0o700)
                (tmp / 'replacement').write_text('must not delete')
                snapshot = lambda: [self.bytes_tree(p) for p in (tmp, self.run, self.state / 'attempts', self.state / 'runs')]
                kept = snapshot()
                out = self.cmd('local', 'clean', self.run, '--discard', ok=False)
                self.assertIn('ownership mismatch', out)
                self.assertEqual(kept, snapshot())
                self.assertTrue(self.run.exists())

    def interrupted_work_cleanup(self, key, point):
        """Crash at rename, staged commit, deletion or removed commit of TMP/RUN."""
        item = json.loads((Path(self.store.path) / 'work.json').read_text())[key]
        source = Path(item['path'])
        tomb = Path(A.Store._work_tomb(item, self.state_json()['prepared']['identity']))
        nth = 1 if key == 'tmp' else 2
        seen = []
        real_sync, real_rm, real_commit = A.sync_dir, A.subprocess.run, self.store._clean_commit
        def sync(fd, effect):
            real_sync(fd, effect)
            if point == 'rename' and effect == 'work cleanup rename':
                seen.append(effect)
                if len(seen) == nth:
                    raise OSError('interrupted after rename')
        def remove(*args, **kwargs):
            result = real_rm(*args, **kwargs)
            if point == 'delete':
                seen.append('rm')
                if len(seen) == nth:
                    raise OSError('interrupted after deletion')
            return result
        def commit(row):
            real_commit(row)
            if point in ('staged', 'removed') and row['work'][key]['phase'] == point:
                raise OSError('interrupted after phase commit')
        with self.locked():
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            with mock.patch.object(A, 'sync_dir', sync), mock.patch.object(A.subprocess, 'run', remove), \
                    mock.patch.object(self.store, '_clean_commit', commit):
                with self.assertRaisesRegex(OSError, 'interrupted'):
                    self.store.clean_work()
        self.assertEqual(tomb.exists(), point in ('rename', 'staged'))
        return source, tomb

    def test_cleanup_preserves_replacements_and_finishes(self):
        for key in ('tmp', 'run'):
            for point in ('rename', 'staged', 'delete', 'removed'):
                with self.subTest(key=key, point=point):
                    self.prepare('review')
                    self.cmd('review', 'save', self.run, input='# Findings\nNo findings.\nverdict: accept\n')
                    self.verify()
                    tmp = Path((self.run / 'tmpdir').read_text().strip())
                    source, tomb = self.interrupted_work_cleanup(key, point)
                    source.mkdir(mode=0o700)
                    (source / 'replacement').write_text('must not delete')
                    preserved = self.bytes_tree(source)
                    out = self.cmd('local', 'clean', self.run)
                    self.assertIn('replacement preserved', out)
                    self.assertIn(str(source), out)
                    self.assertEqual(preserved, self.bytes_tree(source))
                    self.assertFalse(tomb.exists())
                    self.assertFalse((self.run if key == 'tmp' else tmp).exists())
                    self.assertFalse(Path(self.store.path).exists() or Path(self.store.path + '.clean').exists())
                    self.assertFalse((Path(self.store.area) / self.store.clean_name).exists())
                    self.assertFalse(self.saved.exists())
                    self.assertTrue(self.registry_row().get('cleaned'))
                    shutil.rmtree(source)

    def test_removed_parent_and_tombstone_recreation(self):
        for kind in ('recreated', 'missing', 'tombstone'):
            with self.subTest(kind=kind):
                rt = self.root / ('rt-' + kind)
                rt.mkdir(mode=0o700)
                self.env['QARGI_RUN_TMP'] = str(rt)
                self.prepare()
                source, tomb = self.interrupted_work_cleanup('tmp', 'removed')
                if kind != 'tombstone':
                    rt.rename(rt.with_name(rt.name + '.old'))
                    if kind == 'recreated':
                        rt.mkdir(mode=0o700)
                if kind != 'missing':
                    for path in (source, tomb):
                        path.mkdir(mode=0o700)
                        (path / 'keep').write_text('foreign')
                    before = [self.bytes_tree(p) for p in (source, tomb)]
                out = self.cmd('local', 'clean', self.run)
                if kind != 'missing':
                    self.assertEqual(before, [self.bytes_tree(p) for p in (source, tomb)])
                self.assertEqual('replacement preserved' in out, kind == 'tombstone')
                self.assertTrue(self.registry_row().get('cleaned'))
                self.assertFalse(self.run.exists())

    def test_staged_parent_recreation_still_refuses(self):
        for kind in ('recreated', 'missing'):
            with self.subTest(kind=kind):
                rt = self.root / ('staged-' + kind)
                rt.mkdir(mode=0o700)
                self.env['QARGI_RUN_TMP'] = str(rt)
                self.prepare()
                source, tomb = self.interrupted_work_cleanup('tmp', 'staged')
                old = rt.with_name(rt.name + '.old')
                rt.rename(old)
                if kind == 'recreated':
                    rt.mkdir(mode=0o700)
                out = self.cmd('local', 'clean', self.run, ok=False)
                self.assertRegex(out, 'parent (ownership mismatch|missing)')
                self.assertTrue((old / tomb.name).is_dir())
                self.assertTrue(self.run.exists())

    def test_clean_says_what_differs_when_a_device_number_changed_and_removes_nothing(self):
        self.prepare()
        path = Path(self.store.path) / 'work.json'
        work = json.loads(path.read_text())
        del work['run']['fs']                                     # a record from before the identity, made since this host started
        for field in ('inode', 'parent'):
            work['run'][field][0] += 1000
        path.write_text(json.dumps(work))
        kept = self.bytes_tree(self.run), path.read_bytes()
        for args in ((), ('--discard',)):
            out = self.cmd('local', 'clean', self.run, *args, ok=False)
            self.assertRegex(out, 'work cleanup ownership mismatch: %s is not shown to be the recorded directory: its device number changed.*'
                                  'left as it is.*run the command again' % self.run)
            self.assertEqual(kept, (self.bytes_tree(self.run), path.read_bytes()))

    def test_clean_accepts_a_run_whose_device_number_changed_at_a_reboot(self):
        """No test can mount btrfs again: the lifecycle commands run as they are, but with the two readers of the host that a reboot on btrfs would
        answer otherwise (subvolume and boot_time of lib/attempts.py) replaced, and the record holds other device numbers than the disk."""
        shim = self.root / 'shim.py'
        shim.write_text("""import os, sys, time
sys.path.insert(0, os.path.dirname(sys.argv[1]))
import attempts as A
A.subvolume = lambda fd: ('5' * 32, 1)
A.boot_time = lambda: int(time.time()) + 100
sys.argv = sys.argv[1:]
sys.exit(A.main())
""")
        python = self.bin / 'python3'
        python.write_text("""#!/usr/bin/env bash
if [ "${1:-}" = -I ] && [ "${2:-}" = -c ] && [ "${5:-}" = attempts ]; then
  touch %(used)s
  exec %(python)s -I %(shim)s "$4/attempts.py" "${@:6}"
fi
exec %(python)s "$@"
""" % dict(python=shlex.quote(shutil.which('python3')), shim=shlex.quote(str(shim)), used=shlex.quote(str(self.root / 'shim-used'))))
        python.chmod(0o755)
        for legacy in (False, True):                                  # legacy: a record from before fs, accepted on all of the evidence
            with self.subTest(legacy=legacy):
                self.prepare()
                self.assertTrue((self.root / 'shim-used').exists())
                path = Path(self.store.path) / 'work.json'
                work = json.loads(path.read_text())
                tmp = Path(work['tmp']['path'])
                for item in work.values():
                    self.assertEqual(item['fs'][1], '5' * 32)
                    if legacy:
                        del item['fs']
                    for field in ('inode', 'parent'):
                        item[field][0] += 1000
                path.write_text(json.dumps(work))
                self.assertTrue(self.run.is_dir() and tmp.is_dir())
                out = self.cmd('local', 'clean', self.run, '--discard')
                self.assertNotIn('ownership mismatch', out)
                self.assertNotIn('was not found after this host started again', out)
                self.assertFalse(self.run.exists() or tmp.exists() or Path(self.store.path).exists())
                self.assertTrue(self.registry_row()['cleaned'])

    def test_a_run_prepared_through_a_jq_that_keeps_numbers_as_doubles_is_cleaned(self):
        """jq before 1.7 rounds an integer above 2^53; the jq here does so to all that prepare builds with it (jq -nc), the request of init too."""
        wrapper = self.bin / 'jq'
        wrapper.write_text("""#!/usr/bin/env bash
set -o pipefail
[ "${1:-}" = -nc ] || exec %(jq)s "$@"
touch %(used)s
%(jq)s "$@" | %(jq)s -c 'walk(if type == "number" then . + 0 else . end)'
""" % dict(jq=shlex.quote(shutil.which('jq')), used=shlex.quote(str(self.root / 'jq-used'))))
        wrapper.chmod(0o755)
        self.prepare()
        wrapper.unlink()
        self.assertTrue((self.root / 'jq-used').exists())
        tmp = Path(json.loads((Path(self.store.path) / 'work.json').read_text())['tmp']['path'])
        self.assertTrue(tmp.is_dir())
        self.cmd('local', 'clean', self.run, '--discard')
        self.assertFalse(self.run.exists() or tmp.exists())

    def test_internal_tmp_cleanup_never_traverses_replacement_run(self):
        parent = self.root
        for point in ('rename', 'staged', 'delete', 'removed'):
            for kind in ('directory', 'symlink'):
                with self.subTest(point=point, kind=kind):
                    # A replacement symlink leaves two registry names for one directory.
                    # Keep that evidence out of the next prepare, including its in-process Store.
                    self.root = parent / (point + '-' + kind)
                    self.root.mkdir(mode=0o700)
                    self.state = self.root / 'state'
                    self.env['QARGI_STATE'] = os.environ['QARGI_STATE'] = str(self.state)
                    self.env['QARGI_RUN_TMP'] = str(self.root / 'unavailable')
                    self.prepare()
                    self.assertEqual(self.registry_row()['tmpdir'], str(self.run / 'tmp'))
                    identity = self.state_json()['prepared']['identity']
                    source, tomb = self.interrupted_work_cleanup('run', point)
                    decoy = self.root / ('decoy-' + point + '-' + kind)
                    decoy.mkdir(mode=0o700)
                    if kind == 'symlink':
                        source.symlink_to(decoy, target_is_directory=True)
                    else:
                        source.mkdir(mode=0o700)
                    (source / 'tmp').mkdir()
                    (source / 'tmp/keep').write_text('replacement TMP')
                    (source / ('.clean.tmp.' + identity)).mkdir()
                    (source / ('.clean.tmp.' + identity) / 'keep').write_text('foreign tomb in replacement RUN')
                    preserved = self.bytes_tree(source)
                    # A row at the symlink target must not be marked cleaned by resolution.
                    decoy_tmp = decoy / 'tmp'
                    decoy_tmp.mkdir(exist_ok=True)  # Already present through the symlink.
                    row = {'run': str(decoy), 'tmpdir': str(decoy_tmp), 'sentinel': 'unchanged'}
                    registry = self.state / 'local-runs.jsonl'
                    with registry.open('a') as stream:
                        stream.write(json.dumps(row) + '\n')
                    decoy_row = registry.read_text().splitlines()[-1]
                    out = self.cmd('local', 'clean', self.run, '--discard')
                    self.assertIn('replacement preserved', out)
                    self.assertEqual(preserved, self.bytes_tree(source))
                    self.assertEqual(source.is_symlink(), kind == 'symlink')
                    self.assertFalse(tomb.exists())
                    self.assertTrue(self.registry_row().get('cleaned'))
                    self.assertEqual(registry.read_text().splitlines()[-1], decoy_row)
                    self.assertFalse((Path(self.store.area) / self.store.clean_name).exists())

    def test_external_cleanup_preserves_replacement_symlinks(self):
        for key in ('tmp', 'run'):
            for point in ('staged', 'delete'):
                with self.subTest(key=key, point=point):
                    self.prepare()
                    source, tomb = self.interrupted_work_cleanup(key, point)
                    decoy = self.root / ('decoy-' + key + '-' + point)
                    decoy.mkdir()
                    (decoy / 'keep').write_text('untouched')
                    source.symlink_to(decoy, target_is_directory=True)
                    out = self.cmd('local', 'clean', self.run)
                    self.assertIn('replacement preserved', out)
                    self.assertTrue(source.is_symlink())
                    self.assertEqual((decoy / 'keep').read_text(), 'untouched')
                    self.assertFalse(tomb.exists())
                    self.assertTrue(self.registry_row().get('cleaned'))

    def test_cleanup_refuses_unowned_or_foreign_work_tombstone(self):
        for key in ('tmp', 'run'):
            for when in ('before-staging', 'after-staging'):
                with self.subTest(key=key, when=when):
                    self.prepare()
                    if when == 'before-staging':
                        item = json.loads((Path(self.store.path) / 'work.json').read_text())[key]
                        tomb = Path(A.Store._work_tomb(item, self.state_json()['prepared']['identity']))
                    else:
                        source, tomb = self.interrupted_work_cleanup(key, 'rename')
                        original = tomb.with_name(tomb.name + '.original')
                        tomb.rename(original)
                        source.mkdir(mode=0o700)
                        (source / 'replacement').write_text('someone else')
                    tomb.mkdir(mode=0o700)
                    (tomb / 'foreign').write_text('not qargi')
                    out = self.cmd('local', 'clean', self.run, '--discard', ok=False)
                    self.assertIn('unowned work cleanup tombstone' if when == 'before-staging'
                                  else 'tombstone ownership mismatch', out)
                    self.assertEqual((tomb / 'foreign').read_text(), 'not qargi')
                    if when == 'after-staging':
                        self.assertEqual((source / 'replacement').read_text(), 'someone else')
                        self.assertTrue(original.is_dir())

    def test_missing_run_cleanup_requires_prepared_tmp_ownership(self):
        for ownership in ('known', 'missing', 'replaced', 'registry-decoy'):
            with self.subTest(ownership=ownership):
                self.prepare()
                tmp = Path((self.run / 'tmpdir').read_text().strip())
                (tmp / 'keep').write_text('diagnostic')
                if ownership == 'missing':
                    (Path(self.store.path) / 'work.json').unlink()
                elif ownership == 'replaced':
                    tmp.rename(tmp.with_name(tmp.name + '.kept'))
                    tmp.mkdir(mode=0o700)
                    (tmp / 'keep').write_text('replacement')
                elif ownership == 'registry-decoy':
                    registry = self.state / 'local-runs.jsonl'
                    rows = [json.loads(line) for line in registry.read_text().splitlines()]
                    decoy = self.root / 'qargi-run.Decoy2'
                    decoy.mkdir(mode=0o700)
                    (decoy / 'keep').write_text('another run')
                    rows[-1]['tmpdir'] = str(decoy)
                    registry.write_text(''.join(json.dumps(row) + '\n' for row in rows))
                shutil.rmtree(self.run)
                self.cmd('local', 'clean', self.run, '--discard', ok=ownership == 'known')
                if ownership == 'known':
                    self.assertFalse(tmp.exists())
                else:
                    self.assertTrue((tmp / 'keep').exists())
                    self.assertTrue(self.record.exists())
                if ownership == 'registry-decoy':
                    self.assertEqual((decoy / 'keep').read_text(), 'another run')

    def test_clean_refuses_replaced_run_before_removing_tmp(self):
        self.prepare()
        tmp = Path((self.run / 'tmpdir').read_text().strip())
        (tmp / 'keep').write_text('diagnostic')
        saved = self.run.with_name(self.run.name + '.kept')
        self.run.rename(saved)
        shutil.copytree(saved, self.run)
        before = self.bytes_tree(self.run)
        self.assertIn('ownership mismatch', self.cmd('local', 'clean', self.run, '--discard', ok=False))
        self.assertEqual(before, self.bytes_tree(self.run))
        self.assertEqual((tmp / 'keep').read_text(), 'diagnostic')

    def test_clean_internal_tmp_and_legacy_ownership_refusal(self):
        self.env['QARGI_RUN_TMP'] = str(self.root / 'unavailable')
        self.prepare()
        tmp = Path((self.run / 'tmpdir').read_text().strip())
        self.assertEqual(tmp, self.run / 'tmp')
        (tmp / 'keep').write_text('diagnostic')
        registry = self.state / 'local-runs.jsonl'
        original = registry.read_text()
        row = json.loads(original)
        del row['lifecycle']
        registry.write_text(json.dumps(row) + '\n')
        self.assertIn('ownership unavailable', self.cmd('local', 'clean', self.run, '--discard', ok=False))
        self.assertEqual((tmp / 'keep').read_text(), 'diagnostic')
        registry.write_text(original)
        self.cmd('local', 'clean', self.run, '--discard')
        self.assertFalse(self.run.exists())

    def test_retry_epoch_precedes_slow_remote_snapshot(self):
        remote = self.root / "remote.git"
        self.git("init", "--bare", "-q", str(remote))
        self.git("remote", "add", "origin", str(remote))
        self.prepare()
        self.verify()
        probe = self.root / "remote-probe"
        real_git = shutil.which("git")
        shim = self.bin / "git"
        shim.write_text(f"#!{sys.executable}\nimport os, sys, time\nfrom pathlib import Path\n"
                        "if 'ls-remote' in sys.argv:\n"
                        "    epoch = int(time.time())\n"
                        f"    Path({str(probe)!r}).write_text(str(epoch))\n"
                        "    while int(time.time()) == epoch: time.sleep(.02)\n"
                        f"os.execv({real_git!r}, [{real_git!r}] + sys.argv[1:])\n")
        shim.chmod(0o755)
        self.dispatch()
        self.assertLessEqual(self.state_json()["attempts"][-1]["epoch"], int(probe.read_text()))

    def test_report_manifests_use_private_prepared_base(self):
        for command in (("review", "save"), ("local", "report")):
            with self.subTest(command=command):
                self.prepare("review")
                (self.run / "refs.before").write_text("local refs/heads/develop " + "f" * 40 + "\n")
                self.cmd(*command, self.run, input="# Findings\nNo findings.\n")
                manifest = json.loads((self.run / "out/manifest.json").read_text())
                self.assertEqual(manifest["base"]["sha"], self.sha)

    def test_dead_owner_unknown_window_refuses_even_discard(self):
        self.prepare()
        # A real short-lived owning process commits begin without member().
        code = '''import sys, os, fcntl, time
sys.path.insert(0, sys.argv[1])
import attempts as A
s = A.Store(sys.argv[2]); f = s.open_lock()
if f != 7: os.dup2(f, 7); os.close(f)
fcntl.flock(7, fcntl.LOCK_EX)
refs = open(s.path + '/prepared.refs', 'rb').read()
s.begin(s.gate_pending(refs, epoch=int(time.time())), refs)
'''
        p = subprocess.run([sys.executable, "-c", code, str(ROOT / "lib"), str(self.run)], env=self.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        (self.run / "dispatch.json").write_text('{"outcome":"ok"}')
        for args in [("local", "verify", self.run), ("local", "clean", self.run, "--discard"), ("local", "run", self.run, "--again")]:
            self.assertIn("liveness unknown", self.cmd(*args, ok=False))

    def test_dead_owner_with_ended_group_reconciles_lost(self):
        self.prepare()
        code = '''import sys, os, fcntl, time, subprocess
sys.path.insert(0, sys.argv[1])
import attempts as A
s = A.Store(sys.argv[2]); f = s.open_lock()
if f != 7: os.dup2(f, 7); os.close(f)
fcntl.flock(7, fcntl.LOCK_EX)
refs = open(s.path + '/prepared.refs', 'rb').read()
s.begin(s.gate_pending(refs, epoch=int(time.time())), refs)
p = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE,
                     start_new_session=True, close_fds=True)
s.member(p.pid)
p.communicate(timeout=5)
'''
        p = subprocess.run([sys.executable, "-c", code, str(ROOT / "lib"), str(self.run)], env=self.env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("cannot be attributed", self.cmd("local", "verify", self.run, ok=False))
        self.assertEqual(self.state_json()["attempts"][-1]["dispatch"]["outcome"], "lost")


if __name__ == "__main__":
    unittest.main(verbosity=2)

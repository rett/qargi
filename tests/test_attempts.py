#!/usr/bin/env python3
"""Offline lifecycle primitives: private state, crash commits and actual fd proof."""
import hermetic  # noqa: F401
import contextlib
import copy
import errno
import fcntl
import io
import json
import os
from pathlib import Path
import shutil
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
import attempt_fixture as F
from attempt_fixture import ForkAfterEnumeration
from test_member_sandbox import allocation_locks


class Attempts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.enterContext(allocation_locks(self.root))
        self.state = self.root / "state"
        self.run = self.root / "qargi.Abc123"
        self.run.mkdir(mode=0o700)
        self.env = mock.patch.dict(os.environ, QARGI_STATE=str(self.state),
                                   QARGI_CONF=str(self.root / "conf"), DA_NOSETUP="1")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = A.Store(self.run)
        self.record = Path(self.store.path) / "state.json"
        self.receipts = self.state / "attempts" / ".receipts"

    @contextlib.contextmanager
    def locked(self, store=None):
        store = store or self.store
        try:
            saved_fd = os.dup(7)
        except OSError:
            saved_fd = None
        fd = store.open_lock()
        if fd != 7:
            os.dup2(fd, 7)
            os.close(fd)
        fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            os.close(7)
            if saved_fd is not None:
                os.dup2(saved_fd, 7)
                os.close(saved_fd)

    def write(self, path, data):
        path = Path(path)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o600)

    def register(self, **extra):
        row = dict(run=str(self.run), lifecycle=1)
        row.update(extra)
        self.write(self.state / "local-runs.jsonl", A.encode(row))

    def prepare(self):
        record = self.store.init(b"lead refs\n", epoch=10, base="feature/example", base_sha="a" * 40)
        self.identity = record["prepared"]["identity"]
        self.register()
        return record

    def saved(self, n):
        (self.state / "runs").mkdir(mode=0o700, exist_ok=True)
        path = self.state / "runs" / self.store.id
        if self.record.exists() and (self.state / "local-runs.jsonl").exists():
            marker = self.store.prepare_save().encode()
            if n != self.store.show()["current"]:
                parts = marker.split()
                marker = b" ".join((parts[0], str(n).encode(), parts[2])) + b"\n"
        else:
            marker = b"0" * 32 + b" " + str(n).encode() + b" " + b"0" * 32 + b"\n"
        self.write(path / "attempt", marker)
        self.write(path / "output", b"kept output\n")
        return path

    def shell(self, code, *args, pass_fds=()):
        return subprocess.run(["bash", "-c", 'source "$1/lib/lib.sh"; shift; ' + code,
                               "test", str(ROOT), *map(str, args)],
                              capture_output=True, text=True, timeout=15, pass_fds=pass_fds)

    def receipt(self, store=None, identity=None):
        """The documented location, spelled out: the tests pin it.

        ID.PREPARED.json, where PREPARED is the prepared identity that init
        recorded (kept by prepare(): a finished clean removes the state).
        """
        self.assertRegex(identity or self.identity, r"\A[0-9a-f]{32}\Z")
        return self.receipts / ("%s.%s.json" % ((store or self.store).id, identity or self.identity))

    def outcome_run(self, secret="", **registry):
        """A run with a failed and a successful attempt, verified and applied."""
        record = self.prepare()
        record["prepared"]["request"] = F.request(R.PR.BINDINGS)
        record["attempts"][0]["dispatch"] = F.dispatch("failed", "2026-01-01T00:00:00Z", "2026-01-01T00:05:00Z")
        self.store._commit(record)
        self.row = dict(command_request=1, project="demo", ability="build", profile="build",
                        slug="example-change", **{"class": "write"})
        self.row.update(registry)
        self.register(**self.row)
        record = self.store.begin(self.store.gate_pending(b"gate refs\n", epoch=20), b"gate refs\n")
        record["attempts"][1]["dispatch"] = F.dispatch("ok", "2026-01-01T01:00:00Z", "2026-01-01T01:30:00Z")
        self.store._commit(record)
        saved = self.saved(2)
        self.write(saved / "out" / "manifest.json", json.dumps(F.manifest(secret)).encode())
        self.store.verified(b"accepted refs\n")
        self.write(self.state / "apply" / (self.store.id + ".json"), A.encode(F.applied(str(self.run), secret)))
        (self.run / "task.md").write_text(F.TASK_TEXT + " " + secret)
        return self.store.show()

    def outcome_expected(self, record, **changed):
        expected = {
            "version": 1, "run": "qargi.Abc123", "slug": "example-change", "role": "build", "class": "write",
            "base": {"branch": "feature/example", "commit": "a" * 40}, "final_commit": "b" * 40,
            "requested": {"model": "fake-model-1", "effort": "high"},
            "observed": {"model": None, "effort": None},
            "attempts": [{"n": 1, "outcome": "failed", "started": "2026-01-01T00:00:00Z", "ended": "2026-01-01T00:05:00Z"},
                         {"n": 2, "outcome": "ok", "started": "2026-01-01T01:00:00Z", "ended": "2026-01-01T01:30:00Z"}],
            "attempt_count": 2,
            "verification": {"state": "verified", "at": record["attempts"][-1]["verified"]["at"]},
            "apply": "done", "done": {"status": "DONE", "exit_code": 0}, "skips": 1, "deviations": 2,
            "disposition": "cleaned"}
        expected.update(changed)
        return expected

    def finish_clean(self, store=None):
        store = store or self.store
        store.clean_stage()
        store.clean_work()
        self.register(**dict(getattr(self, "row", {}), cleaned="2026-01-02T00:00:00Z"))
        store.clean_finish()

    def intact(self, record):
        """Nothing of the run was removed and it is still usable."""
        self.assertIsNone(self.store.clean_pending())
        self.assertEqual(self.store.show(), record)
        self.assertEqual((self.run / "task.md").read_text(), F.TASK_TEXT + " ")
        self.assertTrue((self.state / "runs" / self.store.id / "out" / "manifest.json").is_file())
        self.assertTrue(self.store.saved_copy())

    def test_paths_are_standard_and_import_does_not_create_state(self):
        self.assertEqual(self.store.root, str(self.state))
        self.assertFalse(self.state.exists())
        with mock.patch.dict(os.environ, QARGI_STATE="", QARGI_HOME=str(self.root / "home")):
            self.assertEqual(A.Store(self.run).root, str(self.root / "home/state"))
        self.assertFalse(self.state.exists())

    def test_historical_directory_rejects_links_foreign_owner_and_files(self):
        target = self.root / "historical"
        target.mkdir(mode=0o755)
        target.chmod(0o755)
        with mock.patch.object(A.os, "geteuid", return_value=os.geteuid() + 1):
            with self.assertRaisesRegex(A.Refuse, "lead-owned"):
                A.directory(str(target), tighten=True)
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)
        link = self.root / "link"
        link.symlink_to(target)
        with self.assertRaises(A.Refuse):
            A.directory(str(link), tighten=True)
        target.rmdir()
        target.write_text("plain file")
        with self.assertRaises(OSError):
            A.directory(str(target), tighten=True)

    def test_zombie_only_group_is_unknown_until_reaped(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
        try:
            # waitid observes exit but deliberately leaves the child unreaped.
            deadline = time.monotonic() + 5
            while not os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.01)
            with self.assertRaisesRegex(A.Refuse, 'quiescence unknown'):
                A.group_alive(child.pid)
            self.assertEqual(R.group_left(child.pid), [child.pid])
        finally:
            child.wait(timeout=5)
        self.assertFalse(A.group_alive(child.pid))
        self.assertEqual(R.group_left(child.pid), [])

    def test_real_fork_after_enumeration_never_proves_group_gone(self):
        for probe in (A.group_alive, R.group_left):
            with self.subTest(probe=probe.__name__), ForkAfterEnumeration() as group:
                original = os.listdir
                def enumerate_then_fork(path):
                    names = original(path)
                    if path == '/proc':
                        self.assertIn(str(group.pgid), names)
                        group.fork_and_exit()
                        self.assertNotIn(str(group.child), names)
                    return names
                with mock.patch.object(os, 'listdir', side_effect=enumerate_then_fork):
                    if probe is A.group_alive:
                        with self.assertRaisesRegex(A.Refuse, 'quiescence unknown'):
                            probe(group.pgid)
                    else:
                        self.assertEqual(probe(group.pgid), [group.pgid])
                self.assertEqual(A.process(group.child)['pgid'], group.pgid)
                self.assertTrue(A.group_alive(group.pgid))
            self.assertFalse(A.group_alive(group.pgid))

    def test_unknown_group_probe_escalates_and_never_reports_stopped(self):
        proc = mock.Mock(pid=12345)
        with mock.patch.object(R, 'group_left', side_effect=PermissionError('unknown')), \
                mock.patch.object(R.os, 'killpg') as kill:
            with self.assertRaises(PermissionError):
                R.kill_group(proc, grace=0, kill_watch=0)
        self.assertEqual([c.args[1] for c in kill.call_args_list], [R.signal.SIGTERM, R.signal.SIGKILL])
        with mock.patch.object(R.os, 'listdir', return_value=[]), \
                mock.patch.object(R.os, 'killpg', side_effect=PermissionError('unknown')):
            with self.assertRaises(PermissionError):
                R.group_left(proc.pid)
            with self.assertRaises(A.Refuse):
                A.group_alive(proc.pid)
        self.assertNotIn('was stopped', R.stopped_text(1))

    def test_history_limit_creates_no_snapshot(self):
        with self.locked():
            self.prepare()
            self.write(self.saved(1) / "output", b"C1")
            self.store.verified(b"R1")
            before = {p.name: p.read_bytes() for p in Path(self.store.path).iterdir() if p.is_file()}
            with mock.patch.object(A, "MAX_VERIFICATIONS", 0):
                with self.assertRaisesRegex(A.Refuse, "history limit"):
                    self.store.verified(b"R2")
                self.store.verified(b"R1")
            self.assertEqual(before, {p.name: p.read_bytes() for p in Path(self.store.path).iterdir() if p.is_file()})

    def test_unowned_or_replaced_save_staging_refuses_deletion(self):
        with self.locked():
            self.prepare()
            stage = Path(self.store.path) / "save.stage"
            stage.mkdir(mode=0o700)
            with self.assertRaisesRegex(A.Refuse, "unowned save staging"):
                self.store.reconcile()
            self.assertTrue(stage.exists())
            stage.rmdir()
            self.store.stage_product()
            stage.rename(stage.with_name("kept-stage"))
            stage.mkdir(mode=0o700)
            with self.assertRaisesRegex(A.Refuse, "ownership mismatch"):
                self.store.recover_stage()
            self.assertTrue(stage.exists())

    def test_cleanup_refuses_unowned_or_replaced_tombstones(self):
        with self.locked():
            self.prepare()
            tomb = Path(self.store.path + ".clean")
            tomb.mkdir(mode=0o700)
            with self.assertRaisesRegex(A.Refuse, "unowned cleanup"):
                self.store.clean_begin(discard=True)
            self.assertTrue(tomb.exists())
            tomb.rmdir()
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            tomb.rename(tomb.with_name("kept-tombstone"))
            tomb.mkdir(mode=0o700)
            self.register(cleaned="2026-01-01T00:00:00Z")
            with self.assertRaisesRegex(A.Refuse, "ownership mismatch"):
                self.store.clean_finish()
            self.assertTrue(tomb.exists())

    def test_cleanup_ownership_refuses_links_permissions_and_missing_evidence(self):
        with self.locked():
            self.prepare()
            (self.run / 'evidence').write_text('keep')
            self.run.chmod(0o755)
            with self.assertRaisesRegex(A.Refuse, 'private permissions'):
                self.store.clean_begin(discard=True)
            self.run.chmod(0o700)
            kept = self.run.with_name('kept')
            self.run.rename(kept)
            self.run.symlink_to(kept, target_is_directory=True)
            with self.assertRaisesRegex(A.Refuse, 'without symlinks'):
                self.store.clean_begin(discard=True)
            self.run.unlink()
            kept.rename(self.run)
            (Path(self.store.path) / 'work.json').unlink()
            with self.assertRaisesRegex(A.Refuse, 'ownership unavailable'):
                self.store.clean_begin(discard=True)
            self.assertEqual((self.run / 'evidence').read_text(), 'keep')
            self.assertIsNone(self.store.clean_pending())

    def test_cleanup_keeps_incomplete_one_filesystem_tombstone(self):
        with self.locked():
            self.prepare()
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            with mock.patch.object(A.subprocess, 'run') as remove:
                with self.assertRaisesRegex(A.Refuse, 'retained mounted filesystem'):
                    self.store.clean_work()
            argv = remove.call_args.args[0]
            self.assertIn('--one-file-system', argv)
            self.assertNotIn(7, remove.call_args.kwargs['pass_fds'])
            self.assertTrue(remove.call_args.kwargs['close_fds'])
            row = self.store.clean_pending()
            self.assertEqual(row['work']['run']['phase'], 'staged')
            tomb = Path(self.store._work_tomb(row['work']['run'], row['identity']))
            tomb.rename(tomb.with_name(tomb.name + '.kept'))
            tomb.mkdir(mode=0o700)
            (tomb / 'evidence').write_text('replacement')
            with self.assertRaisesRegex(A.Refuse, 'tombstone ownership mismatch'):
                self.store.clean_work()
            self.assertEqual((tomb / 'evidence').read_text(), 'replacement')

    def test_cleanup_reports_replacement_created_between_work_and_finish(self):
        with self.locked():
            self.prepare()
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            self.store.clean_work()
            decoy = self.root / 'decoy'
            decoy.mkdir()
            (decoy / 'keep').write_text('untouched')
            self.run.symlink_to(decoy, target_is_directory=True)
            self.register(cleaned='2026-01-01T00:00:00Z')
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                self.store.clean_finish()
            self.assertIn('replacement preserved', stderr.getvalue())
            self.assertTrue(self.run.is_symlink())
            self.assertEqual((decoy / 'keep').read_text(), 'untouched')

    def test_cleanup_missing_original_run_with_internal_tmp(self):
        tmp = self.run / 'tmp'
        with self.locked():
            self.store.init(b'lead refs\n', epoch=10, base='feature/example', base_sha='a' * 40,
                            tmp=self.store.make_tmp())
            self.register(tmpdir=str(tmp))
            shutil.rmtree(self.run)
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            self.register(tmpdir=str(tmp), cleaned='2026-01-01T00:00:00Z')
            self.store.clean_finish()
            self.assertIsNone(self.store.clean_pending())

    def init_with(self, evidence):
        return self.store.init(b'lead refs\n', epoch=10, base='feature/example', base_sha='a' * 40, tmp=evidence)

    def test_tmp_allocation_checks_the_registry_again_and_allows_shared_parents(self):
        other = self.root / "qargi.Other1"
        clone = other / "clone"
        clone.mkdir(parents=True)
        tmp = self.root / "qargi-run.Other2"
        tmp.mkdir()
        row = dict(run=str(other), tmpdir=str(tmp), closed="2026-01-01T00:00:00Z", lifecycle=1)
        parent_alias = self.root / "parent-alias"
        parent_alias.symlink_to(other.parent)
        A.check_allocation(str(self.root), str(clone))
        self.register(**row)
        for parent in (clone, tmp, self.run):
            with self.subTest(parent=parent), mock.patch.dict(os.environ, QARGI_RUN_TMP=str(parent)):
                with self.assertRaisesRegex(A.Refuse, "QARGI_RUN_TMP"):
                    self.store.make_tmp(str(parent))
                self.assertEqual(list(parent.iterdir()), [])
        nested = clone / "qargi.Nested"
        nested.mkdir()
        with self.assertRaisesRegex(A.Refuse, "unsafe --scratch"):
            A.Store(nested).make_tmp()
        self.assertFalse((nested / "tmp").exists())
        with mock.patch.dict(os.environ, QARGI_RUN_TMP=str(self.root)):
            evidence = self.store.make_tmp(str(self.root))
            self.assertTrue(self.store.drop_tmp(evidence))
        # Lifecycle cleanup must preserve both the generated ID and the resolved RUN.
        shutil.rmtree(other)
        with mock.patch.dict(os.environ, QARGI_RUN_TMP=str(tmp)):
            with self.assertRaisesRegex(A.Refuse, "unsafe QARGI_RUN_TMP"):
                self.store.make_tmp(str(tmp))
            with (self.state / "local-runs.jsonl").open("ab") as stream:
                stream.write(A.encode(dict(row, run=str(parent_alias / other.name), cleaned="2026-01-02T00:00:00Z")))
            evidence = self.store.make_tmp(str(tmp))
            self.assertEqual(Path(evidence["path"]).parent, tmp)
            self.assertTrue(self.store.drop_tmp(evidence))

    def removed_run_alias(self):
        other = self.root / "qargi.Other1"
        other.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(other)
        tmp = self.root / "qargi-run.Other2"
        tmp.mkdir()
        row = dict(run=str(other), tmpdir=str(tmp), closed="2026-01-01T00:00:00Z")
        other.rmdir()
        return tmp, row, dict(row, run=str(alias), cleaned="2026-01-02T00:00:00Z")

    def test_tmp_allocation_refuses_legacy_alias_cleanup_of_lifecycle_run(self):
        tmp, row, cleaned = self.removed_run_alias()
        registry = self.state / "local-runs.jsonl"
        data = A.encode(dict(row, lifecycle=1)) + A.encode(cleaned)
        self.write(registry, data)
        with mock.patch.dict(os.environ, QARGI_RUN_TMP=str(tmp)):
            with self.assertRaisesRegex(A.Refuse, "run registry"):
                self.store.make_tmp(str(tmp))
        self.assertEqual(list(tmp.iterdir()), [])
        self.assertEqual(list(self.run.iterdir()), [])
        self.assertEqual(registry.read_bytes(), data)

    def test_tmp_allocation_allows_legacy_alias_cleanup_after_run_removal(self):
        # Legacy rows identify RUN by resolved path alone.
        tmp, row, cleaned = self.removed_run_alias()
        registry = self.state / "local-runs.jsonl"
        self.write(registry, A.encode(row))
        with mock.patch.dict(os.environ, QARGI_RUN_TMP=str(tmp)):
            with self.assertRaisesRegex(A.Refuse, "unsafe QARGI_RUN_TMP"):
                self.store.make_tmp(str(tmp))
            with registry.open("ab") as stream:
                stream.write(A.encode(cleaned))
            evidence = self.store.make_tmp(str(tmp))
            self.assertEqual(Path(evidence["path"]).parent, tmp)
            self.assertTrue(self.store.drop_tmp(evidence))

    def allocation_cli(self):
        # Give the allocation subprocess the same fixture boundary. Importing
        # the test helper starts a new hermetic environment, so restore ours.
        code = """
import os, runpy, sys
from pathlib import Path
from unittest import mock
_, tests, root, *sys.argv = sys.argv
sys.path.insert(0, tests)
with mock.patch.dict(os.environ):
    from test_member_sandbox import allocation_locks
with allocation_locks(Path(root)):
    runpy.run_path(sys.argv[0], run_name="__main__")
"""
        return [sys.executable, "-I", "-c", code, str(ROOT / "tests"), str(self.root), A.__file__]

    def test_tmp_preflight_before_the_first_run(self):
        def check(parent, scratch=self.root):
            return subprocess.run(self.allocation_cli() + ["check-tmp", str(scratch)],
                                  input=A.encode(parent), capture_output=True, timeout=10)

        for parent in (None, str(self.root), "/dev/shm"):  # hermetic: allow tmp (read-only default check)
            if parent is None or os.path.isdir(parent):
                result = check(parent)
                self.assertEqual(result.returncode, 0, result.stderr)
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            R.sandbox._directory_lock(fd, fcntl.F_OFD_SETLK, fcntl.F_RDLCK)
            result = check(None)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"locked directory", result.stderr)
        finally:
            os.close(fd)
        for scratch, place, option in ((self.root, "/", b"unsafe QARGI_RUN_TMP"),
                                       ("/", None, b"unsafe --scratch"),
                                       ("/", str(self.root), b"unsafe --scratch"),
                                       ("/", "/", b"unsafe --scratch")):
            result = check(place, scratch)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(option, result.stderr)
        self.assertFalse(self.state.exists())

    def test_tmp_policy_is_only_for_new_allocations(self):
        with mock.patch.dict(os.environ, QARGI_RUN_TMP=str(self.root)):
            evidence = self.store.make_tmp(str(self.root))
            with mock.patch.object(R.sandbox, "allocation_roots", return_value=[]):
                for place in (str(self.root), None):
                    with self.assertRaisesRegex(A.Refuse, "outside permanent"):
                        self.store.make_tmp(place)
                self.assertTrue(self.store.drop_tmp(evidence))

    def test_make_tmp_reads_the_identity_and_stamps_the_token_in_the_step_that_makes_tmp(self):
        shm = self.root / 'shm'
        shm.mkdir()
        with mock.patch.dict(os.environ, QARGI_RUN_TMP=str(shm)):
            ev = self.store.make_tmp(str(shm))
            tmp = Path(ev['path'])
            self.assertEqual(tmp.parent, shm)
            self.assertRegex(tmp.name, r'^qargi-run\.[A-Za-z0-9]{6}$')
            st, pst = tmp.stat(), shm.stat()
            self.assertEqual((ev['inode'], ev['parent']), ([st.st_dev, st.st_ino], [pst.st_dev, pst.st_ino]))
            self.assertEqual(stat.S_IMODE(st.st_mode), 0o700)
            self.assertEqual((tmp / A.TMP_TOKEN).read_text(), ev['generation'] + '\n')
            self.assertEqual(os.listdir(tmp), [A.TMP_TOKEN])
            with self.locked():
                self.init_with(ev)
            work = json.loads((Path(self.store.path) / 'work.json').read_text())
            self.assertEqual(set(ev), {'path', 'inode', 'parent', 'generation'})
            fd = os.open(tmp, os.O_RDONLY | os.O_DIRECTORY)
            self.addCleanup(os.close, fd)
            self.assertEqual(work['tmp'], dict(ev, fs=A.fs_identity(fd)))   # the evidence, and the file system identity init read itself
            # a place prepare does not make TMP in is refused before anything is made there
            other = self.root / 'other'
            other.mkdir()
            with self.assertRaisesRegex(A.Refuse, 'outside prepare locations'):
                self.store.make_tmp(str(other))
            self.assertEqual(list(other.iterdir()), [])
        # RUN/tmp, the TMP on disk in the run
        disk = self.root / 'qargi.Def456'
        disk.mkdir(mode=0o700)
        ev = A.Store(disk).make_tmp()
        self.assertEqual(ev['path'], str(disk / 'tmp'))
        self.assertEqual(stat.S_IMODE(os.stat(ev['path']).st_mode), 0o700)

    def test_init_refuses_a_tmp_that_took_the_place_of_the_one_make_tmp_made(self):
        """A lead-owned mode-700 directory put at TMP's path between make_tmp and init (while prepare clones) is refused, never adopted
        with an identity and a token of its own; the lifecycle state is not made, and the replacement is left as it is."""
        tmp = self.run / 'tmp'
        away = self.run / 'tmp.away'
        swaps = {
            'another directory': lambda ev: (tmp.rename(away), tmp.mkdir(mode=0o700)),
            'another directory with a copy of the token': lambda ev: (
                tmp.rename(away), tmp.mkdir(mode=0o700), shutil.copy2(away / A.TMP_TOKEN, tmp / A.TMP_TOKEN)),
            'a link to the prepared directory': lambda ev: (tmp.rename(away), tmp.symlink_to(away, target_is_directory=True)),
            'nothing': lambda ev: tmp.rename(away),
            'a rewritten token': lambda ev: (tmp / A.TMP_TOKEN).write_text('0' * 32 + '\n'),
        }
        for label, swap in swaps.items():
            with self.subTest(swap=label):
                ev = self.store.make_tmp()
                swap(ev)
                with self.locked():
                    with self.assertRaises(A.TmpReplaced):
                        self.init_with(ev)
                self.assertFalse(os.path.lexists(self.store.path))     # nothing recorded
                self.assertFalse(self.store.drop_tmp(ev))               # and what is at TMP now is not removed as prepare's
                self.assertEqual(os.path.lexists(tmp), label != 'nothing')
                if tmp.is_symlink():
                    tmp.unlink()
                elif tmp.exists():
                    shutil.rmtree(tmp)
                if away.exists():
                    shutil.rmtree(away)
        # the directory make_tmp made, unchanged, is recorded; drop_tmp removes it while it is that directory
        ev = self.store.make_tmp()
        self.assertTrue(self.store.drop_tmp(ev))
        self.assertFalse(tmp.exists())
        ev = self.store.make_tmp()
        with self.locked():
            self.init_with(ev)
        # the earlier interface, a path adopted as found, is gone
        with self.assertRaises(TypeError):
            self.store.init(b'x', epoch=1, base='main', base_sha='a' * 40, tmpdir=str(tmp))

    def test_cli_init_exits_3_for_a_replaced_tmp(self):
        env = dict(os.environ)
        cli = [sys.executable, '-I', str(ROOT / 'lib/attempts.py')]
        made = subprocess.run(self.allocation_cli() + ['make-tmp', str(self.run)], input='{"parent":null}', capture_output=True, text=True,
                              env=env, timeout=30)
        self.assertEqual(made.returncode, 0, made.stderr)
        ev = json.loads(made.stdout)
        tmp = Path(ev['path'])
        tmp.rename(self.run / 'tmp.away')
        tmp.mkdir(mode=0o700)
        req = json.dumps(dict(refs='lead refs\n', epoch=10, base='main', base_sha='a' * 40, tmp=ev, request=None))
        with self.locked():
            init = subprocess.run(cli + ['init', str(self.run)], input=req, capture_output=True, text=True, env=env, timeout=30,
                                  pass_fds=(7,))
        self.assertEqual(init.returncode, 3, init.stderr)
        self.assertIn('was replaced by another directory since prepare made it', init.stderr)
        self.assertFalse(os.path.lexists(self.store.path))
        dropped = subprocess.run(cli + ['tmp-drop', str(self.run)], input=json.dumps(ev), capture_output=True, text=True,
                                 env=env, timeout=30)
        self.assertEqual((dropped.returncode, dropped.stdout.strip()), (0, 'false'))
        self.assertTrue(tmp.is_dir())

    def test_a_run_is_cleaned_when_jq_kept_the_numbers_of_the_evidence_as_doubles(self):
        """prepare hands make-tmp's evidence to init through jq, and a jq before 1.7 (or one built without decNumber) prints an integer above
        2^53 as another one: nothing in the record may come from such a number, or the first clean refuses a directory nobody touched."""
        def jq(*args):
            made = subprocess.run(['jq', '-nc', *args], capture_output=True, text=True, timeout=30, check=True).stdout
            return subprocess.run(['jq', '-c', 'walk(if type == "number" then . + 0 else . end)'], input=made, capture_output=True,
                                  text=True, timeout=30, check=True).stdout
        self.assertNotEqual(jq('--argjson', 'n', '1797925849084839910', '$n').strip(), '1797925849084839910')   # it does round
        cli = [sys.executable, '-I', str(ROOT / 'lib/attempts.py')]
        made = subprocess.run(cli + ['make-tmp', str(self.run)], input='{"parent":null}', capture_output=True, text=True, timeout=30)
        self.assertEqual(made.returncode, 0, made.stderr)
        self.write(self.run / 'refs.before', b'lead refs\n')
        req = jq('--rawfile', 'refs', str(self.run / 'refs.before'), '--argjson', 'epoch', '10', '--arg', 'base', 'main', '--arg', 'base_sha',
                 'a' * 40, '--argjson', 'tmp', made.stdout, '--argjson', 'request', 'null', '--argjson', 'sd', 'null', '--argjson', 'cks', 'null',
                 '{refs:$refs,epoch:$epoch,base:$base,base_sha:$base_sha,tmp:$tmp,request:$request,skills_digest:$sd,checkout_skills:$cks}')
        with self.locked():
            init = subprocess.run(cli + ['init', str(self.run)], input=req, capture_output=True, text=True, timeout=30, pass_fds=(7,))
            self.assertEqual(init.returncode, 0, init.stderr)
            self.register(tmpdir=str(self.run / 'tmp'))
            self.store.clean_check(discard=True)
            self.store.clean_begin(discard=True)

    def test_cleanup_failed_rm_keeps_owned_tombstone_for_retry(self):
        with self.locked():
            self.prepare()
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            with mock.patch.object(A.subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'rm')) as remove:
                with self.assertRaises(subprocess.CalledProcessError):
                    self.store.clean_work()
            self.assertIn('--one-file-system', remove.call_args.args[0])
            row = self.store.clean_pending()
            self.assertEqual(row['work']['run']['phase'], 'staged')
            tomb = Path(self.store._work_tomb(row['work']['run'], row['identity']))
            self.assertTrue(tomb.is_dir())
            self.store.clean_work()
            self.assertFalse(tomb.exists())

    def test_init_and_retry_preserve_prepared_authority(self):
        with self.locked():
            initial = self.prepare()
            self.assertEqual(self.store.show(), initial)
            self.assertEqual(self.store.gate()["phase"], "strict")
            self.saved(1)
            self.store.verified(b"verified refs\n")
            self.assertEqual(self.store.gate()["phase"], "after-verify")
            self.assertEqual(self.store.gate()["sha256"], A.digest(b"verified refs\n"))
            self.assertEqual(self.store.saved_copy(), str(self.state / "runs" / self.store.id))
            pending = self.store.gate_pending(b"gate refs\n", epoch=20)
            result = self.store.begin(pending, b"gate refs\n")
            self.assertEqual(result["current"], 2)
            self.assertEqual(result["prepared"], initial["prepared"])
            self.assertEqual(result["attempts"][-1]["gate"], "strict")
            self.assertIsNone(result["attempts"][-1]["verified"])
            self.assertEqual(result["attempts"][0]["saved"], ["a1.saved.1"])
            self.assertEqual((Path(self.store.path) / "a1.saved.1/output").read_bytes(), b"kept output\n")
            with self.assertRaises(A.Refuse):
                self.store.saved_copy()
            self.store.end("not-started")
            self.assertEqual(self.store.gate()["phase"], "strict")
            self.saved(2)
            self.store.verified(b"second verified refs")
            self.assertEqual(self.store.show()["current"], 2)
            for path in Path(self.store.path).iterdir():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)
            (Path(self.store.path) / "a1.saved.1/attempt").unlink()
            with self.assertRaises(FileNotFoundError):
                self.store.show()

    def test_first_dispatch_attaches_and_plan_is_state_and_owner_bound(self):
        with self.locked():
            self.prepare()
            pending = self.store.gate_pending(b"accepted", epoch=20)
            for field, value in (("owner", {"pid": os.getpid(), "token": "0"}),
                                 ("state_sha256", "0" * 64), ("refs_sha256", "0" * 64)):
                bad = copy.deepcopy(pending)
                bad[field] = value
                with self.subTest(field=field), self.assertRaises(A.Refuse):
                    self.store.begin(bad, b"accepted")
            before = self.record.read_bytes()
            with self.assertRaises(A.Refuse):
                self.store.begin(pending, b"changed")
            self.assertEqual(self.record.read_bytes(), before)
            self.assertEqual(self.store.begin(pending, b"accepted")["current"], 1)
            with self.assertRaises(A.Refuse):
                self.store.begin(pending, b"accepted")
            self.store.end("not-started")
            next_plan = self.store.gate_pending(b"retry", epoch=30)
            self.assertEqual(self.store.begin(next_plan, b"retry")["current"], 2)

    def test_registry_marker_alone_decides_legacy_or_missing_authority(self):
        with self.locked():
            self.prepare()
            row = {"run": str(self.run)}
            self.write(self.state / "local-runs.jsonl", A.encode(row))
            with self.assertRaises(A.Legacy):
                self.store.show()
            for marker in (True, 2, None, "1"):
                self.register(lifecycle=marker)
                with self.subTest(marker=marker), self.assertRaises(A.Refuse):
                    self.store.show()
            self.register()
            self.record.unlink()
            with self.assertRaises(FileNotFoundError):
                self.store.show()
            self.write(self.run / "verified", b"forged")
            self.write(self.run / "refs.before", b"forged")
            self.saved(1)
            with self.assertRaises(FileNotFoundError):
                self.store.show()

    def test_active_authority_refuses_false_or_null_closure_markers(self):
        for key in ("closed", "cleaned"):
            for value in (False, None):
                self.register(**{key: value})
                with self.subTest(key=key, value=value), self.assertRaisesRegex(A.Refuse, "closed or cleaned"):
                    self.store.authority(active=True)

    def test_legacy_recovery_refuses_every_private_lifecycle_remnant(self):
        with self.locked():
            self.write(self.state / 'local-runs.jsonl', A.encode({'run': str(self.run)}))
            self.assertTrue(self.store.legacy_check())
            remnants = (Path(self.store.path), Path(self.store.path + '.clean'),
                        Path(self.store.area) / self.store.clean_name,
                        self.state / 'runs' / ('.clean.' + self.store.id),
                        self.state / 'runs' / self.store.id / 'attempt')
            for path in remnants:
                with self.subTest(path=path):
                    self.write(path, b'retained lifecycle evidence')
                    with self.assertRaisesRegex(A.Refuse, 'ownership unavailable'):
                        self.store.legacy_check()
                    self.assertEqual(path.read_bytes(), b'retained lifecycle evidence')
                    path.unlink()
            saved_record = self.state / 'runs' / self.store.id / 'record.json'
            self.write(saved_record, A.encode({'run': str(self.run), 'lifecycle': 1}))
            with self.assertRaisesRegex(A.Refuse, 'ownership unavailable'):
                self.store.legacy_check()
            saved_record.unlink()
            self.assertTrue(self.store.legacy_check())

    def test_schema_paths_hashes_and_bounds_fail_closed(self):
        with self.locked():
            original = self.prepare()
            variants = []
            for key, val in (("schema", 2), ("schema", True), ("current", 0), ("current", True), ("run", "/other/qargi.Abc123")):
                v = copy.deepcopy(original)
                v[key] = val
                variants.append(v)
            for key, val in (("base_sha", "bad"), ("epoch", -1), ("refs", "../outside"), ("refs_sha256", "0" * 64)):
                v = copy.deepcopy(original)
                v["prepared"][key] = val
                variants.append(v)
            for key in original:
                v = copy.deepcopy(original)
                del v[key]
                variants.append(v)
            v = copy.deepcopy(original)
            v["attempts"][0]["saved"] = "../../outside"
            variants.append(v)
            v = copy.deepcopy(original)
            v["attempts"] *= A.MAX_ATTEMPTS + 1
            v["current"] = A.MAX_ATTEMPTS + 1
            variants.append(v)
            for v in variants:
                self.write(self.record, A.encode(v))
                with self.subTest(record=v), self.assertRaises(A.Refuse):
                    self.store.show()
            for raw in (b'{"schema":1,"schema":1}', b"[" * 2000,
                        b" " * (A.MAX_RECORD + 1), b'{"schema":NaN}'):
                self.write(self.record, raw)
                with self.subTest(raw=raw[:30]), self.assertRaises(A.Refuse):
                    self.store.show()
            self.write(self.record, A.encode(original))
            self.write(Path(self.store.path) / "prepared.refs", b"forged")
            with self.assertRaisesRegex(A.Refuse, "hash mismatch"):
                self.store.show()
            self.write(Path(self.store.path) / "prepared.refs", b"x" * (A.MAX_REFS + 1))
            with self.assertRaisesRegex(A.Refuse, "bounded"):
                self.store.show()

    def test_wrong_ids_noncanonical_and_symlink_paths_are_refused(self):
        for run in ("relative/qargi.Abc123", str(self.root / "qargi.12345"),
                    str(self.root / "qargi.abc/../qargi.Abc123"), str(self.root / "qargi.ab$cde")):
            with self.subTest(run=run), self.assertRaises(A.Refuse):
                A.Store(run)
        with self.locked():
            self.prepare()
            outside = self.root / "outside"
            self.write(outside, b"unchanged")
            self.record.unlink()
            self.record.symlink_to(outside)
            with self.assertRaises(OSError):
                self.store.show()
            self.assertEqual(outside.read_bytes(), b"unchanged")
        self.state.rename(self.root / "actual-state")
        self.state.symlink_to(self.root / "actual-state")
        with self.assertRaises(A.Refuse):
            A.Store(self.run)

    def test_private_modes_and_hardlinks_are_required(self):
        with self.locked():
            self.prepare()
            for path, mode in ((self.record, 0o644), (Path(self.store.path), 0o755)):
                old = stat.S_IMODE(path.stat().st_mode)
                path.chmod(mode)
                with self.assertRaises(A.Refuse):
                    self.store.show()
                path.chmod(old)
            os.link(self.record, self.root / "linked")
            with self.assertRaises(A.Refuse):
                self.store.show()

    def test_lock_symlinks_and_fifos_cannot_redirect_or_block_shell(self):
        fd = self.store.open_lock()
        os.close(fd)
        lock = Path(self.store.lock_path)
        outside = self.root / "outside-lock"
        self.write(outside, b"keep")
        lock.unlink()
        lock.symlink_to(outside)
        r = self.shell('lc_lock "$1"', self.run)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(outside.read_bytes(), b"keep")
        lock.unlink()
        os.mkfifo(lock, 0o600)
        r = self.shell('lc_lock "$1"', self.run)
        self.assertNotEqual(r.returncode, 0)

    def test_init_collision_and_atomic_rename_failure_keep_prior_state(self):
        with self.locked():
            self.prepare()
            before = self.record.read_bytes()
            (self.state / "local-runs.jsonl").unlink()
            with self.assertRaises(FileExistsError):
                self.store.init(b"other", epoch=20, base="main", base_sha="b" * 40)
            self.assertEqual(self.record.read_bytes(), before)
            self.register()
            self.saved(1)
            before = self.record.read_bytes()
            with mock.patch.object(A.os, "replace", side_effect=OSError("rename failed")):
                with self.assertRaises(OSError):
                    self.store.verified(b"new snapshot")
            self.assertEqual(self.record.read_bytes(), before)
            self.assertEqual(list(Path(self.store.path).glob(".write.*")), [])

    def test_initial_atomic_failure_cleans_state_directory(self):
        with self.locked():
            with mock.patch.object(A.os, "replace", side_effect=OSError("rename failed")):
                with self.assertRaises(OSError):
                    self.store.init(b"refs", epoch=10, base="main", base_sha="a" * 40)
            self.assertFalse(Path(self.store.path).exists())
            self.prepare()

    def test_reconcile_is_idempotent_when_unchanged(self):
        with self.locked():
            self.prepare()
            first = self.store.reconcile()
            before = self.record.read_bytes()
            self.assertEqual(self.store.reconcile(), first)
            self.assertEqual(self.record.read_bytes(), before)

    def test_broken_stderr_does_not_undo_committed_replacement(self):
        with self.locked():
            self.prepare()
            pending = self.store.gate_pending(b"gate", epoch=20)
            fsync = A.os.fsync
            def fail_directory(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    raise OSError("directory fsync")
                fsync(fd)
            err = mock.Mock()
            err.write.side_effect = BrokenPipeError("closed")
            with mock.patch.object(A.os, "fsync", side_effect=fail_directory), mock.patch("sys.stderr", err):
                self.store.begin(pending, b"gate")
            self.assertIsNotNone(self.store.show()["attempts"][0]["dispatch"])

    def test_saved_marker_links_wrong_numbers_and_new_schema_gaps_refuse(self):
        with self.locked():
            self.prepare()
            saved = self.saved(2)
            with self.assertRaises(A.Refuse):
                self.store.verified(b"refs")
            with self.assertRaises(A.Refuse):
                self.store.reconcile()
            record = self.store.show()
            self.write(saved / "attempt", A.Store._marker(record, 1, record["attempts"][0]["save_nonce"]))
            outside = self.root / "outside-marker"
            self.write(outside, b"1\n")
            (saved / "attempt").unlink()
            (saved / "attempt").symlink_to(outside)
            with self.assertRaises(OSError):
                self.store.verified(b"refs")
            (saved / "attempt").unlink()
            self.write(saved / "attempt", A.Store._marker(record, 1, record["attempts"][0]["save_nonce"]))
            self.store.begin(self.store.gate_pending(b"accepted", epoch=20), b"accepted")
            record = self.store.show()
            for key in record["attempts"][0]["dispatch"]:
                v = copy.deepcopy(record)
                del v["attempts"][0]["dispatch"][key]
                self.write(self.record, A.encode(v))
                with self.subTest(key=key), self.assertRaises(A.Refuse):
                    self.store.show()
            self.write(self.record, A.encode(record))

    def test_missing_and_ambiguous_registry_and_closed_refuse(self):
        with self.locked():
            self.prepare()
            for raw in (b"invalid qargi.Abc123\n", b" " * (A.MAX_REGISTRY + 1),
                        A.encode(dict(run="/other/qargi.Abc123", lifecycle=1))):
                self.write(self.state / "local-runs.jsonl", raw)
                with self.assertRaises(A.Refuse):
                    self.store.show()
            for key in ("closed", "cleaned"):
                self.register(**{key: "2026-01-01T00:00:00Z"})
                with self.assertRaises(A.Refuse):
                    self.store.gate_pending(b"refs", epoch=20)

    def test_failure_before_commit_leaves_no_new_authority(self):
        with self.locked():
            self.prepare()
            self.store.begin(self.store.gate_pending(b"first", epoch=20), b"first")
            self.store.end("not-started")
            pending = self.store.gate_pending(b"gate", epoch=21)
            before = self.record.read_bytes()
            atomic = A.atomic
            def fail_record(fd, name, data):
                if name == "state.json":
                    raise OSError("record write failed")
                atomic(fd, name, data)
            with mock.patch.object(A, "atomic", side_effect=fail_record):
                with self.assertRaises(OSError):
                    self.store.begin(pending, b"gate")
            self.assertEqual(self.record.read_bytes(), before)
            result = self.store.begin(self.store.gate_pending(b"different", epoch=22), b"different")
            self.assertEqual(result["current"], 2)

    def test_interrupted_begin_and_retain_reconcile_without_overwrite(self):
        with self.locked():
            self.prepare()
            self.saved(1)
            with mock.patch.object(self.store, "_commit", side_effect=OSError("verify failed")):
                with self.assertRaises(OSError):
                    self.store.verified(b"verified")
            pending = self.store.gate_pending(b"gate", epoch=20)
            with mock.patch.object(self.store, "_retain", side_effect=OSError("preflight")):
                with self.assertRaises(OSError):
                    self.store.begin(pending, b"gate")
            self.assertIsNone(self.store.show()["attempts"][0]["dispatch"])
            with mock.patch.object(self.store, "_commit", side_effect=OSError("after rename")):
                with self.assertRaises(OSError):
                    self.store.reconcile()
            result = self.store.reconcile()
            self.assertEqual(result["attempts"][0]["saved"], ["a1.saved.1"])
            self.saved(1)
            self.store.verified(b"verified")
            self.store.verified(b"verified again")
            result = self.store.begin(self.store.gate_pending(b"gate", epoch=20), b"gate")
            self.assertEqual(result["attempts"][0]["saved"], ["a1.saved.1", "a1.saved.2"])
            self.assertEqual(result["attempts"][0]["history"][0]["sha256"], A.digest(b"verified"))
            for name in result["attempts"][0]["saved"]:
                self.assertEqual((Path(self.store.path) / name / "output").read_bytes(), b"kept output\n")

    def test_leftover_marker_and_missing_registry_refused(self):
        with self.locked():
            path = self.state / "runs" / self.store.id
            self.write(path / "attempt", b"1\n")
            with self.assertRaises(A.Refuse):
                self.store.init(b"x", epoch=1, base="main", base_sha="a" * 40)
            shutil.rmtree(path)
            self.prepare()
            (self.state / "local-runs.jsonl").unlink()
            with self.assertRaisesRegex(A.Refuse, "registry file is missing"):
                self.store.drop()

    def test_fsync_after_replace_is_committed(self):
        with self.locked():
            self.prepare()
            pending = self.store.gate_pending(b"gate", epoch=20)
            fsync = A.os.fsync
            def fail_directory(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    raise OSError("directory fsync")
                fsync(fd)
            with mock.patch.object(A.os, "fsync", side_effect=fail_directory), mock.patch("sys.stderr", new_callable=__import__("io").StringIO) as err:
                self.store.begin(pending, b"gate")
            self.assertIn("warning:", err.getvalue())
            self.assertIsNotNone(self.store.show()["attempts"][0]["dispatch"])
            self.store.end("not-started")

    def test_registry_historical_lock_and_unsafe_kinds(self):
        with self.locked():
            lock = self.state / "local-runs.jsonl.lock"
            lock.write_bytes(b"")
            lock.chmod(0o644)
            inode = lock.stat().st_ino
            self.prepare()
            self.assertEqual((lock.stat().st_ino, stat.S_IMODE(lock.stat().st_mode)), (inode, 0o600))
            os.link(lock, self.root / "hardlink")
            with self.assertRaises(A.Refuse):
                self.store.show()
            (self.root / "hardlink").unlink()
            with mock.patch.object(A.os, "geteuid", return_value=lock.stat().st_uid + 1):
                with self.assertRaises(A.Refuse):
                    self.store.registry()
            lock.unlink()
            lock.symlink_to(self.root / "hardlink")
            with self.assertRaises(OSError):
                self.store.registry()
            lock.unlink()
            os.mkfifo(lock)
            with self.assertRaises(A.Refuse):
                self.store.registry()

    def test_save_nonce_rejects_failed_replacement_and_wrong_markers(self):
        with self.locked():
            self.prepare()
            first = self.saved(1)
            self.write(first / "output", b"C1")
            self.store.verified(b"R1")
            marker = self.store.prepare_save()
            self.assertEqual((Path(self.store.path) / "a1.saved.1/output").read_bytes(), b"C1")
            self.write(first / "attempt", marker.encode())
            self.write(first / "output", b"C2")
            with mock.patch.object(self.store, "_commit", side_effect=OSError("verification failed")):
                with self.assertRaises(OSError):
                    self.store.verified(b"R2")
            with self.assertRaises(A.Refuse):
                self.store.saved_copy()
            parts = marker.split()
            for identity, nonce in (("f" * 32, parts[2]), (parts[0], "f" * 32)):
                self.write(first / "attempt", (identity + " 1 " + nonce + "\n").encode())
                with self.assertRaises(A.Refuse):
                    self.store.verified(b"R2")
                with self.assertRaises(A.Refuse):
                    self.store.saved_copy()
            self.write(first / "attempt", marker.encode())
            with mock.patch.object(A, "MAX_VERIFICATIONS", 0):
                with self.assertRaises(A.Refuse):
                    self.store.verified(b"R2")
            with self.assertRaises(A.Refuse):
                self.store.saved_copy()

    def test_failed_reverification_retains_c2_then_accepts_new_generation(self):
        with self.locked():
            self.prepare()
            current = self.saved(1)
            self.write(current / "output", b"C1")
            self.store.verified(b"R1")
            marker = self.store.prepare_save()
            self.write(current / "attempt", marker.encode())
            self.write(current / "output", b"C2")
            with mock.patch.object(self.store, "_commit", side_effect=OSError("failed")):
                with self.assertRaises(OSError):
                    self.store.verified(b"R2")
            state = self.store.reconcile()
            self.assertEqual(state["attempts"][0]["verified"]["sha256"], A.digest(b"R1"))
            self.assertEqual((Path(self.store.path) / "a1.saved.1/output").read_bytes(), b"C1")
            self.assertEqual((Path(self.store.path) / "a1.saved.2/output").read_bytes(), b"C2")
            with self.assertRaises((A.Refuse, FileNotFoundError)):
                self.store.saved_copy()
            marker = self.store.prepare_save()
            self.write(current / "attempt", marker.encode())
            self.write(current / "output", b"C2")
            self.store.verified(b"R2")
            self.assertEqual(Path(self.store.saved_copy()).joinpath("output").read_bytes(), b"C2")

    def test_malformed_superseded_and_surrogate_refuse(self):
        with self.locked():
            record = self.prepare()
            bad = copy.deepcopy(record)
            bad["prepared"]["base"] = "\ud800"
            self.write(self.record, A.encode(bad))
            with self.assertRaisesRegex(A.Refuse, "invalid prepared base"):
                self.store.show()
            bad = copy.deepcopy(record)
            bad["attempts"][0]["superseded_at"] = bad["prepared"]["at"]
            second = copy.deepcopy(bad["attempts"][0])
            second.update(n=2, superseded_at=None, baseline="a2.base." + second["baseline_sha256"] + ".refs")
            self.write(Path(self.store.path) / second["baseline"], b"lead refs\n")
            bad["attempts"].append(second)
            bad["current"] = 2
            self.write(self.record, A.encode(bad))
            with self.assertRaisesRegex(A.Refuse, "invalid superseded"):
                self.store.show()

    def test_begin_reserves_dispatch_headroom(self):
        with self.locked():
            self.prepare()
            pending = self.store.gate_pending(b"gate", epoch=20)
            before = self.record.read_bytes()
            with mock.patch.object(A, "MAX_RECORD", len(before) + 500):
                with self.assertRaisesRegex(A.Refuse, "headroom"):
                    self.store.begin(pending, b"gate")
            self.assertEqual(self.record.read_bytes(), before)

    def test_retention_and_drop_fsync_warnings_leave_recoverable_state(self):
        with self.locked():
            self.prepare()
            self.saved(1)
            fsync = A.os.fsync
            def fail_directory(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    raise OSError("directory fsync")
                fsync(fd)
            with mock.patch.object(A.os, "fsync", side_effect=fail_directory), mock.patch("sys.stderr", new_callable=__import__("io").StringIO) as err:
                result = self.store.reconcile()
                self.assertEqual(result["attempts"][0]["saved"], ["a1.saved.1"])
                self.register(cleaned="2026-01-01T00:00:00Z")
                self.store.drop()
                self.store.drop()
            self.assertIn("retention rename committed", err.getvalue())
            self.assertIn("cleanup committed", err.getvalue())
            self.assertFalse(Path(self.store.path).exists())

    def test_base_names_timestamps_and_registry_snapshot(self):
        with self.locked():
            record = self.store.init(b"x", epoch=1, base="réf+@,=#%", base_sha="a" * 40)
            self.register()
            self.assertEqual(self.store.show()["prepared"]["base"], "réf+@,=#%")
            bad = copy.deepcopy(record)
            bad["prepared"]["at"] = "٢٠٢٦-01-01T00:00:00Z"
            self.write(self.record, A.encode(bad))
            with self.assertRaises(A.Refuse):
                self.store.show()
            self.write(self.record, A.encode(record))
            registry = self.state / "local-runs.jsonl"
            with registry.open("ab") as stream:
                stream.write(b"unrelated malformed\n\n")
            self.assertEqual(self.store.show(), record)
            lock = os.open(str(registry) + ".lock", os.O_RDWR)
            try:
                fcntl.flock(lock, fcntl.LOCK_EX)
                proc = subprocess.Popen([sys.executable, "-c", 'import sys; sys.path.insert(0, sys.argv[1]); import attempts; attempts.Store(sys.argv[2]).registry()', str(ROOT / "lib"), str(self.run)], env=os.environ.copy())
                try:
                    with self.assertRaises(subprocess.TimeoutExpired):
                        proc.wait(timeout=0.2)
                    fcntl.flock(lock, fcntl.LOCK_UN)
                    self.assertEqual(proc.wait(timeout=10), 0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            finally:
                os.close(lock)

    def test_reg_del_reloads_and_preserves_unrelated_lines(self):
        with self.locked():
            self.prepare()
            self.register(verified="old")
        registry = self.state / "local-runs.jsonl"
        with registry.open("ab") as stream:
            stream.write(b"{ \"run\": \"/other/qargi.Zzz999\", \"x\": 1 }\nmalformed\n")
        r = self.shell('reg_load; reg_del "$1" verified || exit 1; [ -z "$(reg_get "$1" verified)" ]', self.run)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(registry.read_bytes().endswith(b'{ "run": "/other/qargi.Zzz999", "x": 1 }\nmalformed\n'))

    def test_registry_rewrite_interrupted_after_exclusive_create(self):
        self.register(verified="old")
        registry = self.state / "local-runs.jsonl"
        before = registry.read_bytes()
        # DEBUG runs before the next command after the exclusive open, while fd 8 owns
        # the file and the EXIT trap has no name yet. Signal the rewrite subshell itself.
        r = self.shell("""
            interrupt_after_open() {
                if [[ -z ${_fw_tmp:-} && -n ${candidate:-} && $candidate -ef /dev/fd/8 ]]; then
                    trap - DEBUG
                    echo 'interrupting open staging file' >&2
                    kill -TERM "$BASHPID"
                fi
            }
            set -T
            trap interrupt_after_open DEBUG
            reg_del "$1" verified
        """, self.run)
        self.assertIn("interrupting open staging file", r.stderr)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(registry.read_bytes(), before)
        self.assertEqual(list(self.state.glob("local-runs.jsonl.tmp.*")), [])
        r = self.shell('reg_del "$1" verified', self.run)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("verified", json.loads(registry.read_bytes()))

    def test_registry_rewrite_preserves_an_existing_staging_file(self):
        self.register(verified="old")
        registry = self.state / "local-runs.jsonl"
        before = registry.read_bytes()
        occupied = self.state / "local-runs.jsonl.tmp.occupied"
        self.write(occupied, b"already here")
        r = self.shell('mktemp() { echo "$DA_STATE/local-runs.jsonl.tmp.occupied"; }; reg_del "$1" verified', self.run)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(occupied.read_bytes(), b"already here")
        self.assertEqual(registry.read_bytes(), before)

    def test_registry_rewrites_rename_only_a_whole_file(self):
        """reg_del, reg_edit and reg_mark write a whole new registry or none: a write that fails (the file size limit here, as a full file system would),
        with the signal of the limit ignored or not, leaves the registry as it was, byte for byte, and no temporary file; the lines of other runs survive
        every rewrite. The run's line is the last one: a rewrite that dropped it as its last step once took the status of that step for the whole file's."""
        registry = self.state / "local-runs.jsonl"
        others = b"".join(A.encode(dict(run=str(self.root / ("qargi.Oth%03d" % i)), note="n" * 60)) for i in range(20)) + b"malformed\n"
        self.write(registry, others + A.encode(dict(run=str(self.run), verified="old", retained="yes")))
        before = registry.read_bytes()
        self.assertGreater(len(before), 1024)
        left = lambda: sorted(p.name for p in self.state.iterdir() if p.name.startswith("local-runs.jsonl.tmp"))
        for limit in ("trap '' XFSZ; ulimit -f 1; ", "ulimit -c 0; ulimit -f 1; "):
            for call, fails in (('reg_del "$1" verified', True), ('reg_edit "$1" drop', True), ('reg_edit "$1" cleaned', True),
                                ('reg_edit "$1" cleaned exact', True), ('reg_mark "$1" verified new', False)):
                with self.subTest(limit=limit, call=call):
                    r = self.shell(limit + call, self.run)
                    if fails:
                        self.assertNotEqual(r.returncode, 0, r.stderr)
                    else:   # reg_mark reports no failure: the mark is a record, not the caller's decision
                        self.assertEqual(r.returncode, 0, r.stderr)
                    try:
                        self.assertEqual(registry.read_bytes(), before)
                        self.assertEqual(left(), [])
                    finally:   # each case on its own: what one left is not the next one's input
                        self.write(registry, before)
                        for name in left():
                            (self.state / name).unlink()
        # without the limit each one changes the run's line only
        def last():
            body = registry.read_bytes()
            self.assertTrue(body.startswith(others), body)
            return json.loads(body[len(others):])
        for call, want in (('reg_mark "$1" verified new', dict(run=str(self.run), verified="new", retained="yes")),
                           ('reg_del "$1" verified', dict(run=str(self.run), retained="yes"))):
            with self.subTest(call=call):
                r = self.shell(call, self.run)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(last(), want)
                self.assertEqual(stat.S_IMODE(registry.stat().st_mode), 0o600)
        r = self.shell('reg_edit "$1" cleaned', self.run)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(last()), ["cleaned", "retained", "run"])
        r = self.shell('reg_edit "$1" drop', self.run)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(registry.read_bytes(), others)
        self.assertEqual(left(), [])

    def test_lock_other_run_does_not_release_original(self):
        other = self.root / "qargi.Def456"
        code = 'lc_lock "$1" || exit 1; lc_lock "$2" && exit 2; lc_lock "$1"'
        r = self.shell(code, self.run, other)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("wrong lifecycle", r.stderr)

    def test_verify_failure_and_unknown_saved_copy_never_grant_authority(self):
        with self.locked():
            self.prepare()
            self.saved(1)
            with mock.patch.object(self.store, "_commit", side_effect=OSError("failed verify")):
                with self.assertRaises(OSError):
                    self.store.verified(b"verified")
            self.assertIsNone(self.store.show()["attempts"][0]["verified"])
            with self.assertRaises(A.Refuse):
                self.store.saved_copy()
            self.store.reconcile()
            self.assertTrue((Path(self.store.path) / "a1.saved.1").is_dir())
            saved = self.saved(1)
            (saved / "attempt").unlink()
            with self.assertRaises(A.Refuse):
                self.store.reconcile()

    def test_fd_must_be_right_inode_exclusively_held_not_env_or_independent_open(self):
        with self.locked():
            self.prepare()
            self.store.require_lock()
            r = self.shell('lc_lock "$1"', self.run)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("busy", r.stderr)
            self.assertEqual(self.shell('lc_lock "$1"', self.run, pass_fds=(7,)).returncode, 0)
            r = self.shell('exec 7>>"$2"; python3 -I "$QARGI_TOOL/lib/attempts.py" lock-check "$1"',
                           self.run, self.store.lock_path)
            self.assertNotEqual(r.returncode, 0)
            other = self.root / "qargi.Def456"
            with self.assertRaisesRegex(A.Refuse, "wrong lifecycle"):
                A.Store(other).require_lock()
        fd = self.store.open_lock()
        try:
            os.dup2(fd, 7)
            with mock.patch.dict(os.environ, QARGI_LC_LOCKED="yes"):
                with self.assertRaisesRegex(A.Refuse, "does not hold"):
                    self.store.require_lock()
            fcntl.flock(7, fcntl.LOCK_SH | fcntl.LOCK_NB)
            with self.assertRaises(A.Refuse):
                self.store.require_lock()
        finally:
            if fd != 7:
                os.close(fd)
            os.close(7)

    def test_shell_opens_lock_and_nested_exec_keeps_actual_description(self):
        r = self.shell('lc_lock "$1" && exec bash -c \'source "$1/lib/lib.sh"; lc_lock "$2"\' nested "$QARGI_TOOL" "$1"', self.run)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(stat.S_IMODE(Path(self.store.lock_path).stat().st_mode), 0o600)

    def test_pending_shell_owner_survives_exec_into_runner(self):
        with self.locked():
            self.prepare()
        runner = self.root / "runner.py"
        runner.write_text('import json, sys\nsys.path.insert(0, sys.argv[1])\n'
                          'import attempts as A\ns = A.Store(sys.argv[2])\n'
                          's.begin(json.loads(sys.argv[3]), b"accepted")\ns.end("not-started")\n')
        code = ('lc_lock "$1" || exit 1; '
                'pending=$(printf \'{"refs":"accepted","epoch":20,"owner_pid":%s}\' "$$" | '
                'python3 -I "$QARGI_TOOL/lib/attempts.py" gate-pending "$1") || exit 1; '
                'exec python3 -I "$2" "$QARGI_TOOL/lib" "$1" "$pending"')
        r = self.shell(code, self.run, runner)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.store.show()["attempts"][0]["dispatch"]["outcome"], "not-started")

    def test_dispatcher_local_and_review_exec_preserve_fd(self):
        # Use the real dispatcher with fake preamble/leaf processes. No provider,
        # model, git repository, networking or user config participates.
        tool = self.root / "tool"
        (tool / "bin").mkdir(parents=True)
        (tool / "lib").mkdir()
        shutil.copyfile(ROOT / "bin/qargi", tool / "bin/qargi")
        (tool / "bin/qargi").chmod(0o755)
        (tool / "lib/help.py").write_text(
            'import sys\ndef main(args):\n'
            ' sys.stdout.buffer.write(b"\\0\\0\\0" + b"\\0".join(x.encode() for x in args[1:]) + b"\\0")\n')
        for area in ("local", "review"):
            leaf = tool / "lib" / (area + ".sh")
            leaf.write_text('#!/bin/bash\nsource "$TEST_LIB/lib.sh"\nlc_lock "$TEST_RUN" || exit 1\n'
                            'exec python3 -I "$TEST_LIB/attempts.py" lock-check "$TEST_RUN"\n')
            leaf.chmod(0o755)
        with self.locked(), mock.patch.dict(os.environ, TEST_LIB=str(ROOT / "lib"), TEST_RUN=str(self.run)):
            for area, verb in (("local", "test"), ("review", "check")):
                r = subprocess.run([str(tool / "bin/qargi"), area, verb], pass_fds=(7,),
                                   capture_output=True, text=True, timeout=15)
                self.assertEqual(r.returncode, 0, r.stderr)

    def test_member_close_fds_busy_refusal_and_end(self):
        with self.locked():
            self.prepare()
            self.store.begin(self.store.gate_pending(b"gate", epoch=20), b"gate")
            code = '''import json, os, subprocess, sys
lock = os.stat(sys.argv[1])
leaked = []
for name in os.listdir('/proc/self/fd'):
 try:
  st = os.fstat(int(name))
  if (st.st_dev, st.st_ino) == (lock.st_dev, lock.st_ino): leaked.append(name)
 except OSError: pass
r = subprocess.run(['bash', '-c', 'source "$1/lib/lib.sh"; lc_lock "$2"', 'member', sys.argv[2], sys.argv[3]], capture_output=True, text=True)
print(json.dumps([leaked, r.returncode, r.stderr]), flush=True)
sys.stdin.read(1)
'''
            child = subprocess.Popen([sys.executable, "-c", code, self.store.lock_path, str(ROOT), str(self.run)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     close_fds=True, start_new_session=True, text=True)
            try:
                # communicate boundedly: the fake exits on input; retain the group
                # long enough to prove member/end refusal before releasing it.
                self.store.member(child.pid)
                # Simulate loss/reuse of the runner identity while its real fake
                # member group remains alive. The group independently blocks.
                live = self.store.show()
                lost = copy.deepcopy(live)
                lost["attempts"][-1]["dispatch"]["runner"]["token"] = "0"
                self.write(self.record, A.encode(lost))
                with self.assertRaisesRegex(A.Refuse, "group is busy"):
                    self.store.reconcile()
                self.write(self.record, A.encode(live))
                with self.assertRaisesRegex(A.Refuse, "busy"):
                    self.store.end("ok")
                with self.assertRaises(A.Refuse):
                    self.store.verified(b"refs")
                out, err = child.communicate("x", timeout=15)
                leaked, rc, diagnostic = json.loads(out)
                self.assertEqual((child.returncode, leaked), (0, []), err)
                self.assertNotEqual(rc, 0)
                self.assertIn("busy", diagnostic)
                self.store.end("ok")
            finally:
                if child.poll() is None:
                    child.kill()
                child.communicate(timeout=15)

    def test_reconcile_lost_runner_and_unknown_spawn_window(self):
        with self.locked():
            self.prepare()
            code = '''import os, subprocess, sys
sys.path.insert(0, sys.argv[1])
import attempts as A
s = A.Store(sys.argv[2])
s.begin(s.gate_pending(b'gate', epoch=20), b'gate')
if sys.argv[3] == 'member':
 p = subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read(1)'], stdin=subprocess.PIPE, close_fds=True, start_new_session=True)
 s.member(p.pid)
 print('ready', flush=True)
 sys.stdin.read(1)
 p.communicate(b'x', timeout=10)
'''
            runner = subprocess.Popen([sys.executable, "-c", code, str(ROOT / "lib"), str(self.run), "member"],
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      pass_fds=(7,), text=True)
            try:
                # Readiness is pipe based; timeout below bounds the fake runner.
                import select
                self.assertTrue(select.select([runner.stdout], [], [], 10)[0])
                self.assertEqual(runner.stdout.readline().strip(), "ready")
                with self.assertRaisesRegex(A.Refuse, "runner is busy"):
                    self.store.reconcile()
                out, err = runner.communicate("x", timeout=15)
                self.assertEqual(runner.returncode, 0, err + out)
            finally:
                if runner.poll() is None:
                    runner.kill()
                runner.communicate(timeout=15)
            result = self.store.reconcile()
            self.assertEqual(result["attempts"][-1]["dispatch"]["outcome"], "lost")
            runner = subprocess.run([sys.executable, "-c", code, str(ROOT / "lib"), str(self.run), "no-member"],
                                    pass_fds=(7,), capture_output=True, text=True, timeout=15)
            self.assertEqual(runner.returncode, 0, runner.stderr)
            with self.assertRaisesRegex(A.Refuse, "liveness unknown"):
                self.store.reconcile()

    def test_process_stat_reaped_after_open_is_absent(self):
        # Linux returns ESRCH from a stat fd opened before the process was reaped.
        with subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.buffer.read(1)'],
                              stdin=subprocess.PIPE) as child:
            with open('/proc/%d/stat' % child.pid, 'rb') as stream:
                child.communicate(b'x', timeout=5)
                with mock.patch('builtins.open', return_value=stream):
                    self.assertIsNone(A.process(child.pid))

    def test_a_stat_read_that_does_not_parse_is_read_once_more(self):
        # A process that exits while its stat is read gives a short or empty read: the second read proves it absent; two bad reads are a refusal.
        pid = 2**31 - 2
        bad = mock.mock_open(read_data=b'')
        gone = FileNotFoundError(errno.ENOENT, 'gone')
        with mock.patch('builtins.open', side_effect=[bad.return_value, gone]):
            self.assertIsNone(A.process(pid))
        with mock.patch('builtins.open', side_effect=[bad.return_value, mock.mock_open(read_data=b'').return_value]):
            with self.assertRaisesRegex(A.Refuse, 'invalid stat'):
                A.process(pid)

    def test_process_stat_esrch_only_counts_as_absence_with_proc_available(self):
        pid = 2**31 - 2
        for operation in ('open', 'read'):
            for error, available in ((ProcessLookupError(errno.ESRCH, 'vanished'), True),
                                     (ProcessLookupError(errno.ESRCH, 'vanished'), False),
                                     (PermissionError(errno.EACCES, 'denied'), True),
                                     (OSError(errno.EIO, 'unreadable'), True)):
                with self.subTest(operation=operation, error=error.errno, available=available):
                    opened = mock.mock_open()
                    if operation == 'open':
                        opened.side_effect = error
                    else:
                        opened.return_value.read.side_effect = error
                    with mock.patch('builtins.open', opened), mock.patch.object(A.os.path, 'isfile', return_value=available):
                        if isinstance(error, ProcessLookupError) and available:
                            self.assertIsNone(A.process(pid))
                        else:
                            with self.assertRaisesRegex(A.Refuse, 'unknown process liveness'):
                                A.process(pid)

    def test_unknown_host_liveness_never_proves_death(self):
        with mock.patch.object(A.os, "killpg", side_effect=PermissionError("unknown")):
            with self.assertRaises(A.Refuse):
                A.group_alive(os.getpgrp())
        with mock.patch.object(A.sys, "platform", "unsupported"):
            with self.assertRaises(A.Refuse):
                A.process(os.getpid())
        with mock.patch("builtins.open", mock.mock_open(read_data=b"malformed")):
            with self.assertRaises(A.Refuse):
                A.process(os.getpid())

    def test_drop_recreate_uses_same_lock_and_requires_registry_commit(self):
        with self.locked():
            self.prepare()
            inode = Path(self.store.lock_path).stat().st_ino
            with self.assertRaises(A.Refuse):
                self.store.drop()
            self.register(cleaned="2026-01-01T00:00:00Z")
            self.store.drop()
            self.store.drop()
            self.assertFalse(Path(self.store.path).exists())
            self.assertEqual(Path(self.store.lock_path).stat().st_ino, inode)
            r = self.shell('lc_lock "$1"', self.run)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("busy", r.stderr)
            (self.state / "local-runs.jsonl").unlink()
            self.run.mkdir(mode=0o700)
            self.prepare()
            self.assertEqual(Path(self.store.lock_path).stat().st_ino, inode)

    def test_reg_del_shares_registry_lock_with_mark_and_append(self):
        with self.locked():
            self.prepare()
            self.register(verified="old", retained="yes")
        registry = self.state / "local-runs.jsonl"
        lock = os.open(str(registry) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            script = ('source "$1/lib/lib.sh"; '
                      'flock() { [ /proc/self/fd/9 -ef "$DA_STATE/local-runs.jsonl.lock" ] || return 1; '
                      'printf "locking\\n"; command flock "$@"; }; reg_del "$2" verified')
            deleter = subprocess.Popen(["bash", "-c", script, "test", str(ROOT), str(self.run)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                import select
                self.assertTrue(select.select([deleter.stdout], [], [], 10)[0])
                self.assertEqual(deleter.stdout.readline().strip(), "locking")
                # While the leaf lock is held, a concurrent append is authoritative.
                with registry.open("ab") as stream:
                    stream.write(A.encode(dict(run=str(self.root / "qargi.Other1"), verified="keep")))
                fcntl.flock(lock, fcntl.LOCK_UN)
                out, err = deleter.communicate(timeout=15)
                self.assertEqual(deleter.returncode, 0, err + out)
            finally:
                if deleter.poll() is None:
                    deleter.kill()
                deleter.communicate(timeout=15)
        finally:
            os.close(lock)
        rows = [json.loads(line) for line in registry.read_text().splitlines()]
        self.assertNotIn("verified", rows[0])
        self.assertEqual(rows[0]["retained"], "yes")
        self.assertEqual(rows[1]["verified"], "keep")
        self.assertEqual(stat.S_IMODE(registry.stat().st_mode), 0o600)
        self.write(registry, b"malformed\n")
        before = registry.read_bytes()
        r = self.shell('reg_del "$1" verified', self.run)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(registry.read_bytes(), before)


    def test_requestless_command_and_in_session_dispatch_are_disjoint(self):
        (self.run / "clone").mkdir()
        for name in ("refs.before", "task.md", "ability", "profile", "contract/core.md", "contract/write.md"):
            self.write(self.run / name, b"build\n")
        self.write(self.root / "conf/projects/demo.json", b"{}")
        with self.locked():
            tmp = self.store.make_tmp()
            self.store.init(b"refs\n", epoch=10, base="main", base_sha="a" * 40, tmp=tmp)
        original = self.record.read_bytes()
        client = self.root / "providers/fake/bin/client"
        self.write(client, b"#!/bin/sh\nexit 1\n")
        client.chmod(0o700)
        command = dict(definition=dict(dispatch=dict(mode="command", argv=["bin/client"])))
        self.enterContext(mock.patch.object(R.P, "compose", return_value=command))
        self.enterContext(mock.patch.object(R, "models_values", return_value=("balanced", None, [])))
        self.enterContext(mock.patch.object(R.P, "PROVIDERS", str(self.root / "providers")))
        self.enterContext(mock.patch.object(R.P, "origin", return_value="shipped"))
        find = self.enterContext(mock.patch.object(R, "find_command", wraps=R.find_command))
        args = (str(self.run), "demo", "fake", "write", None, None, None, None, False)
        self.register(tmpdir=tmp["path"], in_session_runtime="claude-code")
        for dry in (True, False):
            with self.assertRaisesRegex(R.Stop, "prepared for in-session"):
                R.build(*args, dry=dry)
        find.assert_not_called()
        self.register(tmpdir=tmp["path"])
        plan = R.build(*args)
        self.assertEqual(plan["model"], "balanced")
        self.assertEqual(plan["exe_ident"], R.file_ident(client.stat()))
        self.assertEqual(self.record.read_bytes(), original)

    def test_schema_one_without_request_stays_unchanged_and_extended_request_survives_retry(self):
        with self.locked():
            original = self.prepare()
            before = self.record.read_bytes()
            self.assertNotIn("request", self.store.show()["prepared"])
            self.assertEqual(self.record.read_bytes(), before)
            # Test the additive shape explicitly, without adopting any RUN file.
            request = dict(schema=1, project="demo", runtime="fake", mode="command", role="build",
                           **{"class": "write"}, selector=None, profile="build", base="worker",
                           model="fake-id", model_id="fake-id", effort="high",
                           binding={key: "a" * 64 for key in R.PR.BINDINGS})
            original["prepared"]["request"] = request
            self.store._commit(original)
            self.register(command_request=1, project="demo", ability="build", **{"class": "write"}, profile="build")
            self.saved(1)
            self.store.verified(b"accepted refs\n")
            pending = self.store.gate_pending(b"next refs\n", epoch=20)
            self.store.begin(pending, b"next refs\n")
            self.assertEqual(self.store.show()["prepared"]["request"], request)
            self.assertEqual(self.store.show()["attempts"][0]["saved"], ["a1.saved.1"])
            self.store.end("not-started")
            # A missing request under the new registry marker cannot fall back.
            del original["prepared"]["request"]
            self.write(self.record, A.encode(original))
            with self.assertRaisesRegex(A.Refuse, "request is missing"):
                self.store.show()

    def test_clean_leaves_one_receipt_with_the_listed_facts_and_nothing_else(self):
        with self.locked():
            record = self.outcome_run()
            self.store.clean_begin()
            self.finish_clean()
            for gone in (self.run, Path(self.store.path), self.state / "runs" / self.store.id,
                         Path(self.store.area) / self.store.clean_name):
                self.assertFalse(gone.exists(), gone)
        receipt = self.receipt()
        self.assertEqual(os.listdir(receipt.parent), [receipt.name])
        self.assertEqual(stat.S_IMODE(receipt.parent.stat().st_mode), 0o700)
        st = receipt.stat()
        self.assertEqual((stat.S_IMODE(st.st_mode), st.st_nlink, st.st_uid), (0o600, 1, os.geteuid()))
        data = receipt.read_bytes()
        self.assertLessEqual(len(data), A.MAX_RECEIPT)
        doc = json.loads(data)
        self.assertEqual(set(doc), F.RECEIPT_KEYS)
        self.assertEqual(doc, self.outcome_expected(record))
        self.assertEqual(data, A.encode(doc))

    def test_receipt_records_what_is_not_known_as_null(self):
        with self.locked():
            self.prepare()
            # Registry values that are not a slug, a role or a class are not copied.
            self.row = dict(slug="Not A Slug/../x", ability=7, **{"class": "owner"})
            self.register(**self.row)
            self.store.clean_begin()
            self.finish_clean()
        self.assertEqual(json.loads(self.receipt().read_bytes()), {
            "version": 1, "run": "qargi.Abc123", "slug": None, "role": None, "class": None,
            "base": {"branch": "feature/example", "commit": "a" * 40}, "final_commit": None,
            "requested": {"model": None, "effort": None}, "observed": {"model": None, "effort": None},
            "attempts": [{"n": 1, "outcome": None, "started": None, "ended": None}], "attempt_count": 1,
            "verification": {"state": "unverified", "at": None}, "apply": "none",
            "done": {"status": None, "exit_code": None}, "skips": None, "deviations": None,
            "disposition": "cleaned"})

    def test_manifest_claims_come_only_from_the_current_verified_saved_copy(self):
        unknown = dict(status=None, exit_code=None, skips=None, deviations=None)
        known = dict(status="DONE", exit_code=0, skips=1, deviations=2)
        with self.locked():
            self.prepare()
            # RUN is the member's to write: its manifest is never the source.
            self.write(self.run / "out" / "manifest.json", json.dumps(dict(F.manifest(), status="BLOCKED")).encode())
            self.assertEqual(self.store._claims(self.store.show()), unknown)
            manifest = self.saved(1) / "out" / "manifest.json"
            self.write(manifest, json.dumps(F.manifest()).encode())
            self.assertEqual(self.store._claims(self.store.show()), unknown)    # saved, not verified
            self.store.verified(b"accepted refs\n")
            self.assertEqual(self.store._claims(self.store.show()), known)
            with mock.patch.object(A, "MAX_MANIFEST", 16):
                self.assertEqual(self.store._claims(self.store.show()), unknown)
            for raw in (b"not json", b"[]", b'{"status": "DONE", "status": "BLOCKED"}'):
                with self.subTest(raw=raw):
                    self.write(manifest, raw)
                    self.assertEqual(self.store._claims(self.store.show()), unknown)
            odd = dict(status="MAYBE", done=dict(exit_code=True), gates="not run", deviations={"n": 1})
            for done in (dict(exit_code=True), dict(exit_code=256), dict(exit_code="0"), "0", None):
                with self.subTest(done=done):
                    self.write(manifest, json.dumps(dict(odd, done=done)).encode())
                    self.assertEqual(self.store._claims(self.store.show()), unknown)
            self.write(manifest, json.dumps(dict(status="BLOCKED", done=dict(exit_code=255),
                                                 gates=[dict(result="not run"), "not run", dict(result="fail")],
                                                 deviations=[])).encode())
            self.assertEqual(self.store._claims(self.store.show()), dict(status="BLOCKED", exit_code=255, skips=1, deviations=0))
            elsewhere = self.root / "elsewhere.json"
            elsewhere.write_text(json.dumps(F.manifest()))
            manifest.unlink()
            manifest.symlink_to(elsewhere)
            self.assertEqual(self.store._claims(self.store.show()), unknown)
            manifest.unlink()
            self.write(manifest, json.dumps(F.manifest()).encode())
            self.assertEqual(self.store._claims(self.store.show()), known)
            self.saved(1)                                                        # a newer copy, not yet verified
            self.assertEqual(self.store._claims(self.store.show()), unknown)

    def test_interrupted_clean_resumes_with_the_same_receipt(self):
        def same(before):
            st = receipt.stat()
            self.assertEqual((receipt.read_bytes(), st.st_ino, st.st_mtime_ns), before)
        with self.locked():
            record = self.outcome_run()
            receipt = self.receipt()
            # After the receipt, before the cleanup intent.
            with mock.patch.object(self.store, "_clean_commit", side_effect=OSError("interrupted")):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    self.store.clean_begin()
            self.intact(record)
            before = (receipt.read_bytes(), receipt.stat().st_ino, receipt.stat().st_mtime_ns)
            self.assertEqual(json.loads(before[0]), self.outcome_expected(record))
            self.store.clean_begin()
            same(before)
            # During removal of the run directory.
            self.store.clean_stage()
            with mock.patch.object(A.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "rm")):
                with self.assertRaises(subprocess.CalledProcessError):
                    self.store.clean_work()
            same(before)
            resumed = A.Store(str(self.run), cleanup=True)
            self.assertEqual(resumed.clean_pending()["phase"], "staged")
            resumed.clean_stage()
            resumed.clean_work()
            self.register(**dict(self.row, cleaned="2026-01-02T00:00:00Z"))
            # During removal of the private state.
            with mock.patch.object(A.shutil, "rmtree", side_effect=OSError("interrupted")):
                with self.assertRaisesRegex(OSError, "interrupted"):
                    resumed.clean_finish()
            self.assertEqual(resumed.clean_pending()["phase"], "deleting")
            same(before)
            A.Store(str(self.run), cleanup=True).clean_finish()
            self.assertIsNone(resumed.clean_pending())
            self.assertFalse(Path(self.store.path + ".clean").exists())
            same(before)
        self.assertEqual(os.listdir(receipt.parent), [receipt.name])

    def test_clean_refuses_when_the_receipt_cannot_be_written_and_keeps_the_run(self):
        receipts = self.receipts
        with self.locked():
            record = self.outcome_run()
            receipts.mkdir(mode=0o700)
            receipts.chmod(0o500)
            try:
                with self.assertRaisesRegex(A.Refuse, r"outcome receipt %s cannot be written \(.*private permissions.*\); "
                                            "nothing was removed" % self.receipt()):
                    self.store.clean_begin()
            finally:
                receipts.chmod(0o700)
            self.intact(record)
            self.assertEqual(os.listdir(receipts), [])
            denied = PermissionError(errno.EACCES, "Permission denied")
            for step in ("open", "fsync", "link"):
                real = getattr(A.os, step)
                def fail(*args, **kwargs):
                    if step != "open" or str(args[0]).endswith(".new"):
                        raise denied
                    return real(*args, **kwargs)
                with self.subTest(step=step), mock.patch.object(A.os, step, side_effect=fail):
                    with self.assertRaisesRegex(A.Refuse, r"cannot be written \(.*Permission denied.*\); nothing was removed"):
                        self.store.clean_begin()
                self.intact(record)
                self.assertEqual(os.listdir(receipts), [])                      # no receipt, no temporary name
            # The same clean goes through once the cause is gone.
            self.store.clean_begin()
            self.assertEqual(json.loads(self.receipt().read_bytes()), self.outcome_expected(record))

    def test_discard_is_the_recorded_disposition(self):
        with self.locked():
            record = self.outcome_run()
            self.store.clean_begin(discard=True)
            self.finish_clean()
        self.assertEqual(json.loads(self.receipt().read_bytes()), self.outcome_expected(record, disposition="discarded"))

    def test_discard_goes_on_without_a_receipt_and_says_so(self):
        receipts = self.receipts
        with self.locked():
            self.outcome_run()
            receipts.mkdir(mode=0o700)
            receipts.chmod(0o500)
            stderr = io.StringIO()
            try:
                with contextlib.redirect_stderr(stderr):
                    self.store.clean_begin(discard=True)
            finally:
                receipts.chmod(0o700)
            self.assertRegex(stderr.getvalue(), r'warning: outcome receipt %s was not written \(.*private permissions.*\); '
                             r'discard goes on: disposition "discarded, no receipt" could not be recorded' % self.receipt())
            self.finish_clean()
            self.assertFalse(self.run.exists())
            self.assertFalse(Path(self.store.path).exists())
        self.assertEqual(os.listdir(receipts), [])

    def test_discard_records_no_receipt_in_its_place_where_it_can(self):
        with self.locked():
            self.outcome_run()
            stderr = io.StringIO()
            # The whole receipt does not fit this limit; the three-key record does.
            with mock.patch.object(A, "MAX_RECEIPT", 96), contextlib.redirect_stderr(stderr):
                self.store.clean_begin(discard=True)
            self.assertRegex(stderr.getvalue(), r'was not written \(it exceeds the limit of 96 bytes\); discard goes on: '
                             r'disposition "discarded, no receipt" is recorded there')
            self.finish_clean()
        self.assertEqual(json.loads(self.receipt().read_bytes()),
                         {"version": 1, "run": "qargi.Abc123", "disposition": "discarded, no receipt"})

    def test_receipt_size_is_bounded_and_attempts_are_truncated_with_a_count(self):
        wide = "é" * 512                                                    # 1024 bytes, six bytes each once escaped
        stamp = "2026-01-01T00:00:00Z"
        attempts = [dict(n=n, dispatch=F.dispatch("not-started", stamp, stamp), verified=None)
                    for n in range(1, A.MAX_ATTEMPTS + 1)]
        attempts[-1]["verified"] = dict(at=stamp)
        record = dict(prepared=dict(base=wide, base_sha="a" * 64, request=dict(model_id=wide, effort="medium")),
                      attempts=attempts)
        row = dict(slug="s" * 41, ability="r" * 64, **{"class": "read-only"})
        doc = A.outcome("qargi.Abc123", record, row, dict(status="built", tip="b" * 64),
                        dict(status="BLOCKED", exit_code=255, skips=10 ** 6, deviations=10 ** 6), "discarded")
        self.assertEqual(set(doc), F.RECEIPT_KEYS)
        self.assertLessEqual(len(A.encode(doc)), A.MAX_RECEIPT)
        self.assertEqual(A.MAX_RECEIPT, 16384)
        # Truncated, not refused: the most recent attempts stay, the count is of all.
        self.assertEqual([a["n"] for a in doc["attempts"]], list(range(193, 257)))
        self.assertEqual(doc["attempt_count"], 256)
        self.assertEqual((doc["slug"], doc["role"], doc["base"]["branch"], doc["requested"]["model"]),
                         ("s" * 41, "r" * 64, wide, wide))
        # The byte limit itself refuses, with the run kept.
        with self.locked():
            kept = self.outcome_run()
            with mock.patch.object(A, "MAX_RECEIPT", 96):
                with self.assertRaisesRegex(A.Refuse, r"cannot be written \(it exceeds the limit of 96 bytes\); nothing was removed"):
                    self.store.clean_begin()
            self.intact(kept)
            self.assertFalse(self.receipt().exists())

    def test_receipt_apply_state_and_final_commit_follow_the_lead_records(self):
        record = dict(prepared=dict(base="feature/example", base_sha="a" * 40),
                      attempts=[dict(n=1, dispatch=None, verified=None)])
        claims = dict(status=None, exit_code=None, skips=None, deviations=None)
        cases = ((dict(status="done", tip="b" * 40), {}, "done", "b" * 40),
                 (dict(status="built", tip="c" * 40), {}, "built", "c" * 40),
                 (dict(status="done", tip="b" * 40), {"closed": "2026-01-02T00:00:00Z"}, "done", "b" * 40),
                 (None, {"closed": "2026-01-02T00:00:00Z", "closed_by": "applied-by-am"}, "closed", None),
                 (None, {}, "none", None))
        for applied, row, state, tip in cases:
            with self.subTest(applied=applied, row=row):
                doc = A.outcome("qargi.Abc123", record, row, applied, claims, "cleaned")
                self.assertEqual((doc["apply"], doc["final_commit"]), (state, tip))
                self.assertEqual(set(doc), F.RECEIPT_KEYS)

    def test_receipt_holds_no_secret_path_task_or_report_text(self):
        (name, secret), = F.SECRET_ENV.items()
        planted = (name, secret, "hunter2", "/elsewhere", "example.invalid", str(self.root), os.environ["HOME"],
                   F.TASK_TEXT, F.REPORT_TEXT)
        with mock.patch.dict(os.environ, F.SECRET_ENV), self.locked():
            record = self.outcome_run(secret, repo=str(self.root / "repository"), cred="/elsewhere/credentials/deploy",
                                      url="https://user:hunter2@example.invalid/demo.git", lead="lead@example.invalid",
                                      answers={"env": {name: secret}})
            self.write(self.state / "runs" / self.store.id / "task.md", (F.TASK_TEXT + " " + secret).encode())
            self.write(self.run / "out" / "report.md", (F.REPORT_TEXT + " " + secret).encode())
            self.store.clean_begin()
            self.finish_clean()
        text = self.receipt().read_text()
        for item in planted:
            self.assertNotIn(item, text)
        doc = json.loads(text)
        self.assertEqual(doc, self.outcome_expected(record))
        for kind, item in F.strings(doc):
            if kind == "key":
                self.assertIsNone(F.SECRET_NAME.search(item), item)
            else:
                self.assertFalse(F.looks_secret(item, planted), item)

    def test_second_clean_replaces_a_receipt_no_intent_committed_and_none_after_it(self):
        def interrupted():
            return mock.patch.object(self.store, "_clean_commit", side_effect=OSError("interrupted"))
        def seen():
            st = receipt.stat()
            return receipt.read_bytes(), st.st_ino, st.st_mtime_ns, st.st_nlink, stat.S_IMODE(st.st_mode)
        with self.locked():
            record = self.outcome_run()
            receipt = self.receipt()
            with interrupted(), self.assertRaises(OSError):
                self.store.clean_begin()
            before = seen()
            self.assertEqual(before[3:], (1, 0o600))
            # A writer that died between publishing and removing its temporary name.
            os.link(receipt, receipt.with_name("." + receipt.name + ".new"))
            # Equal bytes: nothing is written, neither by link nor by replacement.
            with interrupted(), mock.patch.object(A.os, "link", side_effect=AssertionError("rewritten")), \
                    mock.patch.object(A.os, "replace", side_effect=AssertionError("rewritten")):
                with self.assertRaises(OSError):
                    self.store.clean_begin()
            self.assertEqual(seen(), before)
            self.assertEqual(os.listdir(self.receipts), [receipt.name])
            # The facts moved on and no intent was committed: that receipt was
            # provisional, and the next clean replaces it whole and goes on.
            self.row["slug"] = "another-change"
            self.register(**self.row)
            record = self.store.show()
            with interrupted(), self.assertRaises(OSError):
                self.store.clean_begin()
            self.intact(record)
            replaced = seen()
            self.assertEqual(json.loads(replaced[0]), self.outcome_expected(record, slug="another-change"))
            self.assertNotEqual(replaced[1], before[1])                         # a new file under the name, not a write into the old one
            self.assertEqual(replaced[3:], (1, 0o600))
            self.assertEqual(os.listdir(self.receipts), [receipt.name])
            # A replacement that fails leaves the earlier receipt whole, no temporary name and the run usable.
            self.row["slug"] = "third-change"
            self.register(**self.row)
            record = self.store.show()
            with mock.patch.object(A.os, "replace", side_effect=PermissionError(errno.EACCES, "Permission denied")):
                with self.assertRaisesRegex(A.Refuse, r"outcome receipt %s cannot be written \(.*Permission denied.*\); "
                                            "nothing was removed" % receipt):
                    self.store.clean_begin()
            self.intact(record)
            self.assertEqual(seen(), replaced)
            self.assertEqual(os.listdir(self.receipts), [receipt.name])
            # Explicit discard replaces it as well: the receipt says what became of the run.
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                self.store.clean_begin(discard=True)
            self.assertEqual(stderr.getvalue(), "")
            committed = seen()
            self.assertEqual(json.loads(committed[0]),
                             self.outcome_expected(record, slug="third-change", disposition="discarded"))
            # The intent is committed: from here on nothing rewrites the receipt.
            self.assertEqual(self.store.clean_pending()["phase"], "intent")
            self.row["slug"] = "fourth-change"
            self.register(**self.row)
            for discard in (False, True):
                with self.subTest(discard=discard), self.assertRaisesRegex(A.Refuse, "cleanup already in progress"):
                    self.store.clean_begin(discard=discard)
                self.assertEqual(seen(), committed)
            self.finish_clean()
            self.assertEqual(seen(), committed)
        self.assertEqual(os.listdir(self.receipts), [receipt.name])

    def test_run_id_used_again_keeps_the_receipt_of_its_earlier_use(self):
        with self.locked():
            self.outcome_run()
            first = self.receipt()
            self.store.clean_begin()
            self.finish_clean()
            st = first.stat()
            before = (first.read_bytes(), st.st_ino, st.st_mtime_ns)
            # The same run id is prepared again once the registry no longer names its earlier use.
            (self.state / "local-runs.jsonl").unlink()
            (self.state / "apply" / (self.store.id + ".json")).unlink()
            self.run.mkdir(mode=0o700)
            again = self.store.init(b"other refs\n", epoch=30, base="feature/another", base_sha="c" * 40)
            self.assertNotEqual(again["prepared"]["identity"], self.identity)
            second = self.receipt(identity=again["prepared"]["identity"])
            self.row = {}
            self.register()
            self.store.clean_begin(discard=True)
            self.finish_clean()
            st = first.stat()
            self.assertEqual((first.read_bytes(), st.st_ino, st.st_mtime_ns), before)
            doc = json.loads(second.read_bytes())
            self.assertEqual((doc["run"], doc["base"], doc["disposition"]),
                             ("qargi.Abc123", {"branch": "feature/another", "commit": "c" * 40}, "discarded"))
        # One run id, two prepared uses: its receipts are ID.*.json.
        self.assertEqual(sorted(p.name for p in self.receipts.glob("qargi.Abc123.*.json")), sorted((first.name, second.name)))
        self.assertEqual(len(os.listdir(self.receipts)), 2)

    def test_receipt_is_written_whole_over_a_dead_writers_temporary_name(self):
        with self.locked():
            record = self.outcome_run()
            receipt = self.receipt()
            self.write(receipt.with_name("." + receipt.name + ".new"), b'{"version": 1, "run": "qargi.Abc1')
            link = receipt.with_name("planted")
            link.write_text("unrelated")
            self.store.clean_begin()
            self.assertEqual(json.loads(receipt.read_bytes()), self.outcome_expected(record))
            self.assertEqual(sorted(os.listdir(receipt.parent)), ["planted", receipt.name])
            self.assertEqual(link.read_text(), "unrelated")
        # A link planted under the receipt's name is not followed and not replaced.
        other = A.Store(self.root / "qargi.Def456")
        Path(other.run).mkdir(mode=0o700)
        target = self.root / "target.json"
        target.write_text("kept")
        with self.locked(other):
            planted = self.receipt(other, other.init(b"lead refs\n", epoch=10, base="feature/example",
                                                     base_sha="a" * 40)["prepared"]["identity"])
            with (self.state / "local-runs.jsonl").open("ab") as registry:
                registry.write(A.encode(dict(run=other.run, lifecycle=1)))
            planted.symlink_to(target)
            with self.assertRaisesRegex(A.Refuse, r"outcome receipt .* cannot be written \(.*\); nothing was removed"):
                other.clean_begin()
            self.assertIsNone(other.clean_pending())
            self.assertTrue(planted.is_symlink())
            self.assertEqual(target.read_text(), "kept")
            # Neither is a file that is not private: only a plain private receipt is ever replaced.
            planted.unlink()
            planted.write_text("kept")
            planted.chmod(0o644)
            with self.assertRaisesRegex(A.Refuse, r"outcome receipt .* cannot be written \(.*private permissions.*\); "
                                        "nothing was removed"):
                other.clean_begin()
            self.assertIsNone(other.clean_pending())
            self.assertEqual((planted.read_text(), stat.S_IMODE(planted.stat().st_mode)), ("kept", 0o644))

    def limited(self, code):
        """CODE in a child (attempts as A, the run's Store as store) under the lock this test holds, with a file size limit of 1 KiB and
        SIGXFSZ ignored, so that a write past it fails part way as on a full file system; its exit status and standard error."""
        driver = ("import os, resource, signal, sys\n"
                  "sys.path.insert(0, sys.argv[1])\n"
                  "import attempts as A\n"
                  "store = A.Store(sys.argv[2])\n"
                  "signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n"
                  "resource.setrlimit(resource.RLIMIT_FSIZE, (1024, 1024))\n"
                  "try:\n"
                  "    exec(sys.argv[3])\n"
                  "except (A.Refuse, OSError) as e:\n"
                  "    print('refused: %s' % e, file=sys.stderr)\n"
                  "    sys.exit(1)\n")
        r = subprocess.run([sys.executable, "-IB", "-c", driver, str(ROOT / "lib"), str(self.run), code],
                           capture_output=True, text=True, timeout=30, pass_fds=(7,))
        return r.returncode, r.stderr

    def test_a_write_cut_short_leaves_each_record_as_it_was_and_no_temporary_file(self):
        """The lifecycle record (state.json), the cleanup intent and an outcome receipt are written whole or not at all: a write that a full file
        system cuts short (the file size limit here, SIGXFSZ ignored) fails the command, leaves a record of more than 1 KiB byte for byte as it
        was and leaves no temporary file beside it."""
        def temporaries(path):
            return sorted(n for n in os.listdir(path) if n.startswith("."))
        with self.locked():
            self.outcome_run()
            state = Path(self.store.path) / "state.json"
            before = state.read_bytes()
            self.assertGreater(len(before), 1024)
            rc, err = self.limited("store._commit(store.show())")
            self.assertNotEqual(rc, 0, err)
            self.assertIn("refused: ", err)
            self.assertEqual(state.read_bytes(), before)
            self.assertEqual(temporaries(self.store.path), [])
            # the intent of a cleanup, rewritten at each phase
            files = [["note-%02d.diff" % i, "%064x" % i] for i in range(20)]
            self.store.clean_begin(files=files)
            intent = self.state / "attempts" / (self.store.id + ".clean.json")
            before = intent.read_bytes()
            self.assertGreater(len(before), 1024)
            rc, err = self.limited("row = store.clean_pending(); row['phase'] = 'deleting'; store._clean_commit(row)")
            self.assertNotEqual(rc, 0, err)
            self.assertEqual(intent.read_bytes(), before)
            self.assertEqual(temporaries(self.state / "attempts"), [".locks", ".receipts"])
            # a receipt published by a link (never over an existing one) and one that replaces a receipt of other bytes
            receipts = self.state / "attempts" / ".receipts"
            listed = sorted(os.listdir(receipts))
            rc, err = self.limited("store._receipt_put('big.json', b'x' * 4096)")
            self.assertNotEqual(rc, 0, err)
            self.assertEqual(sorted(os.listdir(receipts)), listed)
            self.write(receipts / "old.json", b"o" * 2048)
            rc, err = self.limited("store._receipt_put('old.json', b'n' * 4096)")
            self.assertNotEqual(rc, 0, err)
            self.assertEqual((receipts / "old.json").read_bytes(), b"o" * 2048)
            self.assertEqual(sorted(os.listdir(receipts)), sorted(listed + ["old.json"]))

    def test_legacy_run_gets_no_receipt(self):
        legacy = {"run": str(self.run)}
        other = A.Store(self.root / "qargi.Def456")
        Path(other.run).mkdir(mode=0o700)
        registry = self.state / "local-runs.jsonl"
        with self.locked(other):
            identity = other.init(b"lead refs\n", epoch=10, base="feature/example", base_sha="a" * 40)["prepared"]["identity"]
            self.write(registry, A.encode(legacy) + A.encode(dict(run=other.run, lifecycle=1)))
        with self.locked():
            # An unmarked run has no lifecycle state: every lifecycle clean step
            # refuses it, and its documented recovery check still passes.
            for step in (self.store.clean_check, self.store.clean_begin, self.store.clean_stage, self.store.clean_finish):
                with self.subTest(step=step.__name__), self.assertRaises(A.Legacy):
                    step()
            with self.assertRaises(A.Legacy):
                self.store.clean_begin(discard=True)
            self.assertTrue(self.store.legacy_check())
        with self.locked(other):
            other.clean_begin()
            other.clean_stage()
            other.clean_work()
            self.write(registry, A.encode(legacy) + A.encode(dict(run=other.run, lifecycle=1, cleaned="2026-01-02T00:00:00Z")))
            other.clean_finish()
        # The lifecycle run beside it left a receipt; the legacy run left none.
        self.assertEqual(os.listdir(self.receipts), ["qargi.Def456.%s.json" % identity])

    def outputs_run(self):
        """A verified run whose live OUT, saved copy and retained copies each hold a side file."""
        self.outcome_run()
        retained = ["a1.saved.2", "a1.saved.10", "a2.saved.1"]   # in the order of their attempts and copies, not of their names
        self.write(self.run / "out" / "proposed.diff", b"live\n")
        self.write(self.state / "runs" / self.store.id / "out" / "proposed.diff", b"saved\n")
        for name in retained:
            self.write(Path(self.store.path) / name / "out" / "proposed.diff", b"retained\n")
        return retained

    def test_clean_outputs_names_every_generation_cleanup_deletes_in_the_place_it_is_in(self):
        with self.locked():
            retained = self.outputs_run()
            self.assertTrue(retained)
            expected = [("live", str(self.run / "out")), ("saved", str(self.state / "runs" / self.store.id / "out"))] \
                + [(n, str(Path(self.store.path) / n / "out")) for n in retained]
            out = self.store.clean_outputs()
            self.assertEqual([(g["label"], g["out"]) for g in out["generations"]], expected)
            self.assertEqual((out["pending"], out["discard"], out["kept"]), (False, None, None))
            self.store.clean_begin()
            self.store.clean_stage()
            # Staged, the saved copy and the state are found where cleanup moved them; RUN is still where it was.
            moved = [("live", str(self.run / "out")),
                     ("saved", str(self.state / "runs" / (".clean." + self.store.id) / "out"))] \
                + [(n, str(Path(self.store.path + ".clean") / n / "out")) for n in retained]
            self.assertEqual([(g["label"], g["out"]) for g in self.store.clean_outputs()["generations"]], moved)
            # Once RUN is being removed, only the generations that are still to be deleted are listed.
            self.store.clean_work()
            self.assertEqual([g["label"] for g in self.store.clean_outputs()["generations"]], ["saved"] + retained)

    def test_clean_outputs_lists_the_tombstones_a_clean_stopped_while_deleting_left(self):
        with self.locked():
            retained = self.outputs_run()
            self.store.clean_begin()
            self.store.clean_stage()
            self.store.clean_work()
            # stopped by clean_finish after it committed phase deleting and before it removed the tombstones
            row = self.store.clean_pending()
            row["phase"] = "deleting"
            self.store._clean_commit(row)
            saved_tomb = self.state / "runs" / (".clean." + self.store.id)
            state_tomb = Path(self.store.path + ".clean")
            self.assertEqual([(g["label"], g["out"]) for g in self.store.clean_outputs()["generations"]],
                             [("saved", str(saved_tomb / "out"))] + [(n, str(state_tomb / n / "out")) for n in retained])
            # one tombstone gone (removed by the stopped clean): the other is still listed
            shutil.rmtree(saved_tomb)
            self.assertEqual([g["label"] for g in self.store.clean_outputs()["generations"]], retained)
            # a directory at a tombstone's name that the intent does not own is no generation (clean_finish refuses it)
            state_tomb.rename(state_tomb.with_name(state_tomb.name + ".moved"))
            state_tomb.mkdir(mode=0o700)
            (state_tomb / "a1.saved.1" / "out").mkdir(parents=True)
            self.assertEqual(self.store.clean_outputs()["generations"], [])

    def test_clean_outputs_refuses_a_tombstone_whose_identity_cannot_be_taken(self):
        with self.locked():
            self.outputs_run()
            self.store.clean_begin()
            self.store.clean_stage()
            self.store.clean_work()
            row = self.store.clean_pending()
            row["phase"] = "deleting"
            self.store._clean_commit(row)
            saved_tomb = self.state / "runs" / (".clean." + self.store.id)
            saved_tomb.chmod(0o755)   # not private: no identity is taken of it, so it is not known whose it is
            try:
                with self.assertRaises(A.Refuse):
                    self.store.clean_outputs()
            finally:
                saved_tomb.chmod(0o700)

    def stopped_save(self):
        """A run whose save of verify was cut off while it copied: the owned save.stage holds part of OUT."""
        self.outcome_run()
        self.write(self.run / "out" / "proposed.diff", b"live\n")
        stage = Path(self.store.stage_product())
        self.write(stage / "out" / "only-staged.diff", b"staged\n")
        return stage

    def test_clean_outputs_lists_an_owned_staging_and_the_gate_of_clean_leaves_it(self):
        with self.locked():
            stage = self.stopped_save()
            # the gate of clean (ready-clean) leaves it for clean to inventory; the other gates recover it as before
            self.assertTrue(A.ready(self.store, closed=True))
            self.assertTrue((stage / "out" / "only-staged.diff").is_file())
            labels = [(g["label"], g["out"]) for g in self.store.clean_outputs()["generations"]]
            self.assertEqual(labels[:2], [("live", str(self.run / "out")), ("staged", str(stage / "out"))])
            # recorded as kept with its label; clean_begin then recovers the staging, and a resume finds none
            self.store.clean_begin(kept={"staged": "c" * 64})
            self.assertFalse(stage.exists())
            self.assertNotIn("staged", [g["label"] for g in self.store.clean_outputs()["generations"]])
            self.finish_clean()

    def test_clean_outputs_lists_no_staging_that_is_not_owned(self):
        with self.locked():
            stage = self.stopped_save()
            record = A.decode((Path(self.store.path) / "save-stage.json").read_bytes())
            record["identity"] = "0" * 32
            self.write(Path(self.store.path) / "save-stage.json", A.encode(record))
            self.assertNotIn("staged", [g["label"] for g in self.store.clean_outputs()["generations"]])
            with self.assertRaisesRegex(A.Refuse, "invalid save staging ownership"):
                self.store.clean_begin()
            self.assertTrue((stage / "out" / "only-staged.diff").is_file())

    def test_the_ordinary_gate_still_recovers_the_staging(self):
        with self.locked():
            stage = self.stopped_save()
            self.assertTrue(A.ready(self.store))
            self.assertFalse(stage.exists())

    def test_cleanup_intent_carries_the_discard_decision_and_what_was_kept(self):
        kept = {"live": "a" * 64, "saved": "b" * 64}
        with self.locked():
            self.outputs_run()
            self.store.clean_begin(discard=True, kept=kept)
            row = self.store.clean_pending()
            self.assertEqual((row["discard"], row["kept"]), (True, kept))
            self.assertEqual(self.store.clean_outputs()["discard"], True)
            self.finish_clean()

    def test_cleanup_intent_of_a_plain_clean_says_so(self):
        with self.locked():
            self.outputs_run()
            self.store.clean_begin()
            row = self.store.clean_pending()
            self.assertEqual((row["discard"], row["kept"]), (False, None))
            self.assertEqual(self.store.clean_outputs()["discard"], False)
            self.finish_clean()

    def test_cleanup_intent_refuses_a_malformed_record_of_what_was_kept(self):
        with self.locked():
            self.outputs_run()
            for bad in ({"live": "short"}, {"../x": "a" * 64}, {"live": 5}, ["live"], {"live": "A" * 64}):
                with self.subTest(bad=bad):
                    with self.assertRaises(A.Refuse):
                        self.store.clean_begin(kept=bad)
                    self.assertIsNone(self.store.clean_pending())
            self.store.clean_begin()
            self.finish_clean()

    def test_an_intent_without_a_record_of_what_was_kept_is_read_and_completed(self):
        # What a version before the keeping of side files left: no discard decision and no kept record.
        with self.locked():
            self.outputs_run()
            self.store.clean_begin()
            row = self.store.clean_pending()
            del row["discard"], row["kept"]
            self.store._clean_commit(row)
            out = self.store.clean_outputs()
            self.assertEqual((out["pending"], out["discard"], out["kept"]), (True, None, None))
            self.assertEqual(self.store.clean_pending(), row)
            self.finish_clean()

    def test_clean_outputs_lists_the_owned_run_where_cleanup_moved_it_and_never_a_replacement(self):
        with self.locked():
            retained = self.outputs_run()
            self.store.clean_begin()
            self.store.clean_stage()
            row = self.store.clean_pending()
            item = row["work"]["run"]
            tomb = Path(self.store._work_tomb(item, row["identity"]))
            # Stopped after clean_work moved RUN to its tombstone (before or after it recorded the phase): the tombstone's OUT is the live
            # generation, and a directory made at RUN's name since is no generation of this run.
            self.run.rename(tomb)
            (self.run / "out").mkdir(parents=True)
            self.write(self.run / "out" / "foreign.diff", b"not this run\n")
            for phase in ("source", "staged"):
                with self.subTest(phase=phase):
                    item["phase"] = phase
                    self.store._clean_commit(row)
                    self.assertEqual([(g["label"], g["out"]) for g in self.store.clean_outputs()["generations"]][:1],
                                     [("live", str(tomb / "out"))])
            # A directory at the tombstone's name that the intent does not own is no generation either.
            tomb.rename(tomb.with_name(tomb.name + ".moved"))
            tomb.mkdir(mode=0o700)
            (tomb / "out").mkdir()
            self.assertEqual([g["label"] for g in self.store.clean_outputs()["generations"]], ["saved"] + retained)

    def cli_clean(self, *args, data=None):
        """attempts.py ARGS under the lock this test holds, its standard input a pipe that is written DATA and closed, or left open."""
        proc = subprocess.Popen([sys.executable, "-I", str(ROOT / "lib/attempts.py"), *args], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(7,))
        try:
            if data is not None:
                proc.stdin.write(data)
                proc.stdin.close()
            rc = proc.wait(timeout=30)   # a read of the open pipe would never end
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if not proc.stdin.closed:
                proc.stdin.close()
            err = proc.stderr.read().decode()
            proc.stdout.close()
            proc.stderr.close()
        return rc, err

    def test_clean_begin_reads_standard_input_only_when_asked(self):
        with self.locked():
            self.outputs_run()
            rc, err = self.cli_clean("clean-begin", str(self.run))
            self.assertEqual(rc, 0, err)
            row = self.store.clean_pending()
            self.assertEqual((row["discard"], row["kept"]), (False, None))
            self.finish_clean()

    def test_clean_discard_takes_what_was_kept_with_kept_stdin(self):
        kept = {"live": "d" * 64}
        files = [["proposed.diff", "e" * 64], ["notes/n.txt.saved", "f" * 64]]
        with self.locked():
            self.outputs_run()
            rc, err = self.cli_clean("clean-check", str(self.run), "--kept-stdin", data=b"{}")
            self.assertEqual((rc, "attempts requires COMMAND RUN" in err), (1, True), err)
            self.assertIsNone(self.store.clean_pending())
            # the record is {"kept", "files"}: a bare map of what was kept is no record
            rc, err = self.cli_clean("clean-discard", str(self.run), "--kept-stdin", data=A.encode(kept))
            self.assertEqual((rc, "invalid record of what was kept" in err), (1, True), err)
            self.assertIsNone(self.store.clean_pending())
            rc, err = self.cli_clean("clean-discard", str(self.run), "--kept-stdin", data=A.encode(dict(kept=kept, files=files)))
            self.assertEqual(rc, 0, err)
            row = self.store.clean_pending()
            self.assertEqual((row["discard"], row["kept"], row["kept_files"]), (True, kept, files))
            self.assertEqual(self.store.clean_outputs()["kept_files"], files)
            self.finish_clean()

    def test_cleanup_intent_refuses_a_malformed_record_of_the_files_that_were_kept(self):
        with self.locked():
            self.outputs_run()
            for bad in ([["../x", "a" * 64]], [["", "a" * 64]], [["a//b", "a" * 64]], [["x", "short"]], [["x"]], {"x": "a" * 64},
                        [["x\0y", "a" * 64]], [[5, "a" * 64]]):
                with self.subTest(bad=bad):
                    with self.assertRaises(A.Refuse):
                        self.store.clean_begin(kept={"live": "a" * 64}, files=bad)
                    self.assertIsNone(self.store.clean_pending())
            self.store.clean_begin(kept={"live": "a" * 64}, files=[])
            self.assertEqual(self.store.clean_pending()["kept_files"], [])
            self.finish_clean()

    # Records that outlive the mount they were made under. btrfs gives a new device number at each mount, which no test can cause without root: the record is edited
    # instead (it holds N+1000, the disk answers N), and the two readers of the host, subvolume() and boot_time(), are patched.

    def btrfs(self, uuid="5" * 32, made=1):
        """The directories of the test read as a btrfs subvolume UUID that was made MADE ns after the epoch, on a host that has not started again."""
        for name, value in (("subvolume", lambda fd: uuid and (uuid, made)), ("boot_time", lambda: 0)):
            patch = mock.patch.object(A, name, value, create=True)
            patch.start()
            self.addCleanup(patch.stop)

    def remounted_run(self, *, legacy, tmp=False, **registry):
        """A prepared run with what prepare writes in RUN; with TMP, RUN/tmp. Its work.json is put before a reboot."""
        self.btrfs()
        for left in [*self.root.glob("*qargi.*"), self.root / "away", *(self.state / "attempts").glob("qargi.*"), self.state / "runs"]:
            shutil.rmtree(left, ignore_errors=True) if left.is_dir() else left.unlink(missing_ok=True)
        (self.state / "local-runs.jsonl").unlink(missing_ok=True)      # what an earlier case of the test left; the lock stays
        self.run.mkdir(mode=0o700)
        ev = self.store.make_tmp() if tmp else None
        self.write(self.run / "refs.before", b"local refs/heads/develop 1\nlocal refs/heads/main 2\n")
        self.write(self.run / "started", b"10\n")
        self.write(self.run / "clone" / "work", b"the user's work\n")
        record = self.store.init((self.run / "refs.before").read_bytes(), epoch=10, base="main", base_sha="a" * 40, tmp=ev)
        self.identity = record["prepared"]["identity"]
        self.registered = dict(registry, **(dict(tmpdir=ev["path"]) if tmp else {}))
        self.register(**self.registered)
        self.work = Path(self.store.path) / "work.json"
        self.reboot(self.work, legacy=legacy)

    def reboot(self, path, *, legacy, shift=1000):
        """The host started again since the record at PATH was made, and each of its device numbers is now another one; LEGACY: a record from before fs."""
        doc = json.loads(path.read_text())

        def visit(value):
            if type(value) is dict:
                if legacy:
                    value.pop("fs", None)
                for key, v in value.items():
                    if key in ("inode", "parent", "state", "saved") and type(v) is list and type(v[0]) is int:
                        v[0] += shift
                    elif key == "device":
                        value[key] += shift
                    else:
                        visit(v)
        visit(doc)
        times = path.stat()
        path.write_text(json.dumps(doc))
        os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
        A.boot_time = lambda: int(time.time()) + 100          # the patch of btrfs() puts the real one back

    def edit(self, path, change):
        doc = json.loads(path.read_text())
        change(doc)
        path.write_text(json.dumps(doc))

    def refused_clean(self, expect):
        """Clean refuses with EXPECT in its reason, and RUN, TMP and the private state are as they were."""
        def tree():
            return {str(p): p.read_bytes() if p.is_file() and not p.is_symlink() else None for top in (self.run, Path(self.store.area)) for p in top.rglob("*")}
        before = tree()
        with self.assertRaisesRegex(A.Refuse, "ownership mismatch.*" + expect) as caught:
            self.store.clean_begin(discard=True)
        self.assertRegex(str(caught.exception), "left as it is: look at it, save what you need")
        self.assertEqual(before, tree())
        self.assertTrue((self.run / "clone" / "work").exists() or (self.root / "away" / "clone" / "work").exists())

    def finish(self):
        self.store.clean_stage()
        self.store.clean_work()
        self.register(**dict(self.registered, cleaned="2026-01-01T00:00:00Z"))
        self.store.clean_finish()
        self.assertFalse(self.run.exists() or Path(self.store.path).exists() or Path(self.store.path + ".clean").exists())
        self.assertIsNone(self.store.clean_pending())
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(".clean.")], [])

    def test_fs_identity_has_a_subvolume_exactly_on_btrfs(self):
        for path in (ROOT, self.root):
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                got = A.fs_identity(fd)
                self.assertEqual(got, A.fs_identity(fd))
                kind = subprocess.run(["stat", "-f", "-c", "%T", str(path)], capture_output=True, text=True, check=True).stdout.strip()
                self.assertEqual(got[1] is not None, kind == "btrfs")
                born = subprocess.run(["stat", "-c", "%.9W", str(path)], capture_output=True, text=True, check=True).stdout.strip().replace(".", "")
                self.assertEqual(got[2] or 0, int(born))
            finally:
                os.close(fd)

    def test_clean_accepts_a_run_whose_device_number_changed_at_a_reboot(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy), self.locked():
                self.remounted_run(legacy=legacy, tmp=True)
                kept = self.work.read_bytes()
                self.store.clean_check(discard=True)
                self.assertEqual(self.work.read_bytes(), kept)          # a check rewrites no record
                row = self.store.clean_begin(discard=True)
                self.assertEqual(row["work"]["run"]["inode"][0], self.run.stat().st_dev)
                self.assertEqual(self.work.read_bytes(), kept)
                self.finish()

    def test_a_remount_without_a_reboot_needs_the_identity_in_the_record(self):
        with self.locked():
            self.remounted_run(legacy=False)
            A.boot_time = lambda: 0
            self.store.clean_check(discard=True)
            self.edit(self.work, lambda d: d["run"].pop("fs"))
            self.refused_clean("its device number changed, and the time this host started cannot be read")
            A.boot_time = lambda: int(time.time()) - 100
            self.refused_clean("its device number changed, and by its time the record is not older than the start of this host")

    def test_clean_accepts_an_applied_run_from_before_the_identity_was_recorded(self):
        """review apply adds the line of its branch to RUN/refs.before; every other line is still the private snapshot's."""
        with self.locked():
            self.remounted_run(legacy=True)
            refs = self.run / "refs.before"
            refs.write_bytes(b"local refs/heads/agent/x " + b"b" * 40 + b"\n" + refs.read_bytes())
            self.refused_clean("refs.before or started")
            self.write(self.state / "apply" / (self.store.id + ".json"),
                       A.encode(dict(run=str(self.run), status="done", branch="agent/x", tip="b" * 40)))
            self.store.clean_begin(discard=True)
            self.finish()

    def test_clean_refuses_a_recorded_identity_that_differs(self):
        """A record with fs: each part of it decides alone, with the device number changed and with one that by chance is the same again."""
        parts = ((0, "0" * 15 + "1", "another file system, subvolume or snapshot"), (1, "6" * 32, "another file system, subvolume or snapshot"),
                 (2, 12345, "created at another time"))
        with self.locked():
            self.remounted_run(legacy=False)
            good = self.work.read_text()
            for shift in (0, -1000):
                for index, value, expect in parts:
                    with self.subTest(part=index, same_number=bool(shift)):
                        self.work.write_text(good)
                        self.edit(self.work, lambda d: d["run"]["fs"].__setitem__(index, value))
                        self.reboot(self.work, legacy=False, shift=shift)
                        self.refused_clean(expect)

    def test_a_part_of_the_identity_that_one_side_has_not_counts_only_with_a_changed_device_number(self):
        """A kernel or C library that reads more or less of it than the one that made the record: no difference while device and inode numbers are the
        same, a refusal when the device number changed. A part both sides have decides in either case."""
        real = A.fs_identity
        with self.locked():
            self.remounted_run(legacy=False)
            good = self.work.read_text()
            for gone in ((0,), (1,), (2,), (0, 1, 2)):
                for side in ("record", "host", "both"):
                    for shift in (-1000, 0):                            # the same number again, and a changed one
                        with self.subTest(gone=gone, side=side, changed=not shift):
                            self.work.write_text(good)
                            if side != "host":
                                self.edit(self.work, lambda d: d["run"].update(fs=[None if n in gone else v for n, v in enumerate(d["run"]["fs"])]))
                            self.reboot(self.work, legacy=False, shift=shift)

                            def host(fd):
                                return [None if side != "record" and n in gone else v for n, v in enumerate(real(fd))]
                            with mock.patch.object(A, "fs_identity", host):
                                if shift:
                                    self.store.clean_check(discard=True)
                                else:
                                    self.refused_clean("known only to the record or only to this host" if side != "both" else
                                                       "its creation time is not known" if gone == (2,) else "no identity that is stable across mounts")
            # one part unknown, another one different: refused with the reason of the one that differs
            for gone, index, value, expect in ((1, 0, "0" * 15 + "1", "another file system"), (0, 1, "6" * 32, "another file system"),
                                               (1, 2, 12345, "created at another time"), (2, 1, "6" * 32, "another file system")):
                with self.subTest(gone=gone, differs=index):
                    self.work.write_text(good)
                    self.edit(self.work, lambda d: (d["run"]["fs"].__setitem__(gone, None), d["run"]["fs"].__setitem__(index, value)))
                    self.reboot(self.work, legacy=False, shift=-1000)
                    self.refused_clean(expect)
            self.work.write_text(good)
            self.edit(self.work, lambda d: d["run"]["inode"].__setitem__(1, 1))    # the same device number, another inode number
            self.edit(self.work, lambda d: d["run"].update(fs=[None, None, None]))
            self.reboot(self.work, legacy=False, shift=-1000)
            with self.assertRaisesRegex(A.Refuse, "ownership mismatch"):
                self.store.clean_begin(discard=True)

    def test_a_file_system_without_a_stable_identity_keeps_the_strict_device_check(self):
        with self.locked():
            self.remounted_run(legacy=False)
            A.subvolume = lambda fd: None
            for legacy in (False, True):
                with self.subTest(legacy=legacy):
                    self.edit(self.work, (lambda d: d["run"].pop("fs")) if legacy else (lambda d: d["run"]["fs"].__setitem__(1, None)))
                    self.refused_clean("no identity that is stable across mounts")
            self.reboot(self.work, legacy=True, shift=-1000)
            self.store.clean_check(discard=True)                        # the same number: accepted, as ever
            self.edit(Path(self.store.path) / "state.json", lambda d: d["prepared"].update(at="2026-01-01T00:00:00Z"))
            self.refused_clean("not created before the record")         # but not a directory that is younger than the record

    def test_clean_refuses_a_run_from_before_the_identity_without_all_of_the_evidence(self):
        state = Path(self.store.path) / "state.json"

        def replaced():
            self.run.rename(self.root / "away")
            shutil.copytree(self.root / "away", self.run)               # what a restored copy looks like: the content, another inode
            self.run.chmod(0o700)

        def work(key, field, index, value):
            return lambda: self.edit(self.work, lambda d: d[key][field].__setitem__(index, value))
        cases = {
            "a copy at the path": (replaced, "another directory"),
            "another parent": (work("run", "parent", 1, 1), "another directory"),
            "created after the record (a reused inode number)": (
                lambda: self.edit(state, lambda d: d["prepared"].update(at="2026-01-01T00:00:00Z")), "not created before the record"),
            "a record made since the boot": (lambda: setattr(A, "boot_time", lambda: int(self.run.stat().st_ctime) - 5), "not older than the start of this host"),
            "a snapshot, another device number": (lambda: setattr(A, "subvolume", lambda fd: ("6" * 32, time.time_ns())), "a snapshot or a restored copy"),
            "a snapshot, by chance the same number": (
                lambda: (self.reboot(self.work, legacy=True, shift=-1000), setattr(A, "subvolume", lambda fd: ("6" * 32, time.time_ns()))),
                "a snapshot or a restored copy"),
            "the parent's number changed in another way": (work("run", "parent", 0, 7), "did not all change in the same way"),
            "the number of TMP changed in another way": (work("tmp", "parent", 0, 7), "did not all change in the same way"),
            "other refs": (lambda: (self.run / "refs.before").write_bytes(b"local refs/heads/main 3\n"), "refs.before or started"),
            "no refs": (lambda: (self.run / "refs.before").unlink(), "refs.before or started"),
            "another start": (lambda: (self.run / "started").write_bytes(b"11\n"), "refs.before or started"),
            "another token": (lambda: (self.run / "tmp" / A.TMP_TOKEN).write_text("0" * 32 + "\n"), "generation token"),
        }
        for label, (change, expect) in cases.items():
            with self.subTest(case=label), self.locked():
                self.remounted_run(legacy=True, tmp=True)
                change()
                self.refused_clean(expect)

    def stopped_clean(self, point, tmp=False):
        """A clean of a run with a saved copy, cut off at POINT; returns the path of its record."""
        self.remounted_run(legacy=False, tmp=tmp)
        self.reboot(self.work, legacy=False, shift=-1000)
        A.boot_time = lambda: 0
        self.saved(1)
        self.store.clean_begin(discard=True)
        if point != "intent":
            self.store.clean_stage()
        real_rm, commit = A.subprocess.run, self.store._clean_commit

        def rm(argv, **kwargs):
            if point == "staged":                                       # half of the tombstone was deleted
                shutil.rmtree(argv[-1] + "/clone", ignore_errors=True)
                os.unlink(argv[-1] + "/refs.before")
                raise OSError("cut off")
            return real_rm(argv, **kwargs)

        def stop(row):
            if point == "renamed" and row["work"]["run"]["phase"] == "staged":
                raise OSError("cut off")
            commit(row)
            if point == "removed" and row["work"]["run"]["phase"] == "removed":
                raise OSError("cut off")
        if point in ("renamed", "staged", "removed"):
            with mock.patch.object(A.subprocess, "run", rm), mock.patch.object(self.store, "_clean_commit", stop):
                with self.assertRaisesRegex(OSError, "cut off"):
                    self.store.clean_work()
        if point == "deleting":
            self.register(**dict(self.registered, cleaned="2026-01-01T00:00:00Z"))
            with mock.patch.object(A.shutil, "rmtree", mock.Mock(side_effect=OSError("cut off"), avoids_symlink_attacks=True)):
                with self.assertRaisesRegex(OSError, "cut off"):
                    self.store.clean_finish()
        return Path(self.store.area) / self.store.clean_name

    def test_a_cleanup_cut_off_before_a_reboot_is_finished_after_it(self):
        for legacy in (False, True):
            for point in ("intent", "source", "renamed", "staged", "removed", "deleting"):
                with self.subTest(legacy=legacy, point=point), self.locked():
                    record = self.stopped_clean(point)
                    self.reboot(record, legacy=legacy)
                    kept = record.read_bytes()
                    labels = [g["label"] for g in self.store.clean_outputs()["generations"]]
                    self.assertEqual(labels, [])                        # no out/ in this run; the walk itself takes the identities
                    self.assertEqual(record.read_bytes(), kept)         # reading rewrites nothing
                    self.finish()

    def test_a_resumed_cleanup_refuses_what_is_not_the_recorded_directory(self):
        for legacy in (False, True):
            for point, name in (("source", "run"), ("staged", "run"), ("intent", "state"), ("deleting", "state"), ("deleting", "saved")):
                with self.subTest(legacy=legacy, point=point, name=name), self.locked():
                    record = self.stopped_clean(point)
                    self.reboot(record, legacy=legacy)
                    tomb = Path(self.store._work_tomb(json.loads(record.read_text())["work"]["run"], self.identity))
                    path = {"run": self.run if point == "source" else tomb, "saved": self.state / "runs" / (".clean." + self.store.id),
                            "state": Path(self.store.path + ("" if point == "intent" else ".clean"))}[name]
                    path.rename(self.root / "away")
                    shutil.copytree(self.root / "away", path)
                    path.chmod(0o700)
                    kept = record.read_bytes()
                    with self.assertRaisesRegex(A.Refuse, "ownership mismatch.*another directory"):
                        self.store.clean_pending()
                    self.assertEqual(record.read_bytes(), kept)
                    self.assertTrue(path.exists())

    def test_a_resumed_cleanup_from_before_the_identity_needs_the_private_state(self):
        with self.locked():
            record = self.stopped_clean("source")
            self.reboot(record, legacy=True)
            state = Path(self.store.path + ".clean") / "state.json"
            good = json.loads(state.read_text())
            for label, change, expect in (
                    ("another run", lambda d: d.update(run=str(self.root / "qargi.Zzz999")), "state.json of the run's private state proves nothing: it is of another run"),
                    ("another use of the run id", lambda d: d["prepared"].update(identity="0" * 32), "proves nothing: it is of another run"),
                    ("no epoch", lambda d: d["prepared"].pop("epoch"), "proves nothing: it does not say when the run was prepared"),
                    ("missing", None, "state.json of the run's private state is missing")):
                with self.subTest(state=label):
                    if change is None:
                        state.unlink()
                    else:
                        doc = copy.deepcopy(good)
                        change(doc)
                        state.write_text(json.dumps(doc))
                    kept = record.read_bytes()
                    with self.assertRaisesRegex(A.Refuse, "ownership mismatch: %s is not shown.*%s" % (self.run, expect)):
                        self.store.clean_pending()
                    self.assertEqual(record.read_bytes(), kept)
                    self.assertTrue((self.run / "clone" / "work").exists())

    def test_a_resumed_cleanup_from_before_the_identity_needs_the_marker_of_the_saved_copy(self):
        """The saved copy is asked for its attempt marker only while it is at its own name: a tombstone is named by this run instead."""
        for label, change in (("another run", lambda p: p.write_bytes(b"0" * 32 + p.read_bytes()[32:])), ("no marker", lambda p: p.unlink())):
            with self.subTest(marker=label), self.locked():
                record = self.stopped_clean("intent")
                self.reboot(record, legacy=True)
                saved = self.state / "runs" / self.store.id
                self.store.clean_pending()                              # with its marker the record passes
                change(saved / "attempt")
                kept = record.read_bytes()
                with self.assertRaisesRegex(A.Refuse, "ownership mismatch: %s is not shown.*its attempt marker is not of this run" % saved):
                    self.store.clean_stage()
                self.assertEqual(record.read_bytes(), kept)
                self.assertTrue((saved / "output").exists() and (self.run / "clone" / "work").exists() and self.work.exists())

    def test_a_tmp_recorded_without_a_token_is_cleaned_after_a_reboot(self):
        """A record from before the token: the other evidence decides, and the file of the token in TMP is not asked."""
        with self.locked():
            self.remounted_run(legacy=True, tmp=True)
            self.edit(self.work, lambda d: d["tmp"].pop("generation"))
            (self.run / "tmp" / A.TMP_TOKEN).unlink()
            good = self.work.read_text()
            self.edit(self.work, lambda d: d["tmp"]["inode"].__setitem__(1, 1))
            self.refused_clean("another directory")
            self.work.write_text(good)
            self.store.clean_begin(discard=True)
            self.finish()

    def test_a_cleanup_cut_off_before_its_tmp_and_the_directory_of_tmp_were_lost_refuses(self):
        """QARGI_RUN_TMP below the mount point of a tmpfs: after the reboot the parent of TMP is gone, or was made again as another directory."""
        shm = self.root / "shm"
        for again, expect in ((False, "parent missing before completion"), (True, "parent ownership mismatch")):
            with self.subTest(again=again), self.locked(), mock.patch.dict(os.environ, QARGI_RUN_TMP=str(shm)):
                shm.mkdir(exist_ok=True)
                inner = self.store.make_tmp
                with mock.patch.object(self.store, "make_tmp", lambda: inner(str(shm))):
                    record = self.stopped_clean("source", tmp=True)
                self.reboot(record, legacy=False)
                shm.rename(self.root / "shm.gone")                      # moved, not removed: its inode number is not given out again
                if again:
                    shm.mkdir()
                kept = record.read_bytes()
                with self.assertRaisesRegex(A.Refuse, expect):
                    self.store.clean_work()
                self.assertEqual(record.read_bytes(), kept)
                self.assertTrue((self.run / "clone" / "work").exists())
                shutil.rmtree(self.root / "shm.gone")

    def test_a_directory_a_cleanup_does_not_find_after_a_reboot_is_named_once(self):
        """Nothing is deleted for a RUN that was renamed by hand, and clean says so; in the same boot it finishes without a word, as ever."""
        for point in ("before", "source"):
            for rebooted in (True, False):
                with self.subTest(point=point, rebooted=rebooted), self.locked():
                    record = self.stopped_clean("source") if point == "source" else self.remounted_run(legacy=False)
                    if record and rebooted:
                        self.reboot(record, legacy=False)
                    if not rebooted:
                        A.boot_time = lambda: 0
                    self.run.rename(self.root / "away")
                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr):
                        if record:
                            self.store.clean_outputs()                  # a read names nothing
                            self.assertEqual(stderr.getvalue(), "")
                        else:
                            self.store.clean_begin(discard=True)
                        self.finish()
                    said = "note: %s was not found after this host started again" % self.run
                    self.assertEqual((stderr.getvalue().count("\n"), said in stderr.getvalue()), (1, True) if rebooted else (0, False))
                    self.assertTrue((self.root / "away" / "clone" / "work").exists())

    def test_tmp_on_a_tmpfs_is_gone_after_the_reboot_and_run_is_not(self):
        shm = self.root / "shm"
        for legacy in (False, True):
            for point in ("before", "source"):
                with self.subTest(legacy=legacy, point=point), self.locked(), mock.patch.dict(os.environ, QARGI_RUN_TMP=str(shm)):
                    shm.mkdir()
                    inner = self.store.make_tmp
                    with mock.patch.object(self.store, "make_tmp", lambda: inner(str(shm))):
                        record = self.stopped_clean("source", tmp=True) if point == "source" else self.remounted_run(legacy=legacy, tmp=True)
                    if record:
                        self.reboot(record, legacy=legacy)
                    shutil.rmtree(self.registered["tmpdir"])
                    stderr = io.StringIO()
                    with contextlib.redirect_stderr(stderr):
                        if not record:
                            self.store.clean_begin(discard=True)
                        self.finish()
                    self.assertRegex(stderr.getvalue(), r"\A.*note: %s was not found after this host started again.*\n\Z" % self.registered["tmpdir"])
                    shm.rmdir()

    def test_save_staging_outlives_a_reboot_only_as_the_recorded_directory(self):
        for legacy in (False, True):
            for case in ("same", "replaced", "snapshot"):
                with self.subTest(legacy=legacy, case=case), self.locked():
                    self.remounted_run(legacy=legacy)
                    A.boot_time = lambda: 0
                    stage = Path(self.store.stage_product())
                    (stage / "out").mkdir()
                    self.reboot(Path(self.store.path) / "save-stage.json", legacy=legacy)
                    if case == "replaced":
                        stage.rename(stage.with_name("kept"))
                        stage.mkdir(mode=0o700)
                    elif case == "snapshot":
                        A.subvolume = lambda fd: ("6" * 32, time.time_ns())
                    listed = [g["label"] for g in self.store.clean_outputs()["generations"]]
                    self.assertEqual(listed, ["staged"] if case == "same" else [])
                    if case == "same":
                        self.store.recover_stage()
                        self.assertFalse(stage.exists())
                    else:
                        with self.assertRaisesRegex(A.Refuse, "ownership mismatch"):
                            self.store.recover_stage()
                        self.assertTrue(stage.exists())

    def test_records_with_the_identity_have_a_key_an_older_reader_refuses(self):
        """An older qargi reads each of these records with an exact set of keys, so it refuses one with fs rather than delete by the device number alone."""
        with self.locked():
            self.remounted_run(legacy=False, tmp=True)
            self.store.stage_product()
            work = json.loads(self.work.read_text())
            self.assertEqual(set(work["run"]), {"path", "inode", "parent", "fs"})
            self.assertEqual(set(work["tmp"]), {"path", "inode", "parent", "generation", "fs"})
            self.assertEqual(set(json.loads((self.work.parent / "save-stage.json").read_text())), {"identity", "device", "inode", "fs"})
            self.assertEqual(set(self.store.clean_begin(discard=True)["fs"]), {"state", "saved"})
        for bad in ([], ["x", None, None], [None, None, "1"], "x", [None, "5" * 31, None]):
            with self.subTest(bad=bad), self.assertRaisesRegex(A.Refuse, "invalid file system identity"):
                A.fs_record(bad)

    def test_launch_takes_tmp_after_a_remount_only_as_the_recorded_directory(self):
        with self.locked():
            self.remounted_run(legacy=False, tmp=True)
            self.assertEqual(R.launch_tmp(self.store, str(self.run)), str(self.run / "tmp"))
            self.edit(self.work, lambda d: d["tmp"]["fs"].__setitem__(1, "6" * 32))
            for shift in (0, -1000):                                    # another number, and by chance the same one
                self.reboot(self.work, legacy=False, shift=shift)
                with self.assertRaisesRegex(R.Stop, "another file system, subvolume or snapshot"):
                    R.launch_tmp(self.store, str(self.run))
            self.edit(self.work, lambda d: d["tmp"]["fs"].__setitem__(1, "5" * 32))
            self.edit(self.work, lambda d: d["tmp"]["fs"].__setitem__(0, None))   # a part the record has not, with the numbers of this mount
            self.assertEqual(R.launch_tmp(self.store, str(self.run)), str(self.run / "tmp"))
            (self.run / "tmp" / A.TMP_TOKEN).write_text("0" * 32 + "\n")
            with self.assertRaisesRegex(R.Stop, "token differs"):
                R.launch_tmp(self.store, str(self.run))

    def test_a_member_launch_takes_run_after_a_remount_only_as_the_recorded_directory(self):
        """The member launch paths pass the registry row and have RUN compared too: by the numbers of this mount, and its fs is no difference."""
        with self.locked():
            self.remounted_run(legacy=False, tmp=True)
            row = self.store.registry()
            tmp = str(self.run / "tmp")
            self.assertEqual(R.launch_tmp(self.store, str(self.run), expected_row=row), tmp)
            work = json.loads(self.work.read_text())
            now = A.Store._work_identity(str(self.run))
            for item, key in ((work["run"], "inode"), (work["run"], "parent")):         # only RUN has other numbers, TMP those of this mount
                item[key][0] = now[key][0] + 1000
            for key, value in A.Store._work_identity(tmp).items():
                work["tmp"][key] = value
            self.work.write_text(json.dumps(work))
            self.assertEqual(R.launch_tmp(self.store, str(self.run), expected_row=row), tmp)
            self.edit(self.work, lambda d: d["run"].update(now))
            for part, other in ((0, "6" * 16), (1, "6" * 32), (2, 1)):                 # another file system or time, by chance with the same numbers
                was = json.loads(self.work.read_text())["run"]["fs"][part]
                self.edit(self.work, lambda d: d["run"]["fs"].__setitem__(part, type(was)(other)))
                with self.assertRaisesRegex(R.Stop, "not shown to be the recorded directory"):
                    R.launch_tmp(self.store, str(self.run), expected_row=row)
                self.edit(self.work, lambda d: d["run"]["fs"].__setitem__(part, was))
            self.edit(self.work, lambda d: d["run"].update(now, inode=[now["inode"][0], now["inode"][1] + 1]))
            with self.assertRaisesRegex(R.Stop, "prepared RUN ownership changed"):
                R.launch_tmp(self.store, str(self.run), expected_row=row)

    def test_a_member_launch_refuses_another_directory_where_run_was_before_a_remount(self):
        with self.locked():
            self.remounted_run(legacy=False, tmp=True)
            row = self.store.registry()
            self.assertEqual(R.launch_tmp(self.store, str(self.run), expected_row=row, command=True), str(self.run / "tmp"))
            self.edit(self.work, lambda d: d["run"]["fs"].__setitem__(1, "6" * 32))
            with self.assertRaisesRegex(R.Stop, "another file system, subvolume or snapshot"):
                R.launch_tmp(self.store, str(self.run), expected_row=row)
            self.edit(self.work, lambda d: d["run"]["fs"].__setitem__(1, "5" * 32))
            self.edit(self.work, lambda d: d["run"]["inode"].__setitem__(1, d["run"]["inode"][1] + 1))
            with self.assertRaisesRegex(R.Stop, "another directory or none"):
                R.launch_tmp(self.store, str(self.run), expected_row=row)
            self.remounted_run(legacy=True, tmp=True)
            row = self.store.registry()
            self.assertEqual(R.launch_tmp(self.store, str(self.run), expected_row=row), str(self.run / "tmp"))
            (self.run / "started").write_text("11\n")
            with self.assertRaisesRegex(R.Stop, "refs.before or started"):
                R.launch_tmp(self.store, str(self.run), expected_row=row)

    def test_a_list_of_kept_files_too_long_to_record_is_left_out_and_the_digests_stay(self):
        kept = {"live": "a" * 64}
        files = [["f%05d" % n, "b" * 64] for n in range(400)]
        with self.locked():
            self.outputs_run()
            self.store.clean_begin(kept=kept, files=files)
            row = self.store.clean_pending()
            self.assertEqual((row["kept"], row["kept_files"]), (kept, None))
            self.finish_clean()


if __name__ == "__main__":
    unittest.main(verbosity=2)

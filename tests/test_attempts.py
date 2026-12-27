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


class _AttemptCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
        self.enterContext(contextlib.chdir(self.root))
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


class _ReportCase(_AttemptCase):
    def check_report(self, out, expected=0, *args):
        p = subprocess.run([sys.executable, "-I", ROOT / "lib/review_check.py", out, *args],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def external_report(self):
        import reports
        out = self.run / "out"
        temp = out / ".message"
        self.write(temp, b"DONE\n# Findings\nNone\n# Checked\nRead\nverdict: accept\n")
        with contextlib.redirect_stdout(io.StringIO()):
            reports.publish(str(out), str(temp), "report.md", "feature/example", "a"*40,
                            "review", "example", "qargi review save")
        return out

    def linked_output(self, root):
        out = root / "out"
        alternate = root / "alternate"
        self.write(alternate / "out/report.md", b"DONE\n# Findings\nNone\n# Checked\nRead\nverdict: accept\n")
        self.write(alternate / "out/manifest.json", A.encode(dict(status="DONE", commits=[])))
        # A competing standalone product cannot hide a failed scan or missing OUT.
        for name in ("report.md", "manifest.json"):
            shutil.copyfile(alternate / "out" / name, root / name)
        report = out / "report.md"
        original = report.read_bytes()
        report.write_bytes(original + b"\n")
        self.check_report(root, 1, "--lead")
        report.write_bytes(original)
        self.check_report(root, 0, "--lead")
        out.rename(root / "original")
        self.check_report(root, 1, "--lead")
        out.symlink_to(alternate)
        try:
            for path in (root, out, str(out) + "/"):
                error = self.check_report(path, 1, "--lead")
                self.assertIn("linked output directory", error)
                self.assertNotIn("Traceback", error)
        finally:
            out.unlink()
            (root / "original").rename(out)
            (root / "report.md").unlink()
            (root / "manifest.json").unlink()

    def nested_report(self, saved):
        out = saved / "out"
        self.check_report(saved)
        self.linked_output(saved)
        self.write(out / "out/report.md", b"DONE\n# Findings\nNone\n# Checked\nRead\nverdict: accept\n")
        self.write(out / "out/manifest.json", A.encode(dict(status="DONE", commits=[])))
        manifest = out / "manifest.json"
        original = manifest.read_bytes()
        manifest.unlink()
        receipt = saved / "report-scan.json"
        evidence = receipt.read_bytes()
        receipt.unlink()
        for path in (out, saved):
            self.check_report(path, 1, "--lead")
        self.write(manifest, original)
        self.write(receipt, evidence)

    def package_report(self, n, status="DONE"):
        out = self.run / "out"
        scan = "secret-scan pass 1 commits, 0 allowed"
        text = ("%s\n# Findings\nAttempt %d\n# Checked\nSECRET_SCAN=%s\nverdict: accept\n" % (status, n, scan)).encode()
        self.write(out / "report.md", text)
        pk = dict(registered=True, base_sha="a" * 40, base="feature/example", slug="example",
                  role="review", effort=None, secret_scan=scan)
        plan = {"package": pk, "project": "demo", "runtime": "stub", "class": "read-only",
                "model": "fixture", "effort_native": None}
        rec = R.package(str(self.run), str(out), plan, {"state": "published"}, text, "ok", 0, 10, 2, False)
        self.assertEqual(rec["status"], status)
        doc = dict(secret_scan=scan, outcome="ok", report_attempt=n, report_sha256=A.digest(text),
                   argv=["private argument"], home={"env": "private environment"})
        self.write(self.run / "dispatch.json", A.encode(doc))
        return pk["report_scan"]

    def legacy_save(self, hook=""):
        """Exercise the shell publication and Python scan together without a runtime."""
        return self.shell("""
            source <(sed -n '/^save_rollback() {/,/^}/p; /^save_run() {/,/^}/p; /^saved_review_steps() {/,/^}/p;
                /^runs_root() {/p; /^tree_has_mount() {/,/^}/p; /^gone() {/p; /^remove_tree() {/p; /^saved_stray_rm() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            reg_load
            RCLASS=read-only
        """ + hook + '\nsave_run "$1" "$2"', self.run, self.root / "snapshot")


class Publication(_ReportCase):
    def test_report_selection_and_status(self):
        import reports
        import run_state
        out = self.run / "out"
        out.mkdir()
        report = out / "review--report.md"
        man = out / "review--manifest.json"
        for first, status in (("\n**Status:** BLOCKED", "BLOCKED"), ("DONE", "DONE"), ("", "DONE")):
            for verdict in ("revise", "accept"):
                text = first + "\n# Findings\nNone\n# Checked\nRead\nverdict: " + verdict + "\n"
                report.write_text(text)
                doc = reports.manifest(text, "main", "a" * 40, "review", "example", report.name, "fixture")
                self.assertEqual(doc["status"], status)
                man.write_text(json.dumps(doc))
                self.check_report(out, int(verdict == "revise"))
                self.check_report(out, 0, "--lead")
                if first:
                    doc["status"] = "DONE" if status == "BLOCKED" else "BLOCKED"
                    man.write_text(json.dumps(doc))
                    self.assertIn("conflicts", self.check_report(out, 1, "--lead"))
        self.assertTrue(run_state.has_report(self.run))
        other = out / "report.md"
        for make in (lambda: other.write_text(text), lambda: other.symlink_to(report),
                     lambda: os.mkfifo(other), lambda: other.write_bytes(b"x" * (reports.MAX_REPORT + 1))):
            make()
            self.assertFalse(run_state.has_report(self.run))
            self.assertNotEqual(self.shell('out_has_report "$1"', out).returncode, 0)
            self.check_report(out, 1, "--lead")
            other.unlink()
        report.rename(out / "xreport.md")
        self.assertFalse(run_state.has_report(self.run))
        self.check_report(out, 1)
        for make in (lambda: other.symlink_to("xreport.md"), lambda: os.mkfifo(other),
                     lambda: other.write_bytes(b"x" * (reports.MAX_REPORT + 1))):
            make()
            self.assertFalse(run_state.has_report(self.run))
            self.check_report(out, 1)
            other.unlink()

    def test_report_inspection_and_advice_require_nonblank_text(self):
        import reports
        out = self.run / "out"
        self.write(out / "manifest.json", A.encode(dict(status="DONE", commits=[])))
        for body in (None, b"", b" \t\n", b"Review notes"):
            with self.subTest(body=body):
                if body is not None:
                    self.write(out / "report.md", body)
                p = subprocess.run([sys.executable, "-I", ROOT / "lib/reports.py", "inspect", out],
                                   capture_output=True, text=True, timeout=5)
                valid = bool(body and body.strip())
                self.assertEqual(reports.present(out), valid)
                self.assertEqual(p.returncode, int(not valid), p.stderr)
                if not valid:
                    self.assertIn("missing or empty read-only report", p.stderr)

    def test_empty_review_is_never_a_write_series(self):
        out = self.run / "out"
        with self.locked():
            self.prepare()
        self.register(**{"class": "read-only"})
        self.write(self.run / "class", b"write")
        for status in ("DONE", "BLOCKED"):
            self.write(out / "manifest.json", A.encode(dict(status=status, commits=[])))
            for args in ((), ("--lead",), ("--allow-empty",), ("--lead", "--allow-empty")):
                self.assertIn("not stored yet", self.check_report(out, 1, *args))
        self.register(**{"class": "write"})
        self.check_report(out)

    def test_standalone_output_keeps_its_own_manifest(self):
        out = self.external_report()
        standalone = self.root / "qargi.Xyz789"
        out.rename(standalone)
        self.write(standalone / "out/manifest.json", b"invalid")
        self.check_report(standalone, 0, "--lead")

    def test_external_report_needs_no_dispatch(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "read-only"})
            out = self.external_report()
            self.check_report(out)
            report = out / "report.md"
            report.rename(out / "draft")
            with self.assertRaisesRegex(A.Refuse, "missing read-only report"):
                A.save_product(self.store, b"refs")
            (out / "draft").rename(report)
            extra = out / "other-report.md"
            extra.write_text("extra")
            with self.assertRaisesRegex(ValueError, "multiple reports"):
                A.save_product(self.store, b"refs")
            extra.unlink()
            saved = Path(A.save_product(self.store, b"refs"))
            self.assertFalse((saved / "report-scan.json").exists())
            shutil.rmtree(self.run)
            self.check_report(saved)
            self.assertEqual(self.store.saved_copy(), str(saved))

    def test_packaged_report_survives_loss_and_rejects_tamper_and_replay(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "read-only"})
            for n in (1, 2):
                self.store.begin(self.store.gate_pending(b"refs", epoch=20+n), b"refs")
                child = dict(token="1", ppid=os.getpid(), pgid=12345)
                probe = A.process
                with mock.patch.object(A, "process", side_effect=lambda pid: child if pid == 12345 else probe(pid)):
                    self.store.member(12345)
                scan = self.package_report(n, "DONE" if n == 1 else "BLOCKED")
                with mock.patch.object(A, "group_alive", return_value=False):
                    self.store.end("ok", scan)
                live = self.run / "out"
                self.check_report(live)
                dispatch = self.run / "dispatch.json"
                original = dispatch.read_bytes()
                for change in (dict(secret_scan="secret-scan fail"), dict(secret_scan="secret-scan pass 2 commits, 0 allowed"),
                               dict(report_attempt=0), dict(report_sha256="0"*64), dict(secret_scan=None)):
                    dispatch.write_bytes(A.encode(dict(json.loads(original), **change)))
                    self.check_report(live, 1, "--lead")
                    with self.assertRaises(A.Refuse):
                        A.save_product(self.store, b"observed")
                dispatch.write_bytes(original)
                saved = Path(A.save_product(self.store, b"observed"))
                self.assertFalse((saved / "dispatch.json").exists())
                receipt = saved / "report-scan.json"
                self.assertNotIn(b"private", receipt.read_bytes())
                self.assertEqual(json.loads(receipt.read_text())["attempt"], n)
                if n == 1:
                    previous = receipt.read_bytes()
            self.linked_output(self.run)
            shutil.rmtree(self.run)
            out = saved / "out"
            self.check_report(out)
            self.assertEqual(A.save_product(self.store, b"again"), str(saved))
            for path in (receipt, saved / "attempt"):
                original = path.read_bytes()
                path.unlink()
                os.mkfifo(path, 0o600)
                self.check_report(out, 1, "--lead")
                p = subprocess.run([sys.executable, "-I", ROOT / "lib/attempts.py", "saved-copy", self.run],
                                   capture_output=True, text=True, timeout=5, pass_fds=(7,))
                self.assertEqual(p.returncode, 1, p.stderr)
                self.assertIn("not a bounded plain lifecycle file", p.stderr)
                path.unlink()
                self.write(path, original)
            for path, data in ((receipt, previous), (saved / "attempt", b"wrong"),
                               (receipt, b"{}"), (out / "report.md", b"\n" + (out / "report.md").read_bytes()),
                               (out / "manifest.json", (out / "manifest.json").read_bytes().replace(b"a"*40, b"b"*40))):
                original = path.read_bytes()
                path.write_bytes(data)
                self.check_report(out, 1, "--lead")
                with self.assertRaises(A.Refuse):
                    self.store.saved_copy()
                path.write_bytes(original)
            receipt.rename(out / receipt.name)
            self.check_report(out, 1)
            receipt.symlink_to(out / receipt.name)
            self.check_report(out, 1)
            receipt.unlink()
            (out / receipt.name).rename(receipt)
            self.nested_report(saved)

    def test_a_removal_counts_only_when_every_path_is_gone(self):
        """The answer of rm and that of the guard's child are not enough: either may read 0 for a removal that did not happen."""
        cases = {
            "removed": ("", 0),
            "rm answers 0 and leaves it": ("rm() { :; }", 1),
            "rm fails": ("rm() { return 1; }", 1),
            "the end of the guard's child is lost": ("guard_removal() { return 0; }", 1),
            "the guard refuses": ("guard_removal() { return 1; }", 1),
            "a dangling link is left": ('rm() { command rm "$@"; ln -s nowhere "${!#}"; }', 1),
        }
        self.register()   # the registry whose lock the guard takes
        for n, (name, (hook, code)) in enumerate(cases.items()):
            with self.subTest(name):
                run = self.root / f"removal case {n}"
                (run / "tmp").mkdir(parents=True)
                (run / "tmp/keep").write_text("evidence")
                result = self.shell("""
                    source <(sed -n '/^gone() {/p; /^remove_tree() {/p; /^guard_gone() {/p; /^legacy_remove_work() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                """ + hook + '\nguard_gone "" legacy_remove_work "$1" "$1/tmp"', run)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual(os.path.lexists(run / "tmp"), code == 1)

    def test_legacy_save_refuses_hard_links_outside_output(self):
        out = self.external_report()
        self.write(self.run / "refs.before", b"original refs")
        registry = self.state / "local-runs.jsonl"
        self.write(registry, A.encode({"run": str(self.run), "class": "read-only"}))
        snapshot = self.root / "snapshot"
        self.write(snapshot, b"previous refs")
        saved = self.state / "runs" / self.run.name
        result = self.legacy_save()
        self.assertEqual(result.returncode, 0, result.stderr)
        snapshot.write_bytes(b"new refs")
        link = self.root / "another-name"
        for source in (out / "report.md", out / "manifest.json", self.run / "refs.before"):
            with self.subTest(name=source.name):
                link.hardlink_to(source)
                try:
                    result = self.legacy_save()
                    self.assertTrue(link.samefile(source))
                finally:
                    link.unlink()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("regular file with a single name", result.stderr)
                self.assertEqual((saved / "verified").read_bytes(), b"previous refs")
                self.assertEqual(list(saved.parent.iterdir()), [saved])
        result = self.legacy_save()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((saved / "verified").read_bytes(), b"new refs")

    def test_legacy_diagnostics_cannot_unlink_a_product_before_save(self):
        self.package_report(1)
        registry = self.state / "local-runs.jsonl"
        self.write(registry, A.encode({"run": str(self.run), "base": "feature/example", "class": "read-only"}))
        self.write(self.run / "refs.before", b"local refs/heads/feature/example " + b"a"*40 + b"\n")
        saved = self.state / "runs" / self.run.name
        names = ("refs.after", "refs.accepted", "refs.diff")
        for name in names:
            self.write(self.run / name, b"old")
            self.write(self.root / "check" / name, b"new")
        hook = """
            source <(sed -n '/^publish_diagnostics() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            SRC=$1 CHECK_DIR=${2%/*}/check
            publish_diagnostics || exit 1
        """
        dispatch = self.run / "dispatch.json"
        original = dispatch.read_bytes()
        self.write(self.root / "snapshot", b"refs")
        dispatch.write_bytes(A.encode(dict(A.decode(original), report_sha256="c"*64)))
        self.assertNotEqual(self.legacy_save(hook).returncode, 0)
        self.assertEqual([(self.run / n).read_bytes() for n in names], [b"old"] * 3)
        dispatch.write_bytes(original)
        for repeat in (False, True):
            self.write(self.root / "snapshot", b"second" if repeat else b"first")
            before = registry.read_bytes(), A.product_tree(saved) if repeat else None
            for product in ("manifest.json", "report.md"):
                source = self.run / "out" / product
                for name in names:
                    with self.subTest(product=product, diagnostic=name, repeat=repeat):
                        link = self.run / name
                        link.unlink()
                        link.hardlink_to(source)
                        originals = [(self.run / n).stat().st_ino for n in names]
                        result = self.legacy_save(hook)
                        self.assertEqual(result.returncode, 1, result.stderr)
                        self.assertIn("regular file with a single name", result.stderr)
                        self.assertEqual([(self.run / n).stat().st_ino for n in names], originals)
                        self.assertTrue(link.samefile(source))
                        self.assertEqual((registry.read_bytes(), A.product_tree(saved) if saved.exists() else None), before)
                        link.unlink()
                        self.write(link, b"old")
            result = self.legacy_save(hook)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((saved / "verified").read_bytes(), (self.root / "snapshot").read_bytes())

    def test_refs_only_diagnostics_respect_registry_class_and_paired_status(self):
        out = self.run / "out"
        registry = self.state / "local-runs.jsonl"
        names = ("refs.after", "refs.accepted", "refs.diff")
        for name in names:
            self.write(self.run / name, b"old")
            self.write(self.root / "check" / name, b"new")

        def publish():
            return self.shell("""
                source <(sed -n '/^publish_diagnostics() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                reg_load
                RUN=$1 SRC=$1 CHECK_DIR=$2 RCLASS=''
                publish_diagnostics
            """, self.run, self.root / "check")

        def diagnostics():
            return [(p.stat().st_ino, p.read_bytes()) for p in (self.run / n for n in names)]

        before = diagnostics()
        self.write(out / "review--report.md", b"**BLOCKED**\n")
        man = out / "review--manifest.json"
        self.write(man, b'{"status":"DONE"}')
        for fields in ({}, {"class": "write\n"}, {"class": "unknown"}):
            self.write(registry, A.encode(dict(run=str(self.run), **fields)))
            result = publish()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(diagnostics(), before)
        self.register(**{"class": "read-only"})
        for data in (b'{"status":"DONE"}', b'{}', b'{', b'{"status":"DONE","status":"BLOCKED"}'):
            man.write_bytes(data)
            result = publish()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cannot inspect report", result.stderr)
            self.assertEqual(diagnostics(), before)
        man.write_bytes(b'{"status":"BLOCKED"}')
        for name in names:
            link = self.run / name
            link.unlink()
            link.hardlink_to(man)
            before = diagnostics()
            self.assertNotEqual(publish().returncode, 0)
            self.assertEqual(diagnostics(), before)
            link.unlink()
            self.write(link, b"old")
        for path in (man, None):
            if path is None:
                man.unlink()
            before = diagnostics()
            result = publish()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotEqual(diagnostics(), before)
            self.assertEqual([data for _, data in diagnostics()], [b"new"] * 3)


class Recovery(_AttemptCase):
    def legacy_write(self):
        saved = self.state / "runs" / self.store.id
        row = {"run": str(self.run), "base": "main", "class": "write", "repo": "fixture"}
        self.write(self.state / "local-runs.jsonl", A.encode(row))
        self.write(saved / "record.json", A.encode(row))
        refs = b"local refs/heads/main " + b"a" * 40 + b"\n"
        self.write(saved / "verified", refs)
        self.write(saved / "refs.before", refs)
        for root in (self.run, saved):
            self.write(root / "out/patches/1.patch", b"one")
        return saved, row

    def test_legacy_repeat_preserves_unapplied_collection(self):
        saved, row = self.legacy_write()
        stage = self.root / "stage"
        with self.locked():
            aside = saved.with_name(".retired." + self.store.id + ".ABC123")
            saved.rename(aside)
            self.assertIsNone(R.legacy_product(self.store, "verify"))  # no published save
            original = A.product_tree(aside)
            live = self.run / "out/patches/1.patch"
            live.unlink()
            result = self.shell("""
                source <(sed -n '/^legacy_product() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                saved_recover "${1##*/}" && legacy_product "$1" verify
            """, self.run, pass_fds=(7,))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("previous verified collection", result.stderr)
            self.assertEqual(A.product_tree(saved), original)
            self.write(live, b"two")
            with self.assertRaises(A.Refuse):
                R.legacy_product(self.store, "verify")
            self.write(live, b"one")
            self.write(stage / "out/patches/1.patch", b"two")
            with self.assertRaises(A.Refuse):
                R.legacy_product(self.store, "verify", str(stage))
            self.write(stage / "out/patches/1.patch", b"one")
            self.assertIsNone(R.legacy_product(self.store, "verify", str(stage)))
            self.assertEqual(A.product_tree(saved), original)
            for bad in (dict(row, repo="other"), dict(row, lifecycle=1)):
                self.write(saved / "record.json", A.encode(bad))
                with self.assertRaises(A.Refuse):
                    R.legacy_product(self.store, "verify")
            shutil.rmtree(saved)
            self.assertIsNone(R.legacy_product(self.store, "verify"))
            self.write(self.record, b"{}")
            with self.assertRaises(A.Refuse):
                R.legacy_product(self.store, "verify")

    def test_legacy_close_freezes_the_private_product(self):
        saved, row = self.legacy_write()
        registry = self.state / "local-runs.jsonl"
        with self.assertRaises((A.Refuse, OSError)):
            R.legacy_product(self.store, "close")
        with self.locked():
            self.assertIsNone(R.legacy_product(self.store, "verify"))
            for root in (self.run, saved):
                self.write(root / "applied", b"unexpected")
                with self.assertRaises(A.Refuse):
                    R.legacy_product(self.store, "close")
                (root / "applied").unlink()
            private = self.state / "apply" / (self.store.id + ".json")
            for status in ("started", "built", "done"):
                self.write(private, A.encode(dict(run=str(self.run), status=status, branch="agent/x", tip="b"*40)))
                for action in ("verify", "clean", "close"):
                    with self.subTest(status=status, action=action), self.assertRaises((A.Refuse, ValueError, OSError)):
                        R.legacy_product(self.store, action)
            private.unlink()
            self.assertIsNone(R.legacy_product(self.store, "close"))
            self.write(registry, A.encode(dict(row, closed="now", closed_by="applied-by-am")))
            self.assertIsNone(R.legacy_product(self.store, "clean"))
            original = A.product_tree(saved)
            self.write(self.run / "out/patches/2.patch", b"later")
            for action in ("verify", "clean", "close"):
                with self.assertRaises(A.Refuse):
                    R.legacy_product(self.store, action)
            self.assertEqual(A.product_tree(saved), original)
            shutil.rmtree(self.run)
            self.assertIsNone(R.legacy_product(self.store, "clean"))
            # A replacement made by pre-fix verification copied the closed row.
            self.write(saved / "record.json", registry.read_bytes())
            with self.assertRaises(A.Refuse):
                R.legacy_product(self.store, "clean")

    def test_legacy_apply_repeat_and_saved_only_authority(self):
        saved, row = self.legacy_write()
        private = self.state / "apply" / (self.store.id + ".json")
        applied = dict(run=str(self.run), schema=1, branch="agent/x", status="done", tip="b"*40,
                       base="a"*40, npatch=1, series=A.digest((A.digest(b"one") + "\n").encode()))
        self.write(private, A.encode(applied))
        marker = ("agent/x " + applied["tip"] + " now\n").encode()
        for root in (saved, self.run):
            self.write(root / "applied", marker)
        script = """
            source <(sed -n '/^legacy_product() {/,/^}/p; /^legacy_clean_product() {/,/^}/p;
                /^check_apply_merge() {/,/^}/p; /^save_run() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            RUN=$1 RCLASS=write CHECK_DIR=$2 nc=0
            reg_load
            rc=$3
            merged_tip() { [ -z "$3" ] || exit 99; printf '%s %s' "$1" "$2"; return "$rc"; }
            rewrite_hint() { :; }
            if [ "$3" = verify ]; then save_run "$RUN" "$CHECK_DIR/snapshot"
            else legacy_clean_product; fi
        """
        self.write(self.root / "snapshot", b"later refs")
        with self.locked():
            def call(action):
                return self.shell(script, self.run, self.root, action, pass_fds=(7,))

            inode = saved.stat().st_ino
            result = call("verify")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(saved.stat().st_ino, inode)
            self.assertEqual((saved / "verified").read_bytes(), b"later refs")
            original = A.product_tree(saved)
            plan = self.shell("""
                source <(sed -n '/^legacy_archive_tip() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                reg_load
                legacy_archive_tip "$1" main
            """, self.run)
            self.assertEqual((plan.returncode, plan.stdout.strip()), (0, applied["tip"]), plan.stderr)
            self.write(self.run / "out/patches/2.patch", b"later")
            self.assertNotEqual(call("verify").returncode, 0)
            self.assertEqual(A.product_tree(saved), original)
            (self.run / "out/patches/2.patch").unlink()
            for gone in (False, True):
                if gone:
                    shutil.rmtree(self.run)
                result = call("1")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("not merged", result.stderr)
                result = call("0")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, "fixture " + applied["tip"])
                self.assertEqual(A.product_tree(saved), original)
            for change in (dict(status="started"), dict(status="built"), dict(schema=2),
                           dict(run="other"), dict(base="c"*40), dict(npatch=True), dict(series="f"*64)):
                self.write(private, A.encode(dict(applied, **change)))
                with self.subTest(change=change), self.assertRaises((ValueError, A.Refuse)):
                    R.legacy_product(self.store, "clean")
            private.unlink()
            with self.assertRaises(A.Refuse):
                R.legacy_product(self.store, "clean")
            self.write(private, A.encode(applied))
            for name, bad in (("record.json", A.encode(dict(row, run="other"))),
                              ("applied", marker + marker), ("applied", marker.replace(b"agent/x", b"other")),
                              ("out/patches/1.patch", b"two")):
                path = saved / name
                old = path.read_bytes()
                path.write_bytes(bad)
                with self.subTest(name=name), self.assertRaises((ValueError, A.Refuse)):
                    R.legacy_product(self.store, "clean")
                path.write_bytes(old)
            self.assertEqual(A.product_tree(saved), original)

    def test_bulk_merge_timing_splits_only_actual_private_checks(self):
        cache = self.state / "verify.fixture"
        cache.mkdir(parents=True)
        tip = "b" * 40
        self.write(self.run / "applied", b"agent/reused " + b"a" * 40 + b" now\n")
        result = self.shell(r"""
            source <(sed -n '/^declare -A TM=/,/^# plain_v /p; /^check_apply_merge() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            BULK_DIR=$1 QARGI_SNAP_CACHE=$1 RUN=$2 expected=$3 auth=$4
            tm_now() { echo "$clock"; }
            reg_val() { printf -v "$1" fixture; }
            reg_json() { :; }
            reg_mark() { echo "$2 $3"; }
            python3() {
                [[ $2 == */merged.py && $3 == fixture && $4 == "$expected" && $# == 6 ]] || exit 97
                clock=$((clock + 250000))
                return "$verdict"
            }
            : > "$BULK_DIR/merged"
            TM_T=0 clock=100000
            tm_lap registry
            check_apply_merge null
            tm_collect
            echo "empty $(tm_text)"
            for verdict in 0 0; do
                (
                    TM=() TM_ORDER=() TM_T=0 clock=100000
                    check_apply_merge "$auth" || exit 98
                    tm_lap checks
                    clock=400000; tm_lap removal
                    clock=410000; tm_lap prune
                    tm_done clean_timings "$RUN"
                ) || exit 99
            done
            # A negative verdict is measured too, without a completed child.
            verdict=1
            merged_tip fixture "$expected" "" "$RUN" && exit 96
            CHECK_DIR='' TIMINGS=1 on_exit
        """, cache, self.run, tip, json.dumps(dict(branch="agent/reused", tip=tip)))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), [
            "empty registry=0.100s",
            "clean_timings checks=0.350s removal=0.050s prune=0.010s",
            "clean_timings checks=0.350s removal=0.050s prune=0.010s",
            "timings: runs=2 registry=0.100s merged=0.750s checks=0.200s removal=0.100s prune=0.020s"])

    def test_advice_requires_this_runs_private_tip(self):
        saved, row = self.legacy_write()
        applied = dict(run=str(self.run), branch="agent/x", status="done", tip="b"*40,
                       base="a"*40, npatch=1, series=A.digest((A.digest(b"one") + "\n").encode()))
        private = self.state / "apply" / (self.store.id + ".json")
        for root in (saved, self.run):
            self.write(root / "applied", ("agent/x " + applied["tip"] + " now\n").encode())

        def advice(rc=0):
            result = self.shell("""
                source <(sed -n '/^legacy_kept_line() {/,/^}/p; /^legacy_archive_tip() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                reg_load
                status=$2 expected=$3
                merged_tip() { [ "$2" = "$expected" ] || exit 97; [ -z "$3" ] || exit 98; return "$status"; }
                legacy_kept_line "$1"
            """, self.run, rc, applied["tip"])
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        self.assertNotIn("--discard", advice())
        self.write(private, A.encode(applied))
        confirmed = advice()
        self.assertIn("its work is merged", confirmed)
        self.assertIn("qargi local clean " + str(self.run) + " --discard", confirmed)
        self.assertIn(applied["tip"], advice(1))
        self.assertNotIn("--discard", advice(1))
        self.write(self.state / "local-runs.jsonl", A.encode(dict(row, closed="now", closed_by="applied-by-am")))
        self.assertNotIn("--discard", advice())
        private.unlink()
        self.assertNotIn("--discard", advice())
        for root in (saved, self.run):
            (root / "applied").unlink()
        manual = advice()
        self.assertIn("closed by hand", manual)
        self.assertIn("qargi local clean " + str(self.run) + " --discard", manual)

    def test_interrupted_legacy_branch_requires_the_owned_clean_base(self):
        saved, row = self.legacy_write()
        self.write(self.run / "refs.before", (saved / "refs.before").read_bytes())
        private = self.state / "apply" / (self.store.id + ".json")
        wt = self.state / ("apply-wt." + self.store.id + ".ABC123")
        wt.mkdir()
        base = "a" * 40
        record = dict(schema=1, run=str(self.run), status="started", branch="agent/x",
                      base=base, series=A.digest((A.digest(b"one") + "\n").encode()), pid=999999, ptoken="0")
        self.write(private, A.encode(record))
        script = """
            lib=$QARGI_TOOL/lib
            source <(sed -n '/^retry_legacy_start() {/,/^}/p; /^apply_resume() {/,/^}/p' "$lib/review.sh")
            RUN=$1 amark=$2 LC_SCHEMA=false BRANCH='' current=$3 held_path=$4 dirty=$5 mode=$6
            proc_alive() { return 1; }
            g() {
                case $1 in
                    rev-parse) echo "$current";;
                    check-ref-format) return 0;;
                    show-ref) [ -n "$current" ];;
                    worktree)
                        if [ "$2" = remove ]; then echo "$*"; return; fi
                        printf 'worktree /repo\\0HEAD %s\\0branch refs/heads/main\\0\\0' "$current"
                        if [ -n "$held_path" ]; then
                            printf 'worktree %s\\0HEAD %s\\0branch refs/heads/agent/x\\0\\0' "$held_path" "$current"
                        fi
                        [ "$mode" != failed ];;
                    *) echo "$*";;
                esac
            }
            git() {
                case $3 in
                    symbolic-ref) echo refs/heads/agent/x;;
                    rev-parse) echo "$current";;
                    ls-files)
                        if [ "$mode" = full ]; then printf 'H %090000d\\ns hidden\\n' 0
                        else echo "H tracked"; fi;;
                    status) echo "$dirty";;
                    *) exit 98;;
                esac
            }
            if [ "$mode" = full ]; then trap '' XFSZ; ulimit -f 0; retry_legacy_start agent/x "$current"
            else apply_resume; fi
        """
        with self.locked():
            def retry(cur=base, path=wt, dirty="", mode=""):
                return self.shell(script, self.run, private, cur, path, dirty, mode, pass_fds=(7,))

            def refused(*args):
                before = private.read_bytes()
                result = retry(*args)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                if args[-1:] == ("full",):
                    self.assertIn("cannot inspect index flags", result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertEqual(private.read_bytes(), before)

            refused("b" * 40, "")  # unrelated branch after start, before creation
            refused("b" * 40)      # advanced in the original worktree
            refused(base, "")
            refused(base, wt, "?? notes")
            with self.subTest("cannot feed the index inspection"):
                refused(base, wt, "", "full")
            with self.subTest("partial worktree list"):
                refused(base, wt, "", "failed")
            extra = wt.with_suffix(".XYZ123")
            extra.mkdir()
            with self.subTest("extra checkout"):
                refused()
            extra.rmdir()
            self.write(self.state / "local-runs.jsonl", A.encode(dict(row, closed="now")))
            refused()
            self.write(self.state / "local-runs.jsonl", A.encode(row))
            self.write(self.run / "out/patches/1.patch", b"two")
            refused()
            self.write(self.run / "out/patches/1.patch", b"one")
            result = retry()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), ["worktree remove " + str(wt),
                             "update-ref --no-deref -d refs/heads/agent/x " + base])
            self.assertFalse(private.exists())
            self.write(private, A.encode(record))
            with self.subTest("checkout left behind"):
                refused("", "")
            wt.rmdir()
            refused("", wt)
            refused("", "", "", "failed")
            result = retry("", "")
            self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)
            self.assertFalse(private.exists())
            self.write(private, A.encode(dict(record, status="built", tip="b" * 40, npatch=1)))
            self.assertEqual(R.resume_product(self.store, "built", "agent/x"), base)
            (saved / "out/patches/1.patch").write_bytes(b"different")
            with self.assertRaises(ValueError):
                R.resume_product(self.store, "built", "agent/x")

    def test_linked_retry_refuses_hidden_edits(self):
        repo = self.root / "repo"
        wt = self.state / ("apply-wt." + self.store.id + ".ABC123")

        def git(*args, cwd=repo):
            return subprocess.run([R.INSPECTION_GIT, *args], cwd=cwd, capture_output=True,
                                  text=True, check=True).stdout.strip()

        repo.mkdir()
        git("init", "-q")
        (repo / "tracked").write_text("original")
        git("add", "tracked")
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base")
        base = git("rev-parse", "HEAD")
        git("worktree", "add", "-qb", "agent/x", str(wt))
        marker = self.state / "apply" / (self.store.id + ".json")
        self.write(marker, b"started")

        def retry():
            return self.shell("""
                source <(sed -n '/^retry_legacy_start() {/,/^}/p' "$QARGI_TOOL/lib/review.sh")
                RUN=$1 amark=$2 BRANCH='' base=$3 repo=$4
                g() {
                    case "$1 $2" in
                        "worktree list"|show-ref*|rev-parse*) git -C "$repo" "$@";;
                        *) echo "$1";;
                    esac
                }
                retry_legacy_start agent/x "$base"
            """, self.run, marker, base, repo)

        for flag in ("assume-unchanged", "skip-worktree"):
            git("update-index", "--" + flag, "tracked", cwd=wt)
            (wt / "tracked").write_text("hidden edit")
            self.assertEqual(git("status", "--porcelain", cwd=wt), "")
            result = retry()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("index flags", result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertEqual(marker.read_bytes(), b"started")
            self.assertEqual((wt / "tracked").read_text(), "hidden edit")
            (wt / "tracked").write_text("original")
            git("update-index", "--no-" + flag, "tracked", cwd=wt)
        result = retry()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["worktree", "update-ref"])
        self.write(marker, b"started")
        git("checkout", "-q", "--detach", cwd=wt)
        git("branch", "-D", "agent/x")
        (wt / "tracked").write_text("independent")
        with self.subTest("detached edited checkout"):
            self.assertNotEqual(retry().returncode, 0)
            self.assertEqual(marker.read_bytes(), b"started")
        result = self.shell("""
            source <(sed -n '/^apply_tmp_rm() {/,/^}/p; /^apply_state_drop() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            apply_state_drop "$1"
        """, self.run)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(marker.read_bytes(), b"started")
        self.assertEqual((wt / "tracked").read_text(), "independent")
        wt.rename(self.root / "moved")
        self.assertNotEqual(retry().returncode, 0)
        self.assertEqual(marker.read_bytes(), b"started")

    def test_diagnostic_preflight_and_same_directory_staging(self):
        check = self.root / "check"
        names = ("refs.after", "refs.accepted", "refs.diff")
        for name in names:
            self.write(check / name, b"new")
            self.write(self.run / name, b"old")

        def publish():
            return self.shell("""
                source <(sed -n '/^publish_diagnostics() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                RUN=$1 SRC=$1 CHECK_DIR=$2 RCLASS=write LC_SCHEMA=true
                publish_diagnostics
            """, self.run, check, pass_fds=(7,))

        with self.locked():
            self.prepare()
            self.register(**{"class": "write"})
            out = self.run / "out/manifest.json"
            self.write(out, b"{}")
            saved = A.save_product(self.store, b"refs")
            old = A.product_tree(saved)
            out.write_bytes(b"changed")
            result = publish()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("OUT changed", result.stderr)
            self.assertEqual(A.product_tree(saved), old)
            out.write_bytes(b"{}")
            last = self.run / names[-1]
            last.unlink()
            for create in (lambda: last.symlink_to("missing"), lambda: os.mkfifo(last), last.mkdir):
                create()
                self.assertNotEqual(publish().returncode, 0)
                self.assertEqual((self.run / names[0]).read_bytes(), b"old")
                last.rmdir() if last.is_dir() else last.unlink()
            self.write(last, b"old")
            with mock.patch.object(R.os, "fsync", side_effect=[None, None, OSError("interrupted")]):
                with self.assertRaises(OSError):
                    R.publish_diagnostics(self.run, check)
            self.assertEqual([(self.run / n).read_bytes() for n in names], [b"old"] * 3)
            self.assertEqual(list(self.run.glob(".refs.*")), [])
            result = publish()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([(self.run / n).read_bytes() for n in names], [b"new"] * 3)

    def test_write_diagnostics_preserve_links_and_refused_products(self):
        saved, row = self.legacy_write()
        check = self.root / "check"
        names = ("refs.after", "refs.accepted", "refs.diff")
        for name in names:
            self.write(check / name, b"new")
            self.write(self.run / name, b"old")

        def publish(refs=""):
            return self.shell("""
                source <(sed -n '/^publish_diagnostics() {/,/^}/p; /^legacy_product() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                RUN=$1 SRC=$1 CHECK_DIR=$2 RCLASS=write LC_SCHEMA=false QARGI_VERIFY_REFS_ONLY=$3
                publish_diagnostics
            """, self.run, check, refs, pass_fds=(7,))

        with self.locked():
            for target in (self.run / "out/patches/1.patch", saved / "out/patches/1.patch", self.run / "applied"):
                self.write(target, b"one")
                alias = self.run / names[-1]
                alias.unlink()
                alias.hardlink_to(target)
                for refs in ("", "1"):
                    self.assertNotEqual(publish(refs).returncode, 0)
                    self.assertTrue(alias.samefile(target))
                    self.assertEqual((self.run / names[0]).read_bytes(), b"old")
                alias.unlink()
                self.write(alias, b"old")
            (self.run / "applied").unlink()
            private = self.state / "apply" / (self.store.id + ".json")
            self.write(private, A.encode(dict(run=str(self.run), status="started")))
            self.assertNotEqual(publish().returncode, 0)
            private.unlink()
            self.write(self.state / "local-runs.jsonl", A.encode(dict(row, closed="now")))
            self.assertNotEqual(publish().returncode, 0)
            self.assertEqual([(self.run / n).read_bytes() for n in names], [b"old"] * 3)
            self.assertEqual(publish("1").returncode, 0)

    def test_snapshot_and_compare_propagate_partial_failures(self):
        self.write(self.run / "refs.before", b"local refs/heads/main old\n")
        cache = self.state / "verify.cache"
        cache.mkdir(parents=True)
        script = r"""
            source <(sed -n '/^drop_tool_refs()/,/^snapshot() {/p; /^compare() {/,/^}/p;
                /^check_run() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            declare -A PMC=([x]='') ORC=()
            LC_SCHEMA=false RUN_REPO=fixture RUN_URL='' QARGI_SNAP_CACHE=$3 failure=$2
            tm_lap() { :; }
            on_exit() { :; }
            run_record() { :; }
            reg_val() { cls=write; }
            journal_repo() { :; }
            journal_warn_bad() { :; }
            owned_declared() { return 1; }
            plain_main_fill() { :; }
            declare -A JSTEPS=()   # explains nothing
            journal_steps() { [ "$failure" != journal ] || { JSTEPS[local refs/heads/main]=x; return 3; }; }
            git() {
                if [ "$3" = remote ]; then return 2; fi
                echo "local refs/heads/main new"
                [ "$failure" != refs ] || return 143
            }
            if [ "$failure" = keys ]; then
                sort() { if [ "$1" = -u ]; then return 143; fi; command sort "$@"; }
            elif [ "$failure" = input ]; then
                drop_tool_refs() { command cat; return 143; }
            elif [ "$failure" = cache ]; then
                cat() { echo partial; return 143; }
            elif [ "$failure" = url ]; then
                timeout() { echo partial; return 143; }
                RUN_URL=fixture RUN_CRED=''
                url_key() { echo fixture; }
            fi
            check_run "$1"
        """
        for failure, expected in (("refs", 3), ("url", 3), ("drift", 2), ("cache", 3),
                                  ("keys", 3), ("input", 3), ("journal", 3), ("drift", 2)):
            result = self.shell(script, self.run, failure, cache)
            self.assertEqual(result.returncode, expected, (failure, result.stderr))
            if failure in ("refs", "url"):
                self.assertEqual(list(cache.iterdir()), [])
        self.write(self.run / "refs.before", b"local refs/heads/main new\n")
        result = self.shell(script, self.run, "same", cache)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_compare_input_and_diagnostic_failures(self):
        script = r"""
            source <(sed -n '/^compare() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            declare -A PMC=([x]='')
            owned_declared() { return 1; }
            plain_main_fill() { :; }
            journal_warn_bad() { :; }
            declare -A JSTEPS=()
            journal_steps() { :; }   # explains nothing
            git() { return 143; }
            drop_tool_refs() { cat; }
            if [ "$1" = keys ]; then
                sort() { command sort "$@" && printf 'local refs/heads/%090000d\n' 0; }
            fi
            trap '' XFSZ
            ulimit -f 0
            compare "" "$2" "$3" strict
        """
        before, after = self.root / "before", self.root / "after"
        for mode in ("before", "after", "keys", "symbolic"):
            with self.subTest(mode=mode):
                ref = b"local refs/remotes/origin/HEAD " if mode == "symbolic" else b"local refs/heads/main "
                self.write(before, (ref + b"old\n") * (5000 if mode == "before" else 1))
                self.write(after, (ref + b"new\n") * (5000 if mode == "after" else 1))
                result = self.shell(script, mode, before, after)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(result.stdout, "")


class Cleanup(_AttemptCase):
    def test_nested_registration_preserves_both_roots_even_on_discard(self):
        with self.locked(), mock.patch.dict(os.environ, QARGI_RUN_TMP=str(self.root)):
            tmp = self.store.make_tmp(str(self.root))
            self.store.init(b"refs", epoch=10, base="main", base_sha="a" * 40, tmp=tmp)
            self.register(tmpdir=tmp["path"])
            registry = self.state / "local-runs.jsonl"
            parent = registry.read_bytes()
            other = dict(run=str(self.root / "qargi.Xyz789"), project="other", base="feature/b", closed="1")
            alias = self.root / "alias"
            alias.symlink_to(self.run / "missing")
            child = self.run / "nested/qargi.Xyz789"
            self.write(child / "out/report.md", b"keep")
            external = Path(tmp["path"])
            self.write(external / "keep", b"scratch")
            for foreign in (dict(other, run=str(child)), dict(other, run=str(external / "qargi.Xyz789")),
                            dict(other, tmpdir=str(self.run)), dict(other, tmpdir=str(alias / "gone/child")),
                            dict(other, tmpdir=str(external)), dict(other, tmpdir=str(external / "child"))):
                with self.subTest(foreign=foreign):
                    self.write(registry, parent + A.encode(foreign))
                    with self.assertRaisesRegex(A.Refuse, "nested run hold"):
                        self.store.clean_check(discard=True)
                    with self.assertRaisesRegex(A.Refuse, "nested run hold.*preserve.*inspect"):
                        self.store.clean_begin(discard=True)
                    self.assertIsNone(self.store.clean_pending())
                    self.assertEqual((child / "out/report.md").read_bytes(), b"keep")
                    self.assertEqual((external / "keep").read_bytes(), b"scratch")
            sibling = dict(other, tmpdir=str(external) + "-sibling")
            self.write(registry, parent + A.encode(sibling) + A.encode(dict(run=str(child), cleaned="1")))
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            self.store.clean_work()
            self.assertFalse(self.run.exists() or external.exists())

    def test_plain_cleanup_rechecks_all_rows_before_staging(self):
        with self.locked():
            self.prepare()
            self.store.clean_begin()
            registry = self.state / "local-runs.jsonl"
            parent = registry.read_bytes()
            child = dict(run=str(self.run / "qargi.Xyz789"))
            self.write(registry, parent + A.encode(child) + A.encode(dict(child, cleaned="1")))
            with self.assertRaisesRegex(A.Refuse, "nested run hold"):
                self.store.clean_stage()
            self.assertTrue(self.record.is_file())
            self.write(registry, parent + parent)
            with self.assertRaisesRegex(A.Refuse, "ambiguous.*preserve.*inspect"):
                self.store.clean_stage()
            self.assertTrue(self.record.is_file())

    def test_interrupted_cleanup_rechecks_original_and_staged_names(self):
        with self.locked():
            self.prepare()
            row = self.store.clean_begin(discard=True)
            self.store.clean_stage()
            registry = self.state / "local-runs.jsonl"
            parent = registry.read_bytes()
            tomb = Path(self.store._work_tomb(row["work"]["run"], row["identity"]))
            self.write(self.run / "out/live", b"keep")
            self.run.rename(tomb)
            for phase in ("source", "staged"):
                row["phase"] = "staged"
                row["work"]["run"]["phase"] = phase
                self.store._clean_commit(row)
                for root in (self.run, tomb):
                    self.write(registry, parent + A.encode(dict(run=str(root / "qargi.Xyz789"))))
                    with self.assertRaisesRegex(A.Refuse, "nested run hold"):
                        self.store.clean_work()
                    self.assertEqual((tomb / "out/live").read_bytes(), b"keep")
            self.write(registry, parent)
            remove = subprocess.run

            def locked_remove(*args, **kwargs):
                with open(str(registry) + ".lock") as probe, self.assertRaises(BlockingIOError):
                    fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return remove(*args, **kwargs)

            with mock.patch.object(A.subprocess, "run", side_effect=locked_remove) as rm:
                self.store.clean_work()
                rm.assert_called_once()
            self.assertFalse(tomb.exists())

    def test_removal_needs_complete_path_evidence(self):
        with self.locked():
            self.prepare()
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            registry = self.state / "local-runs.jsonl"
            parent = registry.read_bytes()
            loop = self.root / "loop"
            loop.symlink_to(loop)
            for bad in (b"{private\n", b'{"run":"/one","run":"/two"}\n', A.encode({}),
                        A.encode(dict(run=str(loop))), A.encode(dict(run="/other", tmpdir=[])),
                        A.encode(dict(run="/other", cleaned=True))):
                self.write(registry, parent + bad)
                with self.assertRaisesRegex(A.Refuse, "preserve.*inspect"):
                    self.store.clean_work()
                self.assertTrue(self.run.is_dir())

    def test_cleanup_rechecks_external_tomb_before_removing_live_output(self):
        with self.locked(), mock.patch.dict(os.environ, QARGI_RUN_TMP=str(self.root)):
            tmp = self.store.make_tmp(str(self.root))
            self.store.init(b"refs", epoch=10, base="main", base_sha="a" * 40, tmp=tmp)
            self.register(tmpdir=tmp["path"])
            self.store.clean_begin(discard=True)
            self.store.clean_stage()
            row = self.store.clean_pending()
            del row["discard"], row["kept"]
            self.store._clean_commit(row)
            tomb = Path(self.store._work_tomb(row["work"]["tmp"], row["identity"]))
            Path(tmp["path"]).rename(tomb)
            self.write(tomb / "child/report", b"keep")
            self.write(self.run / "out/late", b"live")
            self.register(tmpdir=tmp["path"], cleaned="1")
            registry = self.state / "local-runs.jsonl"
            self.write(registry, registry.read_bytes() + A.encode(dict(run=str(tomb / "child"))))
            with self.assertRaisesRegex(A.Refuse, "nested run hold"):
                self.store.clean_finish()
            self.assertEqual((tomb / "child/report").read_bytes(), b"keep")
            self.assertEqual((self.run / "out/late").read_bytes(), b"live")
            self.assertEqual(self.store.clean_pending(), row)

    def test_legacy_discard_cannot_remove_foreign_tmp(self):
        _, row, _ = self.applied_checkout()
        tmp = self.root / "qargi-run.Abc123"
        self.write(tmp / "keep", b"keep")
        row["tmpdir"] = str(tmp)
        foreign = dict(run=str(self.root / "qargi.Xyz789"), tmpdir=str(tmp / "nested"))
        registry = self.state / "local-runs.jsonl"
        self.write(registry, A.encode(row) + A.encode(foreign))
        result = subprocess.run([ROOT / "lib/local.sh", "clean", self.run, "--discard"],
                                env=dict(os.environ, QARGI_RUN_TMP=str(self.root)),
                                capture_output=True, text=True, timeout=60)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("nested run hold", result.stderr)
        self.assertEqual((tmp / "keep").read_bytes(), b"keep")
        self.assertFalse((self.run / "refs.after").exists())
        self.assertTrue(self.run.is_dir())
        self.assertFalse(self.store.registry().get("cleaned"))

    def legacy_clean(self, *args, state=None):
        return subprocess.run([ROOT / "lib/local.sh", "clean", *args], cwd=self.root,
                              env=dict(os.environ, QARGI_STATE=state or str(self.state)),
                              capture_output=True, text=True, timeout=60)

    def test_legacy_clean_normalizes_state_for_live_and_saved_roots(self):
        _, row, _ = self.applied_checkout()
        registry = self.state / "local-runs.jsonl"
        saved = self.state / "runs" / self.store.id
        for state, root in ((str(self.state) + "/", self.run), ("./state/", saved)):
            with self.subTest(state=state):
                if root == saved:
                    self.run.rename(self.root / "gone")
                foreign = dict(run=str(self.root / "qargi.Xyz789"), tmpdir=str(root / "nested"))
                self.write(root / "nested/keep", b"keep")
                self.write(registry, A.encode(row) + A.encode(foreign))
                result = self.legacy_clean(self.run, "--discard", state=state)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("nested run hold", result.stderr)
                self.assertEqual((root / "nested/keep").read_bytes(), b"keep")
                self.assertEqual(registry.read_bytes(), A.encode(row) + A.encode(foreign))
        self.write(registry, A.encode(row))
        result = self.legacy_clean(self.run, "--discard", state="state")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(saved.exists())

    def test_legacy_clean_removes_saved_copy_after_removing_cwd(self):
        self.applied_checkout()
        saved = self.state / "runs" / self.store.id
        result = subprocess.run([ROOT / "lib/local.sh", "clean", self.run, "--discard"],
                                cwd=self.run, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2, result.stderr)   # from the directory of a run the call is a member's
        self.assertIn("member-lead-verb", result.stderr)
        self.assertTrue(self.run.exists() and saved.exists())
        result = subprocess.run([ROOT / "lib/local.sh", "clean", self.run, "--discard"],
                                cwd=saved, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.run.exists())
        self.assertFalse(saved.exists())

    def test_relative_removal_still_requires_cwd(self):
        with contextlib.chdir(self.run):
            self.run.rmdir()
            self.assertEqual(A.removal_roots([str(self.state)]), {str(self.state)})
            with self.assertRaises(FileNotFoundError):
                A.removal_roots(["relative"])

    def test_removal_roots_resolve_parent_but_never_a_replaced_leaf(self):
        alias = self.root / "alias"
        alias.symlink_to(self.run)
        leaf = self.run / "saved"
        leaf.symlink_to(leaf)
        path = alias / "saved"
        self.assertEqual(A.removal_roots([os.path.relpath(path) + "/"]), {str(path), str(leaf)})

    def test_legacy_clean_accepts_trailing_slash_state(self):
        self.applied_checkout()
        result = self.legacy_clean(self.run, "--discard", state=str(self.state) + "/")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.run.exists())
        self.assertFalse((self.state / "runs" / self.store.id).exists())

    def retired_copy(self):
        self.state.mkdir(mode=0o700)
        saved = self.state / "runs" / self.store.id
        aside = saved.with_name(".retired." + self.store.id + ".ABC123")
        self.write(aside / "out/qargi.Xyz789/report.md", b"keep")
        self.write(aside / "verified", b"refs")
        row = {"run": str(self.run), "started": "2020-01-01T00:00:00Z", "class": "write"}
        self.write(aside / "record.json", A.encode(row))
        self.write(self.state / "local-runs.jsonl", A.encode(row))
        return saved, aside

    def test_legacy_recovery_protects_both_names_on_retry_and_stale_clean(self):
        saved, aside = self.retired_copy()
        self.run.rmdir()
        registry = self.state / "local-runs.jsonl"
        owner = registry.read_bytes()
        before = A.product_tree(aside)
        for root in (aside, saved):
            child = str(root / "out/qargi.Xyz789")
            for foreign in (dict(run=child), dict(run=str(self.root / "other"), tmpdir=child)):
                rows = owner + A.encode(foreign)
                self.write(registry, rows)
                for args in ((self.run,), (self.run, "--discard"),
                             ("--stale", "7", "--scratch", self.root, "--yes")):
                    with self.subTest(root=root, foreign=foreign, args=args):
                        result = self.legacy_clean(*args, state="./state/")
                        self.assertNotEqual(result.returncode, 0, result.stdout)
                        self.assertIn("nested run hold", result.stderr)
                        self.assertFalse(saved.exists())
                        self.assertEqual(A.product_tree(aside), before)
                        self.assertEqual(registry.read_bytes(), rows)
        self.write(registry, owner)
        result = self.legacy_clean("--stale", "7", "--scratch", self.root, "--yes")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("never applied", result.stdout)
        self.assertEqual(A.product_tree(saved), before)
        self.assertFalse(aside.exists())

    def test_live_discard_preserves_retired_copy_and_respects_busy_lock_first(self):
        saved, aside = self.retired_copy()
        before = A.product_tree(aside)
        registry = self.state / "local-runs.jsonl"
        rows = registry.read_bytes() + A.encode(dict(run=str(aside / "out/qargi.Xyz789")))
        self.write(registry, rows)
        with self.locked():
            result = self.legacy_clean(self.run, "--discard")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("lock", result.stderr)
            self.assertNotIn("nested run hold", result.stderr)
        result = self.legacy_clean(self.run, "--discard")
        self.assertIn("nested run hold", result.stderr)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.run.is_dir())
        self.assertEqual(A.product_tree(aside), before)
        self.assertFalse(saved.exists())
        self.assertEqual(registry.read_bytes(), rows)

    def test_legacy_recovery_holds_registry_lock_at_rename(self):
        saved, aside = self.retired_copy()
        before = A.product_tree(aside)
        with self.locked():
            result = self.shell("""
                mv() {
                    flock -n -E 42 "$DA_STATE/local-runs.jsonl.lock" true
                    [ "$?" = 42 ] || return 1
                    command mv "$@"
                }
                saved_recover "${1##*/}"
            """, self.run, pass_fds=(7,))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(A.product_tree(saved), before)
        self.assertFalse(aside.exists())

    def applied_checkout(self, *, lifecycle=False):
        repo = self.root / "repo"
        repo.mkdir()

        def git(*args):
            return subprocess.run([R.INSPECTION_GIT, *args], cwd=repo, check=True,
                                  text=True, capture_output=True).stdout.strip()

        git("init", "-qb", "main")
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base", "--allow-empty")
        sha = git("rev-parse", "HEAD")
        shutil.copytree(repo, self.run / "clone")
        saved = self.state / "runs" / self.store.id
        row = {"run": str(self.run), "base": "main", "class": "write", "repo": str(repo),
               "answers": {"runs": {"owned_refs": ["refs/heads/runtime-*"]}}}
        if lifecycle:
            with self.locked():
                self.store.init(f"local refs/heads/main {sha}\n".encode(), epoch=10, base="main", base_sha=sha)
            row["lifecycle"] = 1
        self.write(self.state / "local-runs.jsonl", A.encode(row))
        if not lifecycle:
            self.write(saved / "record.json", A.encode(row))
            self.write(saved / "source-head", sha.encode())
        self.write(self.run / "repo.path", str(repo).encode())
        self.write(self.run / "ability", b"build")
        private = self.state / "apply" / (self.store.id + ".json")
        self.write(private, A.encode(dict(run=str(self.run), branch="agent/x", status="done", tip=sha)))
        for root in ((self.run,) if lifecycle else (saved, self.run)):
            self.write(root / "applied", ("agent/x " + sha + " now\n").encode())
            self.write(root / "out/manifest.json", b"{}")
            for name in ("refs.before", "verified"):
                self.write(root / name, ("local refs/heads/main " + sha + "\n").encode())
        return git, row, private

    def test_stale_lifecycle_without_compatibility_markers(self):
        repo = self.root / "repo"
        repo.mkdir()

        def git(*args):
            return subprocess.run([R.INSPECTION_GIT, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                   *args], cwd=repo, check=True, text=True, capture_output=True).stdout.strip()

        git("init", "-qb", "main")
        git("commit", "-qm", "base", "--allow-empty")
        merged = git("rev-parse", "main")
        unmerged = git("commit-tree", "-p", "main", "-m", "other", "main^{tree}")
        registry = self.state / "local-runs.jsonl"
        rows, saved = [], {}
        for n, case in enumerate(("merged", "closed", "unapplied", "conflict", "unmerged")):
            run = self.root / ("qargi.%06d" % n)
            run.mkdir(mode=0o700)
            store = A.Store(run)
            with self.locked(store):
                store.init(b"lead refs\n", epoch=10, base="main", base_sha="a"*40)
                row = {"run": str(run), "class": "write", "lifecycle": 1, "repo": str(repo),
                       "base": "main", "started": "2020-01-01T00:00:00Z"}
                rows.append(row)
                self.write(registry, b"".join(map(A.encode, rows)))
                self.write(run / "out/patches/1.patch", b"one")
                saved[case] = Path(A.save_product(store, b"refs"))
                if case == "closed":
                    row["closed"] = "2020-01-02T00:00:00Z"
                elif case != "unapplied":
                    mail = b"other" if case == "conflict" else b"one"
                    record = dict(F.applied(str(run)), tip=unmerged if case == "unmerged" else merged,
                                  series=A.digest((A.digest(mail) + "\n").encode()))
                    self.write(self.state / "apply" / (store.id + ".json"), A.encode(record))
                self.assertFalse((saved[case] / "applied").exists())
            shutil.rmtree(run)
        result = subprocess.run([ROOT / "lib/local.sh", "clean", "--stale", "7", "--scratch", self.root, "--yes"],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("cleaned 2 run(s), kept 3", result.stdout)
        self.assertIn("never applied", result.stdout)
        self.assertIn("saved series does not match the completed apply", result.stdout)
        self.assertNotIn("qargi-refusal/1 ", result.stdout)
        records = [json.loads(line.split(" ", 1)[1]) for line in result.stderr.splitlines()
                   if line.startswith("qargi-refusal/1 ")]
        self.assertEqual([record["code"] for record in records], ["clean-apply-unmerged"])
        self.assertIn(unmerged, next(line for line in result.stdout.splitlines()
                                     if line.startswith(f"kept {self.root}/{saved['unmerged'].name}: ")))
        cleaned = {Path(row["run"]).name for row in map(json.loads, registry.read_bytes().splitlines())
                   if row.get("cleaned")}
        self.assertEqual(cleaned, {saved["merged"].name, saved["closed"].name})
        for case, path in saved.items():
            if case in ("closed", "merged"):
                self.assertFalse(path.exists())
            else:
                self.assertEqual((path / "out/patches/1.patch").read_bytes(), b"one")

    def test_legacy_plan_times_only_actual_private_checks(self):
        git, _, private = self.applied_checkout()
        tip = git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                  "commit-tree", "-p", "main", "-m", "unmerged", "main^{tree}")
        self.write(private, A.encode(dict(run=str(self.run), branch="agent/x", status="done", tip=tip)))
        for root in (self.run, self.state / "runs" / self.store.id):
            self.write(root / "applied", ("agent/x " + tip + " now\n").encode())
        cmd = [ROOT / "lib/local.sh", "clean", "--applied", "--legacy", "--scratch", self.root]
        for timed, marker in ((False, True), (True, True), (True, False)):
            if not marker:
                (self.run / "applied").unlink()
            result = subprocess.run(cmd + (["--timings"] if timed else []),
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual("1 applied and not merged" in result.stdout, marker, result.stdout)
            lines = [line for line in result.stdout.splitlines() if line.startswith("timings:")]
            self.assertEqual(len(lines), int(timed), result.stdout)
            if timed:
                phase = r"\d+\.\d{3}s"
                self.assertRegex(lines[0], "^timings: registry=" + phase + (" merged=" + phase if marker else "") + "$")
            self.assertTrue((self.run / "clone").is_dir())

    def test_close_advice_follows_private_tip(self):
        git, row, private = self.applied_checkout(lifecycle=True)
        original = git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                       "commit-tree", "-p", "main", "-m", "original", "main^{tree}")
        branch = "agent/x"
        git("branch", branch, original)
        apply = dict(run=str(self.run), branch=branch, status="done", tip=original)
        self.write(private, A.encode(apply))
        marker = self.run / "applied"
        self.write(marker, b"agent/poisoned " + b"a" * 40 + b" now\n")
        journal = self.state / "ref-journal.jsonl"
        entry = dict(repo=row["repo"] + "/.git", ref="refs/heads/agent/x", verb="review:apply", new=original)
        self.write(journal, A.encode(entry))

        def close():
            before = private.read_bytes() if private.exists() else None
            result = subprocess.run([ROOT / "lib/local.sh", "close", self.run, "--applied-by-am"],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertTrue((self.run / "clone").is_dir())
            self.assertEqual(private.read_bytes() if private.exists() else None, before)
            self.assertEqual(json.loads((self.state / "local-runs.jsonl").read_bytes()), row)
            self.assertNotIn("agent/poisoned", result.stderr)
            return result.stderr

        self.assertIn("feature merge NAME agent/x", close())
        later = git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "commit-tree", "-p", "main", "-m", "later", "main^{tree}")
        git("branch", "-f", branch, later)
        self.assertIn(f"ref record --rewrite {branch} {original} {later}", close())
        self.write(journal, A.encode(entry) + A.encode(dict(entry, new=git("rev-parse", "main"))))
        for marker_only in (False, True):
            if marker_only:
                private.unlink()
            output = close()
            self.assertIn("without private" if marker_only else original, output)
            self.assertNotRegex(output, "merge that branch|feature merge|branch -f|ref record --rewrite")
        self.write(private, A.encode(dict(apply, tip=git("rev-parse", "main"))))
        self.assertIn("qargi local clean " + str(self.run), close())

    def test_bulk_advice_follows_private_tip(self):
        git, row, private = self.applied_checkout()
        tip = git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                  "commit-tree", "-p", "main", "-m", "original", "main^{tree}")
        self.write(private, A.encode(dict(run=str(self.run), branch="agent/x", status="done", tip=tip)))
        for root in (self.run, self.state / "runs" / self.store.id):
            self.write(root / "applied", ("agent/x " + tip + " now\n").encode())
        git("branch", "agent/x", "main")
        journal = self.state / "ref-journal.jsonl"
        entry = dict(repo=row["repo"] + "/.git", ref="refs/heads/agent/x", verb="review:apply", new=tip)
        self.write(journal, A.encode(entry))

        def clean(*args):
            result = subprocess.run([ROOT / "lib/local.sh", "clean", *args], capture_output=True,
                                    text=True, timeout=30)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertTrue(private.exists())
            return result.stdout + result.stderr

        self.assertIn("ref record --rewrite agent/x " + tip, clean(self.run))
        # Even a same-tree replacement must not get the old run's rewrite advice.
        self.write(journal, A.encode(entry) + A.encode(dict(entry, new=git("rev-parse", "main"))))
        git("branch", "-f", "agent/x", git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                                          "commit-tree", "-p", "main", "-m", "later", "main^{tree}"))
        for drift in (False, True):
            if drift:
                git("branch", "unexpected")
            with self.subTest(drift=drift):
                output = clean("--applied", "--scratch", self.root)
                self.assertEqual("legacy run, refs changed" in output, drift)
                self.assertIn("merge of applied tip " + tip + " is unconfirmed", output)
                self.assertNotIn("feature merge NAME", output)
                self.assertNotIn("ref record --rewrite", output)
                self.assertNotIn("clean " + str(self.run) + " --discard", output)

    def test_ownership_queries_distinguish_absence_from_bad_input(self):
        for extra, status in (({}, 1), ({"answers": []}, 3), ({"answers": {"runs": False}}, 3)):
            self.write(self.state / "local-runs.jsonl", A.encode(dict(run=str(self.run), repo="fixture", **extra)))
            result = self.shell("""
                source <(sed -n '/^owned_declared() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                declare -A ODC=()
                reg_load
                reg_record "$1" && owned_declared
            """, self.run)
            self.assertEqual(result.returncode, status, (extra, result.stderr))
        tool = ["python3", "-I", ROOT / "lib/owned_refs.py"]
        ref = "refs/heads/runtime-one"
        patterns = ["refs/heads/rel*", "refs/heads/runtime-*"]
        valid = {"runs": {"owned_refs": patterns}}
        for answers, declared, status in (
                ({}, "no", 1), ({"runs": None, "repo": {"long_lived": None}}, "no", 1),
                ({"runs": {"owned_refs": None}}, "no", 1), ({"runs": {"owned_refs": []}}, "no", 1),
                (valid, "yes", 0), (dict(valid, repo={"long_lived": ["runtime-one"]}), "yes", 1),
                ([], "", 3), (None, "", 3), ({"runs": False}, "", 3),
                ({"runs": {"owned_refs": "bad"}}, "", 3),
                ({"runs": {"owned_refs": patterns + [1]}}, "", 3),
                (dict(valid, repo=[]), "", 3), (dict(valid, repo={"long_lived": False}), "", 3),
                (dict(valid, repo={"long_lived": [None]}), "", 3)):
            for args, code, output in ((["declared"], 3 if status == 3 else 0, declared),
                                       (["match", "-", ref], status, patterns[1] if status == 0 else ""),
                                       (["match", "-", ref, "--explicit"], 3 if status == 3 else 0,
                                        {0: patterns[1], 1: "no", 3: ""}[status])):
                with self.subTest(answers=answers, args=args):
                    result = subprocess.run(tool + args, input=json.dumps(answers), text=True, capture_output=True)
                    self.assertEqual((result.returncode, result.stdout.strip()), (code, output), result.stderr)

    def test_archive_child_requires_complete_comparison(self):
        import legacy_runs
        git, row, private = self.applied_checkout()
        git("branch", "agent/accepted")
        git("branch", "unexpected")
        archive = Path(legacy_runs.archive(str(self.state), str(self.run), json.dumps(row))[0])
        original = archive.read_bytes(), private.read_bytes()
        stamp = subprocess.run([sys.executable, "-I", ROOT / "lib/run_archive.py", "stamp", "--gen", "out", self.run / "out",
                                "--gen", "saved", self.state / "runs" / self.store.id], check=True, capture_output=True, text=True).stdout.strip()
        cache = self.state / "verify.cache"
        cache.mkdir()
        shim = self.root / "inject"
        self.write(shim, br"""
            if [ "$1" = verify ] && [ "${QARGI_VERIFY_REFS_ONLY:-}" = 1 ]; then
                python3() {
                    if [ "${3:-}" = match ]; then
                        case $FAULT in
                            matcher) return 143 ;;
                            startup) return 1 ;;
                            empty) return 0 ;;
                            closed) command python3 "$@" 0<&-; return ;;
                            unreadable) command python3 "$@" 0>/dev/null; return ;;
                            json) command python3 "$@" <<<'{'; return ;;
                            schema) command python3 "$@" <<<'{"runs":{"owned_refs":false}}'; return ;;
                        esac
                    elif [ "$FAULT" = declaration ] && [ "${3:-}" = declared ]; then
                        command python3 "$@" <<<'{"runs":[]}'; return
                    fi
                    command python3 "$@"
                }
                echo() {
                    if [ "$FAULT" = write ] && [[ $* == "branch created,"* ]]; then return 1; fi
                    builtin echo "$@"
                }
                cat() {
                    if [ "$FAULT" = read ] && [[ ${1:-} == */refs.diff ]]; then return 1; fi
                    command cat "$@"
                }
                sed() {
                    if [ "$FAULT" = accepted ] && [[ ${2:-} == */refs.accepted ]]; then return 1; fi
                    command sed "$@"
                }
            fi
        """)
        for fault in ("matcher", "startup", "empty", "closed", "unreadable", "json", "schema",
                      "declaration", "write", "read", "accepted", "none"):
            env = dict(os.environ, QARGI_ARCHIVE_RUN=str(self.run), QARGI_ARCHIVE_STAMP=stamp, QARGI_SNAP_CACHE=str(cache),
                       BASH_ENV=str(shim), FAULT=fault)
            result = subprocess.run([ROOT / "lib/local.sh", "clean", self.run, "--discard"],
                                    env=env, capture_output=True, text=True, timeout=30)
            if fault == "none":
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("refs/heads/unexpected", result.stdout)
                self.assertFalse(self.run.exists())
            else:
                self.assertNotEqual(result.returncode, 0, (fault, result.stdout, result.stderr))
                if fault in ("closed", "unreadable", "json", "schema", "declaration"):
                    self.assertIn("cannot read ownership answers", result.stderr, fault)
                if fault in ("matcher", "startup", "empty", "closed", "unreadable", "json", "schema", "declaration"):
                    self.assertIn("clean-refs-unknown", result.stderr, fault)
                self.assertTrue((self.run / "clone").is_dir())
                self.assertEqual((archive.read_bytes(), private.read_bytes()), original)
                self.assertEqual(json.loads((self.state / "local-runs.jsonl").read_bytes()), row)

    def test_archived_observation_never_starts_diagnostic_replacement(self):
        import legacy_runs
        names = ("refs.after", "refs.accepted", "refs.diff")
        for name in names:
            self.write(self.root / "check" / name, b"new")
        for blocked in (*names, None):
            with self.subTest(blocked=blocked):
                for name in names:
                    path = self.run / name
                    if path.is_dir():
                        path.rmdir()
                    path.unlink(missing_ok=True)
                    if name == blocked:
                        path.mkdir()
                    else:
                        self.write(path, b"archived")
                args = str(self.state), str(self.run), "{}"
                archive = Path(legacy_runs.archive(*args)[0])
                before = archive.stat().st_ino, archive.read_bytes()
                result = self.shell("""
                    source <(sed -n '/^publish_diagnostics() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                    RUN=$1 SRC=$1 CHECK_DIR=$2 RCLASS=write QARGI_VERIFY_REFS_ONLY=1
                    mv() { exit 99; }
                    publish_diagnostics
                """, self.run, self.root / "check")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(legacy_runs.archive(*args)[0], str(archive))
                self.assertEqual((archive.stat().st_ino, archive.read_bytes()), before)
                archive.unlink()


class PublicationRecovery(_ReportCase):
    def legacy_package(self):
        self.package_report(1)
        registry = self.state / "local-runs.jsonl"
        row = {"run": str(self.run), "base": "feature/example", "class": "read-only"}
        self.write(registry, A.encode(row))
        self.write(self.run / "refs.before", b"local refs/heads/feature/example " + b"a"*40 + b"\n")
        snapshot = self.root / "snapshot"
        self.write(snapshot, b"previous refs")
        saved = self.state / "runs" / self.run.name
        return registry, row, snapshot, saved

    def test_legacy_save_preserves_own_live_run(self):
        saved = self.state / "runs" / self.run.name
        for live in (saved, saved / "scratch" / self.run.name):
            with self.subTest(live=live):
                self.run = live
                registry, row, _, _ = self.legacy_package()
                sentinel = live / "clone/keep"
                self.write(sentinel, b"uncollected work")
                before = A.product_tree(saved)
                result = self.legacy_save()
                self.assertTrue(sentinel.exists(), result.stdout + result.stderr)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("preserve RUN and TMP", result.stderr)
                self.assertEqual(A.product_tree(saved), before)
                self.assertEqual(registry.read_bytes(), A.encode(row))
                self.assertFalse((saved / "verified").exists())
                self.assertEqual(list(saved.parent.iterdir()), [saved])
                shutil.rmtree(saved)

    def test_legacy_save_preserves_own_registered_tmp(self):
        registry, row, snapshot, saved = self.legacy_package()
        alias = self.root / "alias"
        alias.symlink_to(saved / "tmp")
        row["tmpdir"] = str(alias)
        self.write(registry, A.encode(row))
        self.write(saved / "tmp/keep", b"temporary work")
        before = A.product_tree(saved)
        result = self.legacy_save()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("preserve RUN and TMP", result.stderr)
        self.assertEqual(A.product_tree(saved), before)
        self.assertEqual(registry.read_bytes(), A.encode(row))

        # Recovery must not move TMP away from its registered name before
        # the replacement check sees it.
        aside = saved.with_name(f".retired.{saved.name}.ABC123")
        saved.rename(aside)
        row["tmpdir"] = str(aside / "tmp")
        self.write(registry, A.encode(row))
        result = self.legacy_save()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("preserve RUN and TMP", result.stderr)
        self.assertFalse(saved.exists())
        self.assertEqual(A.product_tree(aside), before)
        self.assertEqual(registry.read_bytes(), A.encode(row))

        # An internal TMP outside the destination permits normal publication.
        (aside / "tmp").rename(self.run / "tmp")
        row["tmpdir"] = str(self.run / "tmp")
        self.write(registry, A.encode(row))
        result = self.legacy_save()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((saved / "verified").read_bytes(), snapshot.read_bytes())
        self.assertEqual((self.run / "tmp/keep").read_bytes(), b"temporary work")

    def test_legacy_save_requires_owner_even_without_overlap(self):
        registry, _, _, saved = self.legacy_package()
        # The cached row still permits staging after the registration disappears.
        result = self.legacy_save(': > "$DA_STATE/local-runs.jsonl"')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("cannot inspect registered RUN and TMP paths", result.stderr)
        self.assertFalse(saved.exists())
        self.assertEqual(registry.read_bytes(), b"")

    def test_legacy_save_preserves_nested_registrations_and_pin(self):
        registry, _, snapshot, saved = self.legacy_package()
        owner = registry.read_bytes()
        child = saved / "out/qargi.Xyz789"
        alias = self.root / "alias"
        alias.symlink_to(child)
        other = dict(run=str(self.root / "qargi.Other1"), project="other", tmpdir=str(alias))
        self.write(registry, owner + A.encode(other))
        result = self.legacy_save()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("nested run hold", result.stderr)
        self.assertFalse(saved.exists())
        self.assertEqual(registry.read_bytes(), owner + A.encode(other))

        self.write(registry, owner)
        result = self.legacy_save()
        self.assertEqual(result.returncode, 0, result.stderr)
        owner = registry.read_bytes()
        self.assertEqual(json.loads(owner)["report_scan_sha256"], A.digest((saved / "report-scan.json").read_bytes()))
        self.write(child / "keep", b"other run")
        snapshot.write_bytes(b"new refs")
        before = A.product_tree(saved)
        for foreign in (dict(run=str(child)), other):
            with self.subTest(foreign=foreign):
                rows = owner + A.encode(foreign)
                self.write(registry, rows)
                result = self.legacy_save()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("nested run hold", result.stderr)
                self.assertEqual(A.product_tree(saved), before)
                self.assertEqual(registry.read_bytes(), rows)
                self.assertEqual(list(saved.parent.iterdir()), [saved])

    def test_legacy_save_checks_stage_and_fallback_names(self):
        registry, _, snapshot, saved = self.legacy_package()
        result = self.legacy_save()
        self.assertEqual(result.returncode, 0, result.stderr)
        owner = registry.read_bytes()
        snapshot.write_bytes(b"new refs")
        before = A.product_tree(saved)
        for prefix in ("save", "retired"):
            with self.subTest(prefix=prefix):
                target = saved.with_name(f".{prefix}.{saved.name}.ABC123")
                rows = owner + A.encode(dict(run=str(target / "out/qargi.Xyz789")))
                self.write(registry, rows)
                result = self.legacy_save("""
                    dir_exchange() { return 3; }
                    mktemp() {
                        case ${!#} in
                            */.save.*|*/.retired.*)
                                local name=${!#}
                                name=${name%XXXXXX}ABC123
                                if [ "$1" = -d ]; then mkdir -m 700 "$name" || return 1; fi
                                echo "$name" ;;
                            *) command mktemp "$@" ;;
                        esac
                    }
                """)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("nested run hold", result.stderr)
                self.assertEqual(A.product_tree(saved), before)
                self.assertEqual(registry.read_bytes(), rows)
                if prefix == "save":
                    self.assertEqual((target / "verified").read_bytes(), b"new refs")
                    self.assertTrue((target / "report-scan.json").is_file())
                    shutil.rmtree(target)
                else:
                    self.assertFalse(target.exists())

    def test_legacy_publication_holds_registry_through_rollback_and_removal(self):
        registry, _, snapshot, saved = self.legacy_package()
        sibling = (json.dumps(dict(run=str(self.root / "qargi.Other1"), keep=1)) + "\n").encode()
        self.write(registry, registry.read_bytes() + sibling)
        result = self.legacy_save()
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = registry.read_bytes()
        self.assertTrue(rows.endswith(sibling))
        events = self.state / "events"
        hook = """
            probe() {
                local rc=0
                flock -n -E 42 "$DA_STATE/local-runs.jsonl.lock" true || rc=$?
                echo "$1 $rc" >> "$DA_STATE/events"
            }
            python3() {
                if [ "${FUNCNAME[1]}" = dir_exchange ]; then
                    probe exchange
                    [ "$fallback" = 0 ] || return 3
                elif [ "${3:-}" = stage ]; then probe stage; fi
                command python3 "$@"
            }
            mv() {
                if [ "${!#}" = "$DA_STATE/local-runs.jsonl" ]; then
                    probe pin
                    [ "$fail_pin" = 0 ] || return 1
                else probe rename; fi
                command mv "$@"
            }
            rm() {
                if [ "${FUNCNAME[1]}" = remove_tree ]; then probe remove; fi
                command rm "$@"
            }
        """
        for fallback in (0, 1):
            for fail in (1, 0):
                with self.subTest(fallback=fallback, fail=fail):
                    events.write_text("")
                    previous = (saved / "verified").read_bytes()
                    snapshot.write_bytes(previous + b" newer")
                    result = self.legacy_save(hook + f"fallback={fallback} fail_pin={fail}")
                    self.assertEqual(result.returncode, fail, result.stderr)
                    self.assertEqual((saved / "verified").read_bytes(), previous if fail else snapshot.read_bytes())
                    self.assertEqual(list(saved.parent.iterdir()), [saved])
                    self.assertEqual(registry.read_bytes(), rows)
                    trace = events.read_text().splitlines()
                    expected = ["stage 0", "exchange 42"]
                    # The native exchange can also report unsupported.
                    if fallback or "rename 42" in trace:
                        expected += ["rename 42"] * 2 + ["pin 42"] + ["rename 42"] * (1 + fail)
                    else:
                        expected += ["pin 42"] + ["exchange 42"] * fail
                    self.assertEqual(trace, expected + ["remove 42"])

    def test_legacy_pin_write_failure_rolls_back_the_save(self):
        registry, row, snapshot, saved = self.legacy_package()
        fail_pin = """
            mv() {
                if [ "${!#}" = "$DA_STATE/local-runs.jsonl" ]; then return 1; fi
                command mv "$@"
            }
        """
        result = self.legacy_save(fail_pin)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("legacy report generation was not recorded", result.stderr)
        self.assertEqual(json.loads(registry.read_bytes()), row)
        self.assertEqual(list(saved.parent.iterdir()), [])

        result = self.legacy_save()
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = (saved / "report-scan.json").read_bytes()
        pin = json.loads(registry.read_bytes())["report_scan_sha256"]
        self.assertEqual(pin, A.digest(receipt))
        snapshot.write_bytes(b"new refs")
        for exchange in ("", "dir_exchange() { return 3; }"):
            with self.subTest(exchange=exchange):
                result = self.legacy_save(fail_pin + exchange)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("legacy report generation was not recorded", result.stderr)
                self.assertEqual(json.loads(registry.read_bytes())["report_scan_sha256"], pin)
                self.assertEqual(list(saved.parent.iterdir()), [saved])
                self.assertEqual((saved / "report-scan.json").read_bytes(), receipt)
                self.assertEqual((saved / "verified").read_bytes(), b"previous refs")
        shutil.rmtree(self.run)
        self.check_report(saved / "out")

    def test_legacy_repeat_stage_survives_interruption_before_pin_update(self):
        import report_scan
        self.package_report(1)
        row = {"run": str(self.run), "base": "feature/example", "class": "read-only"}
        saved = self.state / "runs" / self.run.name
        stage = saved.with_name("stage")
        self.write(self.run / "refs.before", b"local refs/heads/feature/example " + b"a"*40 + b"\n")
        saved.mkdir(mode=0o700, parents=True)
        shutil.copytree(self.run / "out", saved / "out")
        row["report_scan_sha256"] = report_scan.legacy(row, str(saved), stage=True)
        self.write(self.state / "local-runs.jsonl", A.encode(row))
        receipt = saved / report_scan.FILE
        original = receipt.read_bytes()
        stage.mkdir(mode=0o700)
        shutil.copytree(self.run / "out", stage / "out")

        receipt.write_bytes(A.encode(dict(json.loads(original), generation="0"*32)))
        with self.assertRaisesRegex(A.Refuse, "unaccepted legacy report generation"):
            report_scan.legacy(row, str(stage), stage=True)
        receipt.write_bytes(original)
        manifest = stage / "out/manifest.json"
        data = manifest.read_bytes()
        manifest.write_bytes(A.encode(dict(json.loads(data), task="changed")))
        with self.assertRaisesRegex(A.Refuse, "changed since verification"):
            report_scan.legacy(row, str(stage), stage=True)
        manifest.write_bytes(data)

        # Either directory must work with the original pin if publication stops here.
        pin = report_scan.legacy(row, str(stage), stage=True)
        self.assertEqual(pin, row["report_scan_sha256"])
        self.assertEqual((stage / report_scan.FILE).read_bytes(), original)
        saved.rename(saved.with_name("previous"))
        stage.rename(saved)
        shutil.rmtree(self.run)
        report_scan.legacy(row, str(saved))
        self.check_report(saved / "out")

    def test_legacy_report_is_bound_to_registry_after_loss(self):
        import report_scan
        self.package_report(1)
        row = dict(run=str(self.run), base="feature/example")
        saved = self.state / "runs" / self.run.name
        saved.mkdir(mode=0o700, parents=True)
        shutil.copytree(self.run / "out", saved / "out")
        self.write(self.run / "refs.before", b"local refs/heads/feature/example " + b"a"*40 + b"\n")
        receipt = saved / report_scan.FILE
        self.write(self.run / report_scan.FILE, b"member receipt")
        self.write(saved / "out" / report_scan.FILE, b"member receipt")
        dispatch = self.run / "dispatch.json"
        original = dispatch.read_bytes()
        dispatch.unlink()
        with self.assertRaises(FileNotFoundError):
            report_scan.legacy(row, str(saved), stage=True)
        old_dispatch = json.loads(original)
        del old_dispatch["report_attempt"]
        old_dispatch["started"] = R.PE.now(10)
        dispatch.write_bytes(A.encode(old_dispatch))
        row["report_scan_sha256"] = report_scan.legacy(row, str(saved), stage=True)
        self.assertEqual(json.loads(receipt.read_bytes())["attempt"], R.PE.now(10))
        self.write(self.state / "local-runs.jsonl", A.encode(row))
        self.assertEqual((saved / "refs.before").read_bytes(), (self.run / "refs.before").read_bytes())
        live = self.run / "out"
        self.check_report(live)
        self.linked_output(self.run)
        dispatch.unlink()
        self.check_report(live, 1)
        man = json.loads((live / "manifest.json").read_bytes())
        del man["run"]["packaged_by"]
        self.write(live / "manifest.json", A.encode(man))
        self.write(live / "report.md", b"DONE\n# Findings\nNone\n# Checked\nRead\nverdict: accept\n")
        self.check_report(live, 1, "--lead")
        self.write(dispatch, A.encode(old_dispatch))
        self.check_report(live, 1)
        self.package_report(2)
        self.check_report(live, 1, "--lead")
        # Even a consistent substitution sharing the historical start must fail.
        old_dispatch["report_sha256"] = A.digest((live / "report.md").read_bytes())
        self.write(dispatch, A.encode(old_dispatch))
        self.check_report(live, 1)
        stage = self.state / "runs" / "stage"
        stage.mkdir(mode=0o700)
        shutil.copytree(live, stage / "out")
        with self.assertRaisesRegex(A.Refuse, "changed since verification"):
            report_scan.legacy(row, str(stage), stage=True)
        shutil.rmtree(self.run)
        self.check_report(saved / "out")
        self.nested_report(saved)
        self.assertNotIn(b"private", receipt.read_bytes())
        old = receipt.read_bytes()
        for wrong in (dict(attempt=True), dict(generation=1), dict(attempt="bad"), dict(secret_scan=None)):
            receipt.write_bytes(A.encode(dict(json.loads(old), **wrong)))
            self.write(self.state / "local-runs.jsonl", A.encode(dict(row, report_scan_sha256=A.digest(receipt.read_bytes()))))
            self.check_report(saved / "out", 1, "--lead")
        self.write(self.state / "local-runs.jsonl", A.encode(row))
        receipt.write_bytes(old.replace(b"pass 1", b"pass 2"))
        self.check_report(saved / "out", 1)
        receipt.write_bytes(old)
        self.write(self.state / "local-runs.jsonl", A.encode(dict(row, report_scan_sha256="0"*64)))
        self.check_report(saved / "out", 1)


class _OutcomeCase(_AttemptCase):
    FACTS = dict(seconds=1800,
                 launched=dict(runtime="fake", model="fake-model-1", effort="high", usage_rule=True, usage_model=True,
                               client=dict(version="tool-cli 1.2.3", pin="1.2.3")),
                 usage=dict(events=2, tokens={"input_tokens": 100, "output_tokens": 20}, model="model-a", cut=False))

    def outcome_run(self, secret="", **registry):
        """A run with a failed and a successful attempt, verified and applied."""
        record = self.prepare()
        record["prepared"]["request"] = F.request(R.PR.BINDINGS)
        record["attempts"][0]["dispatch"] = F.dispatch("failed", "2026-01-01T00:00:00Z", "2026-01-01T00:05:00Z")
        self.store._commit(record)
        self.row = dict(command_request=1, project="demo", ability="build", profile="build", runtime="fake", model="fake-alias",
                        started="2025-12-31T23:00:00Z", slug="example-change", **{"class": "write"})
        self.row.update(registry)
        self.register(**self.row)
        record = self.store.begin(self.store.gate_pending(b"gate refs\n", epoch=20), b"gate refs\n")
        # the second attempt has the facts the runner records; the first began before it recorded them
        record["attempts"][1]["dispatch"] = dict(F.dispatch("ok", "2026-01-01T01:00:00Z", "2026-01-01T01:30:00Z"), **self.FACTS)
        self.store._commit(record)
        saved = self.saved(2)
        self.write(saved / "out" / "manifest.json", json.dumps(F.manifest(secret)).encode())
        self.store.verified(b"accepted refs\n")
        for root in (self.run, saved):
            self.write(root / "out/patches/1.patch", b"fixture")
        applied = F.applied(str(self.run), secret)
        applied["series"] = A.digest((A.digest(b"fixture") + "\n").encode())
        self.write(self.state / "apply" / (self.store.id + ".json"), A.encode(applied))
        (self.run / "task.md").write_text(F.TASK_TEXT + " " + secret)
        return self.store.show()

    def outcome_expected(self, record, **changed):
        expected = {
            "version": 2, "run": "qargi.Abc123", "slug": "example-change", "role": "build", "class": "write",
            "project": "demo", "profile": "build", "runtime": "fake", "mode": "command", "asked_model": "fake-alias", "asked_effort": None,
            "prepared": "2025-12-31T23:00:00Z", "repo_profile": None, "medium": None,
            "base": {"branch": "feature/example", "commit": "a" * 40}, "final_commit": "b" * 40,
            "requested": {"model": "fake-model-1", "effort": "high"},
            "observed": {"model": "model-a", "effort": None},
            "attempts": [{"n": 1, "outcome": "failed", "started": "2026-01-01T00:00:00Z", "ended": "2026-01-01T00:05:00Z",
                          "seconds": None, "launched": None, "usage": None},
                         dict({"n": 2, "outcome": "ok", "started": "2026-01-01T01:00:00Z", "ended": "2026-01-01T01:30:00Z"},
                              **self.FACTS)],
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


class Attempts(_ReportCase):
    def test_read_only_patches_cannot_bypass_report_checks(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "read-only"})
            live = self.external_report()
            saved = Path(A.save_product(self.store, b"observed")) / "out"
        for out in (live, saved):
            self.write(out.parent / "class", b"write")
            self.check_report(out)
            self.write(out / "patches/0001-example.patch", b"not mail")
            for status in ("DONE", "BLOCKED"):
                self.write(out / "manifest.json", A.encode(dict(status=status, commits=[])))
                for path, args in ((out.parent, ()), (out, ("--lead",))):
                    with self.subTest(path=path, status=status, args=args):
                        error = self.check_report(path, 1, *args)
                        self.assertIn("read-only run", error)
                        self.assertIn("patches", error)
                        self.assertNotIn("no subject", error)

    def test_invalid_inventory_cannot_fall_back_to_a_valid_report(self):
        out = self.external_report()
        self.write(self.run / "ability", b"review")
        patches = out / "patches"
        patches.mkdir()
        self.check_report(out)
        patch = patches / "0001-example.patch"
        patch.touch()
        self.assertIn("read-only run", self.check_report(out, 1))
        patch.unlink()
        hidden = patches / ".hidden.patch"
        hidden.touch()
        self.assertIn("hidden patch", self.check_report(out, 1, "--lead"))
        hidden.unlink()
        patches.rmdir()
        patches.symlink_to(self.root)
        self.assertIn("patches is a link", self.check_report(out, 1, "--lead"))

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

    def test_unpublished_dispatch_cannot_become_external(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "read-only"})
            self.store.begin(self.store.gate_pending(b"refs", epoch=20), b"refs", report_scan_required=True)
            child = dict(token="1", ppid=os.getpid(), pgid=12345)
            probe = A.process
            with mock.patch.object(A, "process", side_effect=lambda pid: child if pid == 12345 else probe(pid)):
                self.store.member(12345)
            with mock.patch.object(A, "group_alive", return_value=False):
                record = self.store.end("ok")
            dispatch = self.run / "dispatch.json"
            self.write(dispatch, A.encode(dict(outcome="ok", secret_scan="secret-scan pass 0 commits, 0 allowed")))
            out = self.external_report()
            for historical in (False, True):
                if historical:
                    del record["attempts"][-1]["dispatch"]["report_scan_required"]
                    self.store._commit(record)
                self.check_report(out, 1, "--lead")
                with self.assertRaisesRegex(A.Refuse, "no private report scan"):
                    A.save_product(self.store, b"refs")
                dispatch.unlink(missing_ok=True)
                self.check_report(out, 1, "--lead")
                with self.assertRaisesRegex(A.Refuse, "no private report scan"):
                    A.save_product(self.store, b"refs")
                self.assertFalse((self.state / "runs" / self.store.id).exists())
                self.assertIsNone(self.store.show()["attempts"][-1]["verified"])
            # An explicitly unscanned command path still accepts an ordinary report.
            record["attempts"][-1]["dispatch"]["report_scan_required"] = False
            self.store._commit(record)
            self.check_report(out)
            self.check_report(Path(A.save_product(self.store, b"refs")))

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

    def test_merge_verdicts_follow_private_tips_across_branch_reuse(self):
        import run_state
        repo = self.root / "repo"

        def git(*args):
            return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()

        repo.mkdir()
        git("init", "-qb", "main")
        tree = subprocess.check_output(["git", "-C", repo, "mktree"], input=b"").decode().strip()

        def commit(message):
            return git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit-tree", tree, "-m", message)

        old, new = commit("older"), commit("newer")
        for name, tip in (("agent/x", new), ("main", new), ("agent/old", old),
                          ("worktree-bridge-old", old), ("runtime-old", old)):
            git("update-ref", "refs/heads/" + name, tip)
        other = self.root / "qargi.New123"
        other.mkdir(mode=0o700)
        rows = []
        for run, tip in ((self.run, old), (other, new)):
            store = A.Store(run)
            with self.locked(store):
                store.init(b"refs", epoch=10, base="feature/example", base_sha="a"*40)
            rows.append(dict(run=str(run), repo=str(repo), base="feature/example", lifecycle=1,
                             slug=run.name, ability="build", answers={"runs": {"owned_refs": ["refs/heads/runtime-*"]}}))
            self.write(run / "ability", b"build")
            self.write(run / "refs.before", b"refs")
            self.write(self.state / "apply" / (run.name + ".json"),
                       A.encode(dict(run=str(run), branch="agent/x", status="done", tip=tip)))
        registry = self.state / "local-runs.jsonl"
        self.write(registry, b"".join(map(A.encode, rows)))
        journal = self.state / "ref-journal.jsonl"
        entry = dict(repo=str(repo / ".git"), ref="refs/heads/agent/x", verb="review:apply")
        self.write(journal, A.encode(dict(entry, new=old)) + A.encode(dict(entry, new=new)))

        def check(expected):
            opens = run_state.open_runs(str(self.state), str(repo), "")
            self.assertEqual([x[0] for x in opens], [] if expected == "yes" else [str(self.run)])
            if opens:
                self.assertEqual(opens[0].private_tip, old)
            result = subprocess.run([ROOT / "lib/local.sh", "list", "--json"], capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([(x["applied"], x["merged"]) for x in json.loads(result.stdout)["runs"]],
                             [("yes", expected), ("yes", "yes")])
            result = self.shell("""
                source <(sed -n '/^check_apply_merge() {/,/^}/p; /^merged_tip() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                RUN=$1
                reg_load
                BASH_ARGV0="$QARGI_TOOL/lib/local.sh"
                bulk_dir() { :; }
                rewrite_hint() { :; }
                check_apply_merge "$2"
            """, self.run, private.read_text())
            self.assertEqual(result.returncode, int(expected != "yes"), result.stderr)
            if expected != "yes":
                self.assertIn(old[:12], result.stderr)

        private = self.state / "apply" / (self.run.name + ".json")
        self.write(self.run / "applied", f"agent/x {new} now\n".encode())
        check("no")
        (self.run / "applied").unlink()
        check("no")
        self.run.rename(self.root / "aside")
        other.rename(self.root / "other")
        check("no")
        del rows[0]["lifecycle"]
        self.write(registry, b"".join(map(A.encode, rows)))
        Path(self.store.path).rename(self.root / "aside-state")
        check("no")
        with journal.open("ab") as stream:
            stream.write(A.encode(dict(entry, verb="ref:rewrite", old=old, new=new)))
        check("yes")

    def test_cleanup_checks_write_product_without_a_clone_count(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "write"})
            saved = self.saved(1)
            for root in (self.run, saved):
                (root / "out/patches").mkdir(parents=True)
            self.store.verified(b"accepted refs\n")
            self.store.clean_check()  # genuine empty collection
            live, copy = [root / "out/patches/1.patch" for root in (self.run, saved)]
            for target in (live, copy):
                self.write(target, b"one")
                with self.assertRaisesRegex(A.Refuse, "never applied"):
                    self.store.clean_check()
                target.unlink()
            self.write(live, b"one")
            self.write(copy, b"one")
            self.register(**{"class": "write", "closed": "now"})
            self.store.clean_check()
            self.write(live, b"two")
            with self.assertRaisesRegex(A.Refuse, "live patches"):
                self.store.clean_check()
            self.write(live, b"one")
            self.register(**{"class": "write"})
            private = self.state / "apply" / (self.store.id + ".json")
            valid = dict(F.applied(str(self.run)), series=A.digest((A.digest(b"one") + "\n").encode()))
            for gone in (False, True):
                if gone:
                    shutil.rmtree(self.run)
                for change in (dict(status="built"), dict(status="started"), dict(npatch=True),
                               dict(base="c"*40), dict(series="f"*64)):
                    self.write(private, A.encode(dict(valid, **change)))
                    with self.subTest(gone=gone, change=change), self.assertRaises((A.Refuse, ValueError)):
                        self.store.clean_check()
                self.write(private, A.encode(valid))
                self.store.clean_check()
                copy.write_bytes(b"different")
                with self.assertRaises((A.Refuse, ValueError)):
                    self.store.clean_check()
                self.store.clean_check(discard=True)
                copy.write_bytes(b"one")

    def test_plain_resume_proves_each_surviving_patch_without_run_or_apply(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "write"})
            saved = self.saved(1)
            retained = Path(self.store.path) / "a1.saved.1"
            for root in (self.run, saved, retained):
                for name in ("one", "two"):
                    self.write(root / ("out/patches/" + name + ".patch"), name.encode())
            self.store.verified(b"verified")
            private = self.state / "apply" / (self.store.id + ".json")
            hashes = "".join(A.digest(data) + "\n" for data in (b"one", b"two"))
            applied = dict(F.applied(str(self.run)), npatch=2, series=A.digest(hashes.encode()))
            self.write(private, A.encode(applied))
            self.run.rename(self.root / "aside")
            self.store.clean_begin()
            intent = self.state / "attempts" / self.store.clean_name

            def check(root):
                mail = root / "out/patches/two.patch"
                before = intent.read_bytes()
                self.assertEqual(R.lifecycle_product(self.store, None)["tip"], applied["tip"])
                mail.write_bytes(b"changed")
                with self.assertRaisesRegex(A.Refuse, "changed patches"):
                    R.lifecycle_product(self.store, None)
                self.assertEqual(mail.read_bytes(), b"changed")
                self.assertEqual(intent.read_bytes(), before)
                mail.write_bytes(b"two")
                added = mail.with_name("extra.patch")
                added.write_bytes(b"two")
                with self.assertRaisesRegex(A.Refuse, "changed patches"):
                    R.lifecycle_product(self.store, None)
                added.unlink()

            check(saved)
            self.store.clean_stage()
            self.store.clean_work()
            saved = saved.with_name(".clean." + saved.name)
            retained = Path(self.store.path + ".clean") / retained.name
            check(saved)
            check(retained)
            self.assertEqual(json.loads(private.read_bytes()), applied)
            self.register(**{"class": "write", "cleaned": "now"})
            self.write(private, A.encode(dict(applied, tip="c"*40)))
            with self.assertRaisesRegex(A.Refuse, "apply evidence"):
                R.lifecycle_product(self.store, None)
            private.unlink()
            check(saved)
            pending = self.store.clean_pending()
            pending["phase"] = "deleting"
            self.store._clean_commit(pending)
            (saved / "attempt").unlink()
            for root in (saved, retained):
                (root / "out/patches/one.patch").unlink()
                check(root)
            mail = retained / "out/patches/two.patch"
            mail.write_bytes(b"late")
            with self.assertRaisesRegex(A.Refuse, "changed patches"):
                self.store.clean_finish()
            self.assertEqual(mail.read_bytes(), b"late")
            self.assertTrue(saved.exists())
            mail.write_bytes(b"two")
            saved.rename(self.root / "removed")
            check(retained)
            self.store.clean_finish()
            self.assertFalse(intent.exists())

    def test_resume_with_and_without_an_inventory(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "write"})
            saved = self.saved(1)
            for root in (self.run, saved):
                self.write(root / "out/patches/one.patch", b"one")
            self.store.verified(b"verified")
            private = self.state / "apply" / (self.store.id + ".json")
            applied = dict(F.applied(str(self.run)), series=A.digest((A.digest(b"one") + "\n").encode()))
            self.write(private, A.encode(applied))
            self.store.clean_begin()
            self.store.clean_stage()
            pending = self.store.clean_pending()
            item = pending["work"]["run"]
            live = Path(self.store._work_tomb(item, pending["identity"]))
            self.run.rename(live)
            item["phase"] = "staged"
            self.store._clean_commit(pending)
            mail = live / "out/patches/one.patch"
            mail.write_bytes(b"new")
            with self.assertRaisesRegex(A.Refuse, "changed patches"):
                R.lifecycle_product(self.store, str(live))
            mail.unlink()
            self.assertEqual(R.lifecycle_product(self.store, str(live))["tip"], applied["tip"])
            self.store.clean_work()
            pending = self.store.clean_pending()
            del pending["product"]  # a prior intent still has the complete private apply
            self.store._clean_commit(pending)
            self.assertEqual(R.lifecycle_product(self.store, None), applied)
            pending["phase"] = "deleting"
            self.store._clean_commit(pending)
            saved = saved.with_name(".clean." + saved.name)
            (saved / "attempt").unlink()
            self.assertEqual(R.lifecycle_product(self.store, None), applied)
            mail = saved / "out/patches/one.patch"
            mail.write_bytes(b"late")
            with self.assertRaisesRegex(ValueError, "series"):
                R.lifecycle_product(self.store, None)
            private.unlink()
            with self.assertRaisesRegex(A.Refuse, "missing private"):
                R.lifecycle_product(self.store, None)
            self.assertEqual(mail.read_bytes(), b"late")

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

    # ---- attempt facts: the launch at begin, the runner's seconds and the reported usage at end (in process only) ----
    LAUNCHED = dict(runtime="rt-a", model="model-a", effort="high", usage_rule=True, usage_model=True, client=dict(version=None, pin="1.2.3"))
    USAGE = {"events": 2, "tokens": {"tokens_in": 2000, "tokens_out": 450}}

    def dispatched(self, launched=LAUNCHED, n=0):
        """Begin an attempt with launched and record a member that has gone; the dispatch is left for end."""
        refs = b"gate %d\n" % n
        self.store.begin(self.store.gate_pending(refs, epoch=20 + n), refs, launched=launched)
        child = dict(token="1", ppid=os.getpid(), pgid=12345)
        probe = A.process
        with mock.patch.object(A, "process", side_effect=lambda pid: child if pid == 12345 else probe(pid)):
            self.store.member(12345)

    def ended(self, outcome="ok", scan=None, facts=None):
        with mock.patch.object(A, "group_alive", return_value=False):
            self.store.end(outcome, scan, facts)
        return self.store.show()["attempts"][-1]["dispatch"]

    def test_attempt_facts_round_trip_from_begin_to_end(self):
        with self.locked():
            self.prepare()
            self.dispatched()
            d = self.store.show()["attempts"][-1]["dispatch"]
            self.assertEqual(d["launched"], self.LAUNCHED)
            self.assertNotIn("seconds", d)
            self.assertNotIn("usage", d)
            d = self.ended(facts=dict(seconds=12.7, usage=dict(self.USAGE, model="model-a-2026"), forged=False, client_version="tool-cli 1.2.3"))
            self.assertEqual(d["seconds"], 12)
            self.assertEqual(d["usage"], {"events": 2, "tokens": {"tokens_in": 2000, "tokens_out": 450}, "model": "model-a-2026", "cut": False})
            self.assertEqual(d["launched"], dict(self.LAUNCHED, client=dict(version="tool-cli 1.2.3", pin="1.2.3")))
            self.assertEqual(json.loads(self.record.read_bytes())["attempts"][-1]["dispatch"], d)

    def test_a_record_without_attempt_facts_and_a_crash_between_begin_and_end_stay_valid(self):
        with self.locked():
            self.prepare()
            self.store.begin(self.store.gate_pending(b"gate", epoch=20), b"gate")
            child = dict(token="1", ppid=os.getpid(), pgid=12345)
            probe = A.process
            with mock.patch.object(A, "process", side_effect=lambda pid: child if pid == 12345 else probe(pid)):
                self.store.member(12345)
            d = self.ended(facts=dict(seconds=5, usage=self.USAGE))
            self.assertEqual(set(d), {"started", "runner", "member", "ended", "outcome", "seconds"})   # no launch fact: usage is not taken
            # a runner that dies after begin (before member, then after member, before end) leaves a record that validates; reconcile ends it lost
            for member in (False, True):
                record = self.store.begin(self.store.gate_pending(b"gate %d" % member, epoch=21 + member), b"gate %d" % member, launched=self.LAUNCHED)
                if member:
                    with mock.patch.object(A, "process", side_effect=lambda pid: child if pid == 12345 else probe(pid)):
                        self.store.member(12345)
                    with mock.patch.object(A, "process", return_value=None), mock.patch.object(A, "group_alive", return_value=False):
                        self.store.reconcile()
                    d = self.store.show()["attempts"][-1]["dispatch"]
                    self.assertEqual((d["outcome"], d["launched"]), ("lost", self.LAUNCHED))
                    self.assertFalse({"seconds", "usage"} & set(d))
                else:
                    self.assertEqual(self.store.show()["attempts"][-1]["dispatch"]["launched"], self.LAUNCHED)
                    with mock.patch.object(A, "group_alive", return_value=False):
                        self.store.end("not-started", None, dict(seconds=3, usage=self.USAGE, client_version="tool-cli 1"))
                    d = self.store.show()["attempts"][-1]["dispatch"]
                    self.assertEqual((d["outcome"], d["launched"]), ("not-started", self.LAUNCHED))   # facts on a not-started end are ignored
                    self.assertFalse({"seconds", "usage"} & set(d))
                self.assertEqual(record["current"], self.store.show()["current"])

    def test_begin_refuses_a_launch_fact_out_of_its_form(self):
        bad = [dict(self.LAUNCHED, model="m" * 81), dict(self.LAUNCHED, model="model\x07a"), dict(self.LAUNCHED, model="modèle"),
               dict(self.LAUNCHED, model=""), dict(self.LAUNCHED, extra=1), {k: v for k, v in self.LAUNCHED.items() if k != "client"},
               dict(self.LAUNCHED, runtime="Rt"), dict(self.LAUNCHED, runtime="r" * 42), dict(self.LAUNCHED, effort="HIGH"),
               dict(self.LAUNCHED, usage_rule=1), dict(self.LAUNCHED, client=dict(version="tool-cli 1.2.3", pin=None)),
               {k: v for k, v in self.LAUNCHED.items() if k != "usage_model"}, dict(self.LAUNCHED, usage_model=None),
               dict(self.LAUNCHED, usage_model=1), dict(self.LAUNCHED, usage_model="yes"), dict(self.LAUNCHED, usage_rule=False),
               dict(self.LAUNCHED, usage_rule=False, usage_model=False),
               dict(self.LAUNCHED, client=dict(version=None, pin="v1")), dict(self.LAUNCHED, client=dict(version=None)), [], "launched"]
        with self.locked():
            self.prepare()
            before = self.record.read_bytes()
            for launched in bad:
                with self.subTest(launched=launched), self.assertRaises(A.Refuse):
                    self.store.begin(self.store.gate_pending(b"gate", epoch=20), b"gate", launched=launched)
                self.assertEqual(self.record.read_bytes(), before)
            # what the runner hands begin is made by launched_fact, which turns every value out of its form into null: begin never refuses it
            made = A.launched_fact("Rt" * 30, "m" * 81, "HIGH", 1, asks_version=True, pin="v1", usage_model=True)
            self.assertEqual(made, dict(runtime=None, model=None, effort=None, usage_rule=False, usage_model=None, client=dict(version=None, pin=None)))
            # usage_model: true for a usage rule with a model pointer, false for one without, null without a usage rule
            for rule, pointer, want in ((True, True, True), (True, False, False), (True, "yes", False), (True, None, False),
                                        (False, True, None), (None, True, None)):
                with self.subTest(usage_rule=rule, usage_model=pointer):
                    fact = A.launched_fact("rt-a", None, None, rule, usage_model=pointer)
                    A.check_launched(fact)
                    self.assertEqual((fact["usage_rule"], fact["usage_model"]), (rule is True, want))
            self.dispatched(made)
            self.assertEqual(self.ended(facts={})["launched"], made)

    def test_validator_admits_exactly_what_the_writer_produces(self):
        with self.locked():
            self.prepare()
            self.dispatched()
            begun = json.loads(self.record.read_bytes())
            d = begun["attempts"][-1]["dispatch"]
            for change in (dict(seconds=1), dict(usage={"unknown": "unreadable"}), dict(launched=dict(self.LAUNCHED, client=dict(version="v 1", pin=None))),
                           dict(launched=None)):
                with self.subTest(before_end=change), self.assertRaises(A.Refuse):
                    self.store._commit(dict(begun, attempts=[dict(begun["attempts"][-1], dispatch=dict(d, **change))]))
            ended = self.ended(facts=dict(seconds=7, usage=self.USAGE))
            record = json.loads(self.record.read_bytes())
            for change in (dict(seconds=A.MAX_SECONDS + 1), dict(seconds=-1), dict(seconds=1.5), dict(seconds=True),
                           dict(usage={"unknown": "other"}), dict(usage={"unknown": "changed", "events": 1}),
                           dict(usage=dict(ended["usage"], tokens={"f%d" % i: 1 for i in range(9)})),
                           dict(usage=dict(ended["usage"], tokens={"9tokens": 1})), dict(usage=dict(ended["usage"], tokens={"to kens": 1})),
                           dict(usage=dict(ended["usage"], tokens={"t" * 41: 1})), dict(usage=dict(ended["usage"], tokens={"t\u00f6k": 1})),
                           dict(usage=dict(ended["usage"], tokens={"t": 2 ** 53})),
                           dict(usage=dict(ended["usage"], events=A.MAX_EVENTS + 1)), dict(usage=dict(ended["usage"], model="m\x1b[2J")),
                           dict(usage=dict(ended["usage"], cut=None)), dict(usage={k: v for k, v in ended["usage"].items() if k != "cut"}),
                           dict(launched=dict(self.LAUNCHED, usage_rule=False, usage_model=None)), dict(launched=dict(self.LAUNCHED, usage_model=None)),
                           dict(outcome="lost")):
                with self.subTest(after_end=change), self.assertRaises(A.Refuse):
                    self.store._commit(dict(record, attempts=[dict(record["attempts"][-1], dispatch=dict(ended, **change))]))
            self.assertEqual(self.store.show()["attempts"][-1]["dispatch"], ended)

    def hostile_usage(self):
        """What a member's stream can make of the usage read_usage returns, and what no read_usage gives: the end facts must hold them all."""
        rnd = __import__("random").Random(4)
        hostile = [None, [], "usage", {}, {"events": 1}, {"tokens": {}}, {"events": True, "tokens": {}}, {"events": -1, "tokens": {}},
                   {"events": 10 ** 10, "tokens": {}}, {"events": 2.0, "tokens": {}}, {"events": 1, "tokens": []},
                   {"events": 1, "tokens": {"t": -5}}, {"events": 1, "tokens": {"t": 2 ** 53}}, {"events": 1, "tokens": {"t": 10 ** 400}},
                   {"events": 1, "tokens": {"t": 1.5}}, {"events": 1, "tokens": {"t": True}}, {"events": 1, "tokens": {"t": float("nan")}},
                   {"events": 1, "tokens": {"f%d" % i: i for i in range(9)}}, {"events": 1, "tokens": {"Bad Name": 1, 7: 1, "x" * 41: 1}},
                   {"events": 1, "tokens": {"t": {"nested": 1}}}, {"events": 1, "tokens": {"t": 1}, "model": "modèle-ü"},
                   {"events": 1, "tokens": {"t": 1}, "model": "m\x1b]0;title\x07"}, {"events": 1, "tokens": {"t": 1}, "model": "\u202eevil"},
                   {"events": 1, "tokens": {"t": 1}, "model": "m" * 81}, {"events": 1, "tokens": {"t": 1}, "model": 5},
                   {"events": 1, "tokens": {"t": 1}, "model": "\"q\\" * 26}, {"events": 1, "tokens": {"t": 1}, "note": "only the first bytes"},
                   {"events": 10 ** 6, "tokens": {"t": (2 ** 53 - 1)}}]
        for _ in range(300):
            names = ["".join(rnd.choice("abcXYZ_09 é\x00") for _ in range(rnd.randint(0, 45))) for _ in range(rnd.randint(0, 12))]
            values = [rnd.choice([rnd.randint(-10, 10), rnd.randint(0, 2 ** 60), rnd.random() * 1e6, True, None, "1", 2 ** 53 - 1]) for _ in names]
            hostile.append({"events": rnd.choice([0, 1, 10 ** 6, 10 ** 9, 10 ** 9 + 1, -1]), "tokens": dict(zip(names, values)),
                            "model": rnd.choice([None, "model-a", "".join(chr(rnd.randint(0, 0x2fff)) for _ in range(rnd.randint(0, 90)))])})
        return hostile

    def test_usage_fact_is_total_and_every_result_validates(self):
        for u in self.hostile_usage():
            for forged in (False, True, None, "yes"):
                got = A.usage_fact(u, forged)
                A.check_usage(got)
                if forged is True:
                    self.assertEqual(got, {"unknown": "changed"})
                elif "model" in got:
                    self.assertTrue(got["model"] is None or (got["model"].isascii() and got["model"].isprintable() and len(got["model"]) <= 80))
        self.assertEqual(A.usage_fact(None, False), {"unknown": "unreadable"})
        self.assertEqual(A.usage_fact({"events": 1, "tokens": {"t": 2 ** 53}}, False), {"unknown": "out-of-range"})
        self.assertEqual(A.usage_fact({"events": 1, "tokens": {"f%d" % i: i for i in range(9)}}, False),
                         {"events": 1, "tokens": {"f%d" % i: i for i in range(8)}, "model": None, "cut": True})
        # a definition's field names in camelCase or dotted keep their sums; a name out of the form (not ASCII, a space, a leading digit or
        # punctuation, over 40 characters) is dropped and marks the usage cut
        named = {"inputTokens": 5, "outputTokens": 7, "cache.read": 1, "cache-write.Tokens_2": 3, "T" * 40: 9}
        self.assertEqual(A.usage_fact({"events": 3, "tokens": dict(named)}, False), {"events": 3, "tokens": named, "model": None, "cut": False})
        for name in ("9tokens", ".read", "_in", "to kens", "t\u00f6k", "t" * 41, "in/out", ""):
            with self.subTest(name=name):
                self.assertEqual(A.usage_fact({"events": 1, "tokens": {name: 1, "inputTokens": 2}}, False),
                                 {"events": 1, "tokens": {"inputTokens": 2}, "model": None, "cut": True})
        for value, want in ((12.7, 12), (-3, 0), (10 ** 30, A.MAX_SECONDS), (float("inf"), None), (float("nan"), None), (True, None), ("9", None), (None, None)):
            self.assertEqual(A.seconds_fact(value), want, value)
        for text, want in (("tool-cli 1.2.3", "tool-cli 1.2.3"), ("t" * 81, None), ("tool\x1b[31m", None), ("tööl 1", None), ("", None), (b"tool 1", None)):
            self.assertEqual(A.stream_text(text), want, text)

    def test_hostile_end_facts_never_make_end_refuse(self):
        hostile = self.hostile_usage()
        seconds = [float("nan"), float("inf"), -5, 10 ** 30, "12", True, None, 3.5]
        versions = ["tool-cli 1.2.3", "t" * 81, "tööl", "v\x00", None, 7, b"v 1"]
        with self.locked():
            self.prepare()
            for n, u in enumerate(hostile[:28] + hostile[28::40]):
                self.dispatched(n=n)
                facts = dict(seconds=seconds[n % len(seconds)], usage=u, forged=n % 7 == 3, client_version=versions[n % len(versions)])
                d = self.ended("ok" if n % 3 else "failed", None, facts)
                A.check_usage(d["usage"])
                self.assertEqual(d["usage"], A.usage_fact(u, n % 7 == 3))
                self.assertEqual(d.get("seconds"), A.seconds_fact(facts["seconds"]))
                self.assertEqual(d["launched"]["client"]["version"], A.stream_text(facts["client_version"]))
            for facts in (None, "facts", [1], dict(usage=self.USAGE, forged="x")):   # facts that are no dict, or a forged that is not true
                self.dispatched(n=99)
                self.assertEqual(self.ended(facts=facts).get("usage"), None if type(facts) is not dict else A.usage_fact(self.USAGE, False))

    def test_a_transcript_of_many_usage_events_and_of_huge_counts(self):
        # read_usage over 10^5 real lines (10^6 take about 15 s here); a million events and more go through usage_fact and end below
        rule = {"select": {"/type": "turn.completed"}, "tokens": "/usage", "fields": ["tokens_in", "tokens_out"], "model": "/model"}
        path = self.root / "transcript"
        line = b'{"type":"turn.completed","usage":{"tokens_in":3,"tokens_out":1},"model":"model-a"}\n'
        path.write_bytes(line * 10 ** 5)
        read = R.read_usage(str(path), rule)
        self.assertEqual(read["events"], 10 ** 5)
        self.assertEqual(A.usage_fact(read, False), {"events": 10 ** 5, "tokens": {"tokens_in": 3 * 10 ** 5, "tokens_out": 10 ** 5}, "model": "model-a", "cut": False})
        million = dict(read, events=10 ** 6, tokens={"tokens_in": 3 * 10 ** 6, "tokens_out": 10 ** 6})
        path.write_bytes(b'{"type":"turn.completed","usage":{"tokens_in":%d,"tokens_out":-4},"model":"m\\u001b[2Jmodel"}\n' % (10 ** 30))
        huge = R.read_usage(str(path), rule)
        self.assertEqual(A.usage_fact(huge, False), {"unknown": "out-of-range"})
        path.write_bytes(b'{"type":"turn.completed","usage":{"tokens_in":1.5,"tokens_out":2},"model":"m\\u001b[2Jmodel"}\n')
        self.assertEqual(A.usage_fact(R.read_usage(str(path), rule), False), {"events": 1, "tokens": {"tokens_out": 2}, "model": None, "cut": False})
        for n, kept in ((80, "m" * 80), (81, None), (100, None)):             # a name longer than what is kept is none, not its start
            path.write_bytes(b'{"type":"turn.completed","usage":{"tokens_in":1},"model":"%s"}\n' % (b"m" * n))
            self.assertEqual(A.usage_fact(R.read_usage(str(path), rule), False)["model"], kept, n)
        self.assertEqual(A.usage_fact(R.read_usage(str(self.root / "absent"), rule), False), {"unknown": "unreadable"})
        # a rule whose fields are camelCase and dotted: the sums dispatch.json and USAGE= show are the sums the attempt keeps
        named = {"select": {"/type": "turn.completed"}, "tokens": "/usage", "fields": ["inputTokens", "cache.read"]}
        path.write_bytes(b'{"type":"turn.completed","usage":{"inputTokens":3,"cache.read":1}}\n' * 2)
        self.assertEqual(A.usage_fact(R.read_usage(str(path), named), False),
                         {"events": 2, "tokens": {"inputTokens": 6, "cache.read": 2}, "model": None, "cut": False})
        with self.locked():
            self.prepare()
            for n, u in enumerate((read, million, dict(million, events=A.MAX_EVENTS + 1), huge)):
                self.dispatched(n=n)
                self.assertEqual(self.ended(facts=dict(seconds=1, usage=u, forged=False))["usage"], A.usage_fact(u, False))

    def test_a_hostile_transcript_is_read_within_its_bound_and_never_raises(self):
        """A line nested deeper than the JSON parser goes, and a line without a newline that is longer than the scan's byte bound: read_usage
        passes over the first and stops at the bound in the second, reading no line past it, and returns its form (no RecursionError)."""
        rule = {"select": {"/type": "turn.completed"}, "tokens": "/usage", "fields": ["tokens_in"], "model": "/model"}
        good = b'{"type":"turn.completed","usage":{"tokens_in":3},"model":"model-a"}\n'
        path = self.root / "transcript"
        for deep in (b"[" * 200000, b'{"a":' * 200000, b"[" * 200000 + b"]" * 200000):
            with self.subTest(deep=deep[:8]):
                path.write_bytes(deep + b"\n" + good + deep + b"\n" + good)
                read = R.read_usage(str(path), rule)
                self.assertEqual(read, {"events": 2, "tokens": {"tokens_in": 6}, "model": "model-a"})
                self.assertEqual(A.usage_fact(read, False), {"events": 2, "tokens": {"tokens_in": 6}, "model": "model-a", "cut": False})
        real, longest = os.fdopen, []
        class Spy:
            """The runner's file object, with the length of each line it hands read_usage."""
            def __init__(self, f):
                self.f = f
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                self.f.close()
            def readline(self, *size):
                raw = self.f.readline(*size)
                longest.append(len(raw))
                return raw
            def __iter__(self):
                for raw in self.f:
                    longest.append(len(raw))
                    yield raw
        bound = 4096
        path.write_bytes(good + b"x" * (64 * bound))                       # a last line of 64 bounds without a newline
        with mock.patch.object(R, "USAGE_SCAN_MAX", bound), mock.patch.object(R.os, "fdopen", side_effect=lambda *a, **k: Spy(real(*a, **k))):
            read = R.read_usage(str(path), rule)
        self.assertEqual(read, {"events": 1, "tokens": {"tokens_in": 3}, "model": "model-a",
                                "note": "only the first %d bytes of the transcript were read" % bound})
        self.assertLessEqual(max(longest), bound + 1 - len(good))
        self.assertEqual(A.usage_fact(read, False), {"events": 1, "tokens": {"tokens_in": 3}, "model": "model-a", "cut": True})
        # at the bound exactly, the scan is whole and says nothing
        path.write_bytes(good * 2)
        with mock.patch.object(R, "USAGE_SCAN_MAX", 2 * len(good)):
            self.assertEqual(R.read_usage(str(path), rule), {"events": 2, "tokens": {"tokens_in": 6}, "model": "model-a"})
        with mock.patch.object(R, "USAGE_SCAN_MAX", 2 * len(good) - 1):
            self.assertEqual(R.read_usage(str(path), rule)["events"], 1)

    def test_usage_needs_the_rule_and_a_recorded_member(self):
        with self.locked():
            self.prepare()
            self.dispatched(dict(self.LAUNCHED, usage_rule=False, usage_model=None, client=None))
            d = self.ended(facts=dict(seconds=4, usage=self.USAGE, client_version="tool-cli 1"))
            self.assertEqual((d["seconds"], "usage" in d, d["launched"]["client"]), (4, False, None))
            self.dispatched(n=1)
            d = self.ended(facts=dict(seconds=4))              # a rule, and no usage read (the runner ended before it read the transcript)
            self.assertEqual(("usage" in d, d["launched"]["client"]["version"]), (False, None))

    def worst_facts(self):
        model = '"\\' * 40
        usage = {"events": A.MAX_EVENTS, "tokens": {("f%d" % i) + "x" * 37: A.MAX_TOKENS for i in range(A.MAX_TOKEN_FIELDS)}, "model": model}
        scan = dict(secret_scan="secret-scan pass %s commits, %s allowed" % ("9" * 46, "9" * 47), report_sha256="a" * 64, manifest_sha256="b" * 64)
        self.assertEqual(len(scan["secret_scan"]), 128)
        return scan, dict(seconds=A.MAX_SECONDS, usage=usage, forged=False, client_version='\\"' * 40)

    def test_a_record_near_the_size_limit_still_ends_with_the_largest_facts(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "read-only"})
            launched = dict(self.LAUNCHED, client=dict(version=None, pin="1" * 64))
            self.dispatched(launched)
            size = len(self.record.read_bytes())
            scan, facts = self.worst_facts()
            with mock.patch.object(A, "MAX_RECORD", size + A.DISPATCH_HEADROOM):
                d = self.ended("ok", scan, facts)
            self.assertEqual((d["seconds"], d["usage"]["cut"], len(d["usage"]["tokens"])), (A.MAX_SECONDS, False, A.MAX_TOKEN_FIELDS))
            self.assertEqual(d["launched"]["client"]["version"], facts["client_version"])
            self.assertLessEqual(len(self.record.read_bytes()) - size, A.DISPATCH_HEADROOM)
            # with less room than the facts need, end still ends the attempt: without them, never with a refusal
            self.dispatched(launched, n=1)
            size = len(self.record.read_bytes())
            with mock.patch.object(A, "MAX_RECORD", size + 400):
                d = self.ended("ok", scan, facts)
            self.assertEqual((d["outcome"], "seconds" in d, "usage" in d, d["launched"]["client"]["version"]), ("ok", False, False, None))
            self.assertEqual(d["report_scan"], scan)

    def test_begin_keeps_the_larger_dispatch_headroom(self):
        with self.locked():
            self.prepare()
            pending = self.store.gate_pending(b"gate", epoch=20)
            before = self.record.read_bytes()
            self.assertEqual(A.DISPATCH_HEADROOM, 2048)
            with mock.patch.object(A, "MAX_RECORD", len(before) + 1500):
                with self.assertRaisesRegex(A.Refuse, "headroom"):
                    self.store.begin(pending, b"gate", launched=self.LAUNCHED)
            self.assertEqual(self.record.read_bytes(), before)

    def test_the_cli_cannot_set_the_attempt_facts(self):
        with self.locked():
            self.prepare()
            pending = self.store.gate_pending(b"gate", epoch=20)
            before = self.record.read_bytes()
        cli = [sys.executable, "-I", str(ROOT / "lib/attempts.py")]
        for cmd, args in (("begin", dict(pending=pending, refs="gate", launched=self.LAUNCHED)),
                          ("begin", dict(pending=pending, refs="gate", report_scan_required=1)),
                          ("begin", dict(refs="gate")),
                          ("end", dict(outcome="ok", facts=dict(seconds=1))),
                          ("end", dict(outcome="ok", seconds=1))):
            with self.subTest(cmd=cmd, args=sorted(args)):
                got = subprocess.run(cli + [cmd, str(self.run)], input=json.dumps(args), capture_output=True, text=True, timeout=30)
                self.assertEqual(got.returncode, 1, got.stderr)
                self.assertIn("begin takes {pending, refs, report_scan_required}" if cmd == "begin" else "invalid lifecycle fields", got.stderr)
                self.assertEqual(self.record.read_bytes(), before)
        got = subprocess.run(cli + ["begin", str(self.run)], input=json.dumps(dict(pending=pending, refs="gate", report_scan_required=False)),
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(got.returncode, 1)
        self.assertNotIn("begin takes", got.stderr)        # the shape passes; the plan is not this process's (no lock, another owner)


class StateRecovery(_AttemptCase):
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
                              env=env, timeout=30, cwd="/")   # the script refuses a member's directory, and a member runs these tests in its clone
        self.assertEqual(made.returncode, 0, made.stderr)
        ev = json.loads(made.stdout)
        tmp = Path(ev['path'])
        tmp.rename(self.run / 'tmp.away')
        tmp.mkdir(mode=0o700)
        req = json.dumps(dict(refs='lead refs\n', epoch=10, base='main', base_sha='a' * 40, tmp=ev, request=None))
        with self.locked():
            init = subprocess.run(cli + ['init', str(self.run)], input=req, capture_output=True, text=True, env=env, timeout=30,
                                  pass_fds=(7,), cwd="/")
        self.assertEqual(init.returncode, 3, init.stderr)
        self.assertIn('was replaced by another directory since prepare made it', init.stderr)
        self.assertFalse(os.path.lexists(self.store.path))
        dropped = subprocess.run(cli + ['tmp-drop', str(self.run)], input=json.dumps(ev), capture_output=True, text=True,
                                 env=env, timeout=30, cwd="/")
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
        made = subprocess.run(cli + ['make-tmp', str(self.run)], input='{"parent":null}', capture_output=True, text=True, timeout=30, cwd="/")
        self.assertEqual(made.returncode, 0, made.stderr)
        self.write(self.run / 'refs.before', b'lead refs\n')
        req = jq('--rawfile', 'refs', str(self.run / 'refs.before'), '--argjson', 'epoch', '10', '--arg', 'base', 'main', '--arg', 'base_sha',
                 'a' * 40, '--argjson', 'tmp', made.stdout, '--argjson', 'request', 'null', '--argjson', 'sd', 'null', '--argjson', 'cks', 'null',
                 '{refs:$refs,epoch:$epoch,base:$base,base_sha:$base_sha,tmp:$tmp,request:$request,skills_digest:$sd,checkout_skills:$cks}')
        with self.locked():
            init = subprocess.run(cli + ['init', str(self.run)], input=req, capture_output=True, text=True, timeout=30, pass_fds=(7,), cwd="/")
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


class RegistryAndLocks(_AttemptCase):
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

    def test_the_registry_row_is_found_by_the_pure_registry_row(self):
        """Store.registry reads the bytes under its shared lock and asks registry_row of them: the same row and the same refusal for every registry."""
        own = A.encode(dict(run=str(self.run), lifecycle=1))
        other = A.encode(dict(run="/other/qargi.Zzz999", lifecycle=1))
        cases = (
            (b"", None), (own, "row"), (other, None), (other + own + b"malformed\n\n", "row"),
            (own + own, "ambiguous lifecycle run id in registry"),
            (A.encode(dict(run="/elsewhere/" + self.run.name)), "ambiguous lifecycle run id in registry"),
            (own + b"garbage naming " + self.run.name.encode() + b"\n", "ambiguous malformed registry line"),
            (A.encode([str(self.run)]), "ambiguous malformed registry line"),
            (own + A.encode(dict(run=["/x/" + self.run.name])), "ambiguous malformed registry line"),
            (other + A.encode(dict(slug="x" * A.MAX_RECORD)), "oversized registry line"),
        )
        registry = self.state / "local-runs.jsonl"
        for data, want in cases:
            with self.subTest(data=data[:80]):
                self.write(registry, data)
                outcomes = []
                for read in (self.store.registry, lambda: A.registry_row(data, self.store.id, self.store.run)):
                    try:
                        outcomes.append(("row", read()))
                    except A.Refuse as e:
                        outcomes.append(("refuse", str(e)))
                self.assertEqual(outcomes[0], outcomes[1])
                if want is None:
                    self.assertEqual(outcomes[0], ("row", None))
                elif want == "row":
                    self.assertEqual(outcomes[0], ("row", A.decode(own)))
                else:
                    self.assertEqual(outcomes[0], ("refuse", want))
        self.write(registry, own)
        with mock.patch.object(A, "registry_row", wraps=A.registry_row) as row:
            self.assertEqual(self.store.registry(), A.decode(own))
        row.assert_called_once_with(own, self.store.id, self.store.run)
        registry.unlink()
        with mock.patch.object(A, "registry_row") as row:
            self.assertIsNone(self.store.registry())
            with self.assertRaisesRegex(A.Refuse, "registry file is missing"):
                self.store.registry(require_file=True)
        row.assert_not_called()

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
                '(cd / && exec python3 -I "$QARGI_TOOL/lib/attempts.py" gate-pending "$1")) || exit 1; '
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


class Receipts(_OutcomeCase):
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
            "version": 2, "run": "qargi.Abc123", "slug": None, "role": None, "class": None,
            "project": None, "profile": None, "runtime": None, "mode": None, "asked_model": None, "asked_effort": None, "prepared": None,
            "repo_profile": None, "medium": None,
            "base": {"branch": "feature/example", "commit": "a" * 40}, "final_commit": None,
            "requested": {"model": None, "effort": None}, "observed": {"model": None, "effort": None},
            "attempts": [{"n": 1, "outcome": None, "started": None, "ended": None, "seconds": None, "launched": None,
                          "usage": None}], "attempt_count": 1,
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
                         {"version": 2, "run": "qargi.Abc123", "disposition": "discarded, no receipt"})

    def worst_case(self):
        """A record and a registry row with every bound a receipt copies at its maximum, each text in the characters JSON escapes the most:
        256 attempts, each with the largest attempt facts the validator admits."""
        # false is one byte longer than true, so usage_model and cut are false: the largest value of each
        wide = "\u00e9" * 512                                                # 1024 bytes, six bytes each once escaped (\u00e9)
        quoted = '"' * 80                                                     # printable ASCII of 80 characters, two bytes each once escaped
        stamp = "2026-01-01T00:00:00Z"
        tokens = {("t%d" % i).ljust(40, "_"): A.MAX_TOKENS for i in range(A.MAX_TOKEN_FIELDS)}
        def dispatch():
            return dict(F.dispatch("cancelled", stamp, stamp), seconds=A.MAX_SECONDS,
                        launched=dict(runtime="r" * 41, model=quoted, effort="e" * 16, usage_rule=True, usage_model=False,
                                      client=dict(version=quoted, pin="9" * 64)),
                        usage=dict(events=A.MAX_EVENTS, tokens=dict(tokens), model=quoted, cut=False))
        attempts = [dict(n=n, dispatch=dispatch(), verified=None) for n in range(1, A.MAX_ATTEMPTS + 1)]
        attempts[-1]["verified"] = dict(at=stamp)
        record = dict(prepared=dict(base=wide, base_sha="a" * 64, request=dict(model_id=wide, effort="medium")),
                      attempts=attempts)
        row = dict(slug="s" * 41, ability="r" * 64, project="p" * 24, profile="f" * 64, runtime="r" * 41,
                   in_session_runtime="r" * 41, model="m" * 80, effort="e" * 16, started=stamp,
                   repo_profile=dict(file="F" * 64 + ".md", sha256="c" * 64, why="w" * 40), medium="m" * 41, medium_content="f" * 16,
                   **{"class": "read-only"})
        return record, row

    def test_receipt_size_is_bounded_and_attempts_are_truncated_with_a_count(self):
        """Every bound at its maximum fits MAX_RECEIPT, so an ordinary clean is never refused for the size of a receipt."""
        record, row = self.worst_case()
        for d in (a["dispatch"] for a in record["attempts"]):                 # the facts are those the validator admits
            A.check_launched(d["launched"])
            A.check_usage(d["usage"])
        doc = A.outcome("qargi.Abc123", record, row, dict(status="built", tip="b" * 64),
                        dict(status="BLOCKED", exit_code=255, skips=10 ** 7, deviations=10 ** 7), "discarded")
        self.assertEqual(set(doc), F.RECEIPT_KEYS)
        size = len(A.encode(doc))
        # the limit is the next multiple of 8 KiB above the worst case with at least 4 KiB to spare (73869 bytes, the number the docs give)
        self.assertEqual(size, 73869)
        self.assertLessEqual(size + 4096, A.MAX_RECEIPT)
        self.assertEqual(A.MAX_RECEIPT, -(-(size + 4096) // 8192) * 8192)
        self.assertEqual((A.MAX_RECEIPT, A.MAX_RECEIPT_ATTEMPTS, A.RECEIPT_VERSION), (80 * 1024, 48, 2))
        self.assertGreater(size, 64 * 1024)                                     # the case is the worst one: it would not fit 64 KiB
        # Truncated, not refused: the most recent attempts stay, each with every fact, and the count is of all.
        self.assertEqual([a["n"] for a in doc["attempts"]], list(range(209, 257)))
        self.assertEqual(doc["attempt_count"], 256)
        for a in doc["attempts"]:
            self.assertEqual(set(a), F.RECEIPT_ATTEMPT_KEYS)
            self.assertEqual((a["seconds"], a["launched"], a["usage"]),
                             (A.MAX_SECONDS, record["attempts"][0]["dispatch"]["launched"], record["attempts"][0]["dispatch"]["usage"]))
        wide = record["prepared"]["base"]
        self.assertEqual((doc["slug"], doc["role"], doc["base"]["branch"], doc["requested"]["model"], doc["observed"]["model"]),
                         ("s" * 41, "r" * 64, wide, wide, '"' * 80))
        self.assertEqual((doc["project"], doc["profile"], doc["runtime"], doc["mode"], doc["asked_model"], doc["asked_effort"], doc["prepared"],
                          doc["repo_profile"], doc["medium"]),
                         ("p" * 24, "f" * 64, "r" * 41, "in-session", "m" * 80, "e" * 16, "2026-01-01T00:00:00Z", row["repo_profile"],
                          {"name": "m" * 41, "content": "f" * 16}))
        # The byte limit itself refuses, with the run kept.
        with self.locked():
            kept = self.outcome_run()
            with mock.patch.object(A, "MAX_RECEIPT", 96):
                with self.assertRaisesRegex(A.Refuse, r"cannot be written \(it exceeds the limit of 96 bytes\); nothing was removed"):
                    self.store.clean_begin()
            self.intact(kept)
            self.assertFalse(self.receipt().exists())

    HOSTILE = (None, 7, -1, 1.5, True, [], ["demo"], {}, {"file": "../x", "path": "/x"}, {"file": 7, "sha256": "1" * 64}, "", " ", "-", "X" * 1000, "demo\n", "de mo",
               "\x1b[31mred", "\u202edemo", "\u00fcml", "../demo", "/abs", "a" * 100, "2026-01-01 00:00:00", "2026-01-01T00:00:00+01:00")
    HOSTILE_FOR = dict(project=("UPPER", "demo-x", "a" * 25, "2026-01-01T00:00:00Z"), profile=("UPPER", "a" * 65, "9build"),
                       runtime=("UPPER", "a" * 42, "tool_cli"), model=("m" * 81, "-model", "model a", "model\x00"),
                       started=("2026-02-30T00:00:00Z", "2026-01-01T24:00:00Z", "UPPER"), repo_profile=("Widget.md",),
                       effort=("HIGH", "e" * 17, "very-high", "high "))

    def test_registry_values_are_copied_only_in_their_form(self):
        claims = dict(status=None, exit_code=None, skips=None, deviations=None)
        record = dict(prepared=dict(base="feature/example", base_sha="a" * 40), attempts=[dict(n=1, dispatch=None, verified=None)])
        def doc(**row):
            out = A.outcome("qargi.Abc123", record, row, None, claims, "cleaned")
            self.assertEqual(set(out), F.RECEIPT_KEYS)
            return out
        for key, receipt_key in (("project", "project"), ("profile", "profile"), ("runtime", "runtime"), ("model", "asked_model"),
                                 ("effort", "asked_effort"), ("started", "prepared"), ("repo_profile", "repo_profile")):
            for value in self.HOSTILE + self.HOSTILE_FOR[key]:
                with self.subTest(key=key, value=value):
                    self.assertIsNone(doc(**{key: value})[receipt_key])
        good = dict(project="demo", profile="build-deep", runtime="tool-cli", model="org/model-a:2@v1.5", started="2026-01-01T00:00:00Z",
                    command_request=1, effort="high", medium="story-book2", medium_content="0123456789abcdef")
        out = doc(**good)
        self.assertEqual({k: out[k] for k in ("project", "profile", "runtime", "asked_model", "asked_effort", "prepared", "mode", "medium")},
                         {"project": "demo", "profile": "build-deep", "runtime": "tool-cli", "asked_model": "org/model-a:2@v1.5",
                          "asked_effort": "high", "prepared": "2026-01-01T00:00:00Z", "mode": "command",
                          "medium": {"name": "story-book2", "content": "0123456789abcdef"}})
        # medium: {name, content} only when both row keys have their form, else null
        for row in ({}, dict(medium="story-book"), dict(medium_content="0123456789abcdef"), dict(medium="Story", medium_content="0123456789abcdef"),
                    dict(medium="-story", medium_content="0123456789abcdef"), dict(medium="s" * 42, medium_content="0123456789abcdef"),
                    dict(medium="story-book", medium_content="0123456789ABCDEF"), dict(medium="story-book", medium_content="0" * 64),
                    dict(medium="story-book", medium_content=""), dict(medium="story-book", medium_content=None),
                    dict(medium=7, medium_content="0123456789abcdef")) + tuple(dict(medium=v, medium_content="0123456789abcdef") for v in self.HOSTILE):
            with self.subTest(medium=row):
                self.assertIsNone(doc(**row)["medium"])
        # mode: in-session when the row names an in-session runtime of the form, command for a runtime of the form with the command request
        # prepare made (command_request 1), else null: a runtime with neither key (a definition without command dispatch) has no mode
        for row, mode in ((dict(runtime="tool-cli", in_session_runtime="tool-cli"), "in-session"), (dict(in_session_runtime="tool-cli"), "in-session"),
                          (dict(runtime="tool-cli", command_request=1), "command"), (dict(runtime="tool-cli"), None), ({}, None),
                          (dict(command_request=1), None), (dict(runtime="Tool", command_request=1), None),
                          (dict(runtime="tool-cli", command_request=True), None), (dict(runtime="tool-cli", command_request=1.0), None),
                          (dict(runtime="tool-cli", command_request="1"), None), (dict(runtime="tool-cli", command_request=2), None),
                          (dict(runtime="tool-cli", in_session_runtime=7), None), (dict(runtime="tool-cli", in_session_runtime=None), None)):
            with self.subTest(row=row):
                self.assertEqual(doc(**row)["mode"], mode)
        # repo_profile: {file, sha256, why}, file required, sha256 and why null when the row has no such key; a file name out of its form is
        # not kept while sha256 and why are; another key, a file that is not text, or a sha256 or why out of its form gives null as a whole
        unnamed = dict(file=None, sha256="1" * 64, why=None)
        for value, kept in ((dict(file="Widget.md", sha256="1" * 64), dict(file="Widget.md", sha256="1" * 64, why=None)),
                            (dict(file=None, why="absent"), dict(file=None, sha256=None, why="absent")),
                            (dict(file=None), dict(file=None, sha256=None, why=None)),
                            (dict(file="Widget.md", sha256="1" * 63), None), (dict(file="Widget.md", sha256="A" * 64), None),
                            (dict(file="Widget.md", sha256=None, why="W" * 41), None),
                            (dict(file="W" * 64 + ".md"), dict(file="W" * 64 + ".md", sha256=None, why=None)), (dict(sha256="1" * 64), None),
                            (dict(file=None, why="no ~/.qargi/config/profiles/Widget.md"), None), (dict(file=None, why="W" * 41), None),
                            (dict(file="Widget.md", path="/elsewhere"), None), (dict(file=7), None), (dict(file=["Widget.md"], sha256="1" * 64), None),
                            (["Widget.md"], None)) + tuple(
                (dict(file=name, sha256="1" * 64), unnamed) for name in ("c++lib.md", "_site.md", ".hidden.md", "my lib.md", "lib\u00e9.md",
                                                                          "../Widget.md", "Widget.txt", "/home/x/Widget.md", "W" * 65 + ".md", "")) + (
                (dict(file="c++lib.md", why="unnamed"), dict(file=None, sha256=None, why="unnamed")),):
            with self.subTest(repo_profile=value):
                self.assertEqual(doc(repo_profile=value)["repo_profile"], kept)

    def test_clean_of_a_row_with_hostile_values_writes_a_valid_receipt_with_nulls(self):
        """A registry row whose copied keys hold anything at all still gives the receipt of every key: those values are null."""
        values = (None, 7, ["x"], {"file": "../x", "sha256": 1}, "\x1b]0;title\x07", "X" * 5000, "\u202e", "-")
        keys = ("project", "profile", "runtime", "in_session_runtime", "model", "effort", "started", "repo_profile", "medium", "medium_content")
        copied = ("project", "profile", "runtime", "mode", "asked_model", "asked_effort", "prepared", "repo_profile", "medium")
        registry = self.state / "local-runs.jsonl"
        for i in range(len(values)):
            row = dict(slug="example", ability="build", **{"class": "write"},
                       **{k: values[(i + j) % len(values)] for j, k in enumerate(keys)})
            with self.subTest(row=row):
                store = A.Store(self.root / ("qargi.Hos%03d" % i))
                Path(store.run).mkdir(mode=0o700)
                with self.locked(store):
                    identity = store.init(b"lead refs\n", epoch=10, base="feature/example", base_sha="a" * 40)["prepared"]["identity"]
                    line = dict(row, run=store.run, lifecycle=1)
                    self.write(registry, A.encode(line))
                    store.clean_begin()
                    store.clean_stage()
                    store.clean_work()
                    self.write(registry, A.encode(dict(line, cleaned="2026-01-02T00:00:00Z")))
                    store.clean_finish()
                data = self.receipt(store, identity).read_bytes()
                doc = json.loads(data)
                self.assertEqual(data, A.encode(doc))
                self.assertEqual(set(doc), F.RECEIPT_KEYS)
                self.assertEqual({k: doc[k] for k in copied}, dict.fromkeys(copied))
                self.assertEqual((doc["slug"], doc["role"], doc["disposition"]), ("example", "build", "cleaned"))

    def test_in_session_run_records_its_mode_and_the_model_asked_at_prepare(self):
        with self.locked():
            self.prepare()
            self.row = dict(slug="example", ability="build", profile="build", project="demo", runtime="tool-cli",
                            in_session_runtime="tool-cli", model="alias-x", started="2026-01-01T00:00:00Z", **{"class": "write"})
            self.register(**self.row)
            self.store.clean_begin()
            self.finish_clean()
        doc = json.loads(self.receipt().read_bytes())
        self.assertEqual({k: doc[k] for k in ("project", "profile", "runtime", "mode", "asked_model", "prepared", "requested", "observed")},
                         dict(project="demo", profile="build", runtime="tool-cli", mode="in-session", asked_model="alias-x",
                              prepared="2026-01-01T00:00:00Z", requested=dict(model=None, effort=None), observed=dict(model=None, effort=None)))
        self.assertEqual(doc["attempts"], [dict(n=1, outcome=None, started=None, ended=None, seconds=None, launched=None, usage=None)])

    def test_observed_model_is_the_usage_model_of_the_current_attempt(self):
        claims = dict(status=None, exit_code=None, skips=None, deviations=None)
        launched = dict(self.FACTS["launched"])
        def observed(*usages):
            attempts = []
            for n, usage in enumerate(usages, 1):
                d = dict(F.dispatch("ok", "2026-01-01T00:00:00Z", "2026-01-01T00:01:00Z"), launched=launched)
                if usage is not None:
                    d["usage"] = usage
                attempts.append(dict(n=n, dispatch=d, verified=None))
            record = dict(prepared=dict(base="feature/example", base_sha="a" * 40), attempts=attempts)
            return A.outcome("qargi.Abc123", record, {}, None, claims, "cleaned")["observed"]
        counted = dict(events=1, tokens={}, model="model-a", cut=False)
        self.assertEqual(observed(counted), dict(model="model-a", effort=None))
        self.assertEqual(observed(counted, dict(counted, model="model-b")), dict(model="model-b", effort=None))
        # the current attempt's usage alone: an earlier attempt's model is not taken for it
        for current in (None, dict(counted, model=None), {"unknown": "changed"}, {"unknown": "unreadable"}):
            with self.subTest(current=current):
                self.assertEqual(observed(counted, current), dict(model=None, effort=None))
        # a fact out of its form (never in a validated record) is not copied
        doc = A.outcome("qargi.Abc123", dict(prepared=dict(base="feature/example", base_sha="a" * 40), attempts=[dict(
            n=1, dispatch=dict(F.dispatch("ok", "2026-01-01T00:00:00Z", "2026-01-01T00:01:00Z"), seconds=-1,
                               launched=dict(launched, model="\x1b[31m"), usage=dict(counted, model="m" * 81)), verified=None)]),
            {}, None, claims, "cleaned")
        self.assertEqual((doc["attempts"][0]["seconds"], doc["attempts"][0]["launched"], doc["attempts"][0]["usage"], doc["observed"]),
                         (None, None, None, dict(model=None, effort=None)))

    def test_receipt_holds_nothing_about_a_person(self):
        with self.locked():
            self.outcome_run(**F.PERSON)
            self.store.clean_begin()
            self.finish_clean()
        text = self.receipt().read_text()
        for value in F.PERSON.values():
            self.assertNotIn(value, text)
        doc = json.loads(text)
        self.assertEqual(set(doc), F.RECEIPT_KEYS)
        self.assertFalse(set(F.PERSON) & {key for kind, key in F.strings(doc) if kind == "key"})

    def test_version_1_receipts_on_disk_are_not_touched(self):
        """A clean writes its own receipt beside receipts of version 1 and neither reads nor rewrites them."""
        with self.locked():
            record = self.outcome_run()
            self.receipts.mkdir(parents=True, mode=0o700)
            old = {}
            for name in ("qargi.Abc123.%s.json" % ("0" * 32), "qargi.Zzz999.%s.json" % ("1" * 32)):
                data = A.encode(dict(version=1, run=name[:12], disposition="cleaned"))
                self.write(self.receipts / name, data)
                os.utime(self.receipts / name, ns=(10 ** 18, 10 ** 18))
                st = (self.receipts / name).stat()
                old[name] = (data, st.st_ino, st.st_mtime_ns, st.st_nlink, stat.S_IMODE(st.st_mode))
            real_open = A.os.open
            def no_old(path, *args, **kwargs):
                self.assertNotIn(os.path.basename(str(path)), old)
                return real_open(path, *args, **kwargs)
            with mock.patch.object(A.os, "open", side_effect=no_old):
                self.store.clean_begin()
            self.finish_clean()
        for name, before in old.items():
            st = (self.receipts / name).stat()
            self.assertEqual(((self.receipts / name).read_bytes(), st.st_ino, st.st_mtime_ns, st.st_nlink, stat.S_IMODE(st.st_mode)), before)
        self.assertEqual(sorted(os.listdir(self.receipts)), sorted(list(old) + [self.receipt().name]))
        self.assertEqual(json.loads(self.receipt().read_bytes()), self.outcome_expected(record))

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
        # The usage of an attempt counts model tokens under the runtime's field names: whole numbers, never a credential.
        counts = set()
        for a in doc["attempts"]:
            if a["usage"] is not None and "tokens" in a["usage"]:
                self.assertTrue(all(type(n) is int for n in a["usage"]["tokens"].values()))
                counts |= {"tokens"} | set(a["usage"]["tokens"])
        self.assertTrue(counts)
        for kind, item in F.strings(doc):
            if kind == "key":
                if item not in counts:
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


class CleanupOutputs(_OutcomeCase):
    def test_manual_close_without_inventory_cannot_prove_surviving_mail(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "write"})
            saved = self.saved(1)
            retained = Path(self.store.path) / "a1.saved.1"
            for root in (self.run, saved, retained):
                self.write(root / "out/patches/one.patch", b"original")
            self.store.verified(b"verified")
            self.register(**{"class": "write", "closed": "now"})
            self.store.clean_begin()
            self.store.clean_stage()
            pending = self.store.clean_pending()
            proof = pending.pop("product")
            self.store._clean_commit(pending)
            # Even three identical copies cannot authenticate the original mail.
            with self.assertRaisesRegex(A.Refuse, "missing private"):
                self.store.clean_work()
            self.assertTrue(self.run.exists())
            pending["product"] = proof
            self.store._clean_commit(pending)
            self.store.clean_work()
            self.assertIsNone(R.lifecycle_product(self.store, None))
            pending = self.store.clean_pending()
            del pending["product"]
            self.store._clean_commit(pending)
            saved = saved.with_name(".clean." + saved.name)
            retained = Path(self.store.path + ".clean") / retained.name
            for root in (saved, retained):
                (root / "out/patches/one.patch").write_bytes(b"changed")
            for root in (saved, retained):
                with self.assertRaisesRegex(A.Refuse, "missing private"):
                    R.lifecycle_product(self.store, None)
                self.assertEqual(self.store.clean_pending(), pending)
                mail = root / "out/patches/one.patch"
                self.assertEqual(mail.read_bytes(), b"changed")
                mail.unlink()
            self.assertIsNone(R.lifecycle_product(self.store, None))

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

    def test_source_only_apply_cannot_authorize_a_new_generation(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "write"})
            self.write(self.run / "out/report.md", b"report")
            saved = Path(A.save_product(self.store, b"refs", "a"*40))
            private = self.state / "apply" / (self.store.id + ".json")
            applied = dict(run=str(self.run), branch="agent/x", status="done", tip="b"*40)
            self.write(private, A.encode(applied))
            A.save_product(self.store, b"new refs", "c"*40)
            self.assertEqual(R.source_head(str(saved)), "a"*40)
            saved.rename(self.root / "old")
            with self.assertRaisesRegex(A.Refuse, "accepted generation"):
                A.save_product(self.store, b"later refs", "c"*40)
            (self.root / "old").rename(saved)
            self.write(saved / "attempt", (self.identity + " 1 " + "d"*32 + "\n").encode())
            self.store.reconcile()
            retained = Path(self.store.path) / "a1.saved.1"
            with self.assertRaisesRegex(A.Refuse, "accepted generation"):
                A.save_product(self.store, b"later refs", "c"*40)
            self.assertFalse(saved.exists())
            self.assertEqual(R.source_head(str(retained)), "a"*40)

    def test_markers_and_retained_collections_require_coverage(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "write"})
            mail = self.run / "out/patches/1.patch"
            self.write(mail, b"earlier")
            saved = Path(A.save_product(self.store, b"refs"))
            self.store.prepare_save()
            self.write(mail, b"one")
            A.save_product(self.store, b"refs")
            retained = Path(self.store.path) / "a1.saved.1/out/patches/1.patch"
            for marker in (saved / "applied", self.run / "applied"):
                marker.symlink_to("missing")
                with self.assertRaises(A.Refuse):
                    A.product_matches(self.store)
                marker.unlink()
            private = self.state / "apply" / (self.store.id + ".json")
            valid = dict(F.applied(str(self.run)), series=A.digest((A.digest(b"one") + "\n").encode()))
            self.write(private, A.encode(valid))
            generation = (saved / "attempt").read_bytes()
            self.assertTrue(A.product_matches(self.store))
            self.assertEqual(A.save_product(self.store, b"later"), str(saved))
            self.assertEqual((saved / "attempt").read_bytes(), generation)
            mirror = retained.parents[2] / "applied"
            self.write(mirror, ("other " + valid["tip"] + "\n").encode())
            with self.assertRaisesRegex(ValueError, "marker disagrees"):
                A.product_matches(self.store)
            mirror.unlink()
            with self.assertRaisesRegex(A.Refuse, "a1.saved.1"):
                self.store.clean_check()
            self.store.clean_check(discard=True)
            self.assertEqual(retained.read_bytes(), b"earlier")
            retained.write_bytes(b"one")
            self.store.clean_check()
            for marker in (saved / "applied", self.run / "applied"):
                self.write(marker, ("other " + valid["tip"] + "\n").encode())
                with self.assertRaises(ValueError):
                    self.store.clean_check()
                with self.assertRaises(ValueError):
                    A.save_product(self.store, b"later")
                self.write(marker, (valid["branch"] + " " + valid["tip"] + "\n").encode())
                self.store.clean_check()
            private.unlink()
            with self.assertRaises(A.Refuse):
                A.product_matches(self.store)
            self.register(**{"class": "write", "closed": "now"})
            with self.assertRaises(A.Refuse):
                self.store.clean_check()

    def test_cleanup_history_follows_only_the_verified_generation(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "write"})
            self.write(self.run / "out/manifest.json", b"{}")
            saved = Path(A.save_product(self.store, b"verified", source_head="b" * 40))
            A.save_product(self.store, b"later refs", source_head="c" * 40)
            self.write(self.run / "source-head", b"d" * 40)

            def check(directory):
                _, refs, base, path = self.store.clean_history()
                self.assertEqual((refs, base, path), (b"lead refs\n", "a" * 40, str(directory)))
                self.assertEqual((directory / "source-head").read_bytes(), b"b" * 40)

            check(saved)
            self.store.clean_begin()
            check(saved)
            tomb = saved.with_name(".clean." + saved.name)
            saved.rename(tomb)
            check(tomb)
            self.store.clean_stage()
            check(tomb)
            moved = tomb.with_name("original")
            tomb.rename(moved)
            shutil.copytree(moved, tomb)
            with self.assertRaisesRegex(A.Refuse, "ownership mismatch"):
                self.store.clean_history()
            shutil.rmtree(tomb)
            moved.rename(tomb)
            self.write(tomb / "attempt", (self.identity + " 1 " + "f" * 32 + "\n").encode())
            with self.assertRaisesRegex(A.Refuse, "verified generation"):
                self.store.clean_history()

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

    def test_read_only_cleanup_checks_mail_before_intent_and_through_deletion(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "read-only"})
            self.write(self.run / "class", b"write")
            saved = self.saved(1)
            retained = Path(self.store.path) / "a1.saved.1"
            staged = Path(self.store.stage_product())
            for root in (self.run, saved, retained, staged):
                self.write(root / "out/report.md", b"DONE\n# Findings\nNone\n")
            self.store.verified(b"verified")

            def unexpected(root, check):
                patches = root / "out/patches"
                patches.mkdir()
                for name in ("late.patch", "unexpected"):
                    mail = patches / name
                    mail.write_bytes(b"late")
                    with self.subTest(root=root, name=name), self.assertRaises((A.Refuse, ValueError)):
                        check()
                    self.assertEqual(mail.read_bytes(), b"late")
                    mail.unlink()
                mail = patches / "linked.patch"
                mail.symlink_to("../report.md")
                with self.assertRaises((A.Refuse, OSError)):
                    check()
                mail.unlink()
                patches.rmdir()
                patches.symlink_to(self.root)
                with self.assertRaises((A.Refuse, OSError)):
                    check()
                patches.unlink()
                patches.write_bytes(b"not a directory")
                with self.assertRaises((A.Refuse, OSError)):
                    check()
                patches.unlink()

            for root in (self.run, saved, retained, staged):
                unexpected(root, self.store.clean_check)
            for name in ("run.bundle", "extra.patch", "notes/extra.patch"):
                extra = saved / "out" / name
                self.write(extra, b"unexpected")
                with self.assertRaisesRegex(A.Refuse, "read-only patches in saved"):
                    self.store.clean_begin()
                extra.unlink()
            self.assertIsNone(self.store.clean_pending())
            (saved / "out/patches").mkdir()
            self.store.clean_begin()
            self.store.clean_stage()
            saved = saved.with_name(".clean." + saved.name)
            retained = Path(self.store.path + ".clean") / retained.name
            unexpected(self.run, self.store.clean_work)
            self.store.clean_work()
            self.assertFalse(self.run.exists())
            pending = self.store.clean_pending()
            for root in (saved, retained):
                mail = root / "out/patches/late.patch"
                self.write(mail, b"late")
                rc, err = self.cli_clean("clean-product", str(self.run))
                self.assertNotEqual(rc, 0, err)
                self.assertIn("read-only", err)
                self.assertEqual(self.store.clean_pending(), pending)
                mail.unlink()
            self.register(**{"class": "read-only", "cleaned": "now"})
            pending["phase"] = "deleting"
            self.store._clean_commit(pending)
            (saved / "attempt").unlink()
            (saved / "out/patches").rmdir()
            unexpected(saved, self.store.clean_finish)
            shutil.rmtree(saved)
            (retained / "out/patches").rmdir()
            unexpected(retained, self.store.clean_finish)
            self.assertEqual(self.store.clean_pending(), pending)
            self.store.clean_finish()
            self.assertIsNone(self.store.clean_pending())

    def test_read_only_discard_still_needs_explicit_discard_on_resume(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "read-only"})
            self.write(self.run / "out/patches/one.patch", b"one")
            self.store.clean_begin(discard=True)
            pending = self.store.clean_pending()
            earlier = pending.copy()
            del earlier["discard"], earlier["kept"]
            for intent in (earlier, pending):
                self.store._clean_commit(intent)
                rc, err = self.cli_clean("clean-product", str(self.run))
                self.assertNotEqual(rc, 0, err)
                self.assertIn("read-only", err)
            self.store.clean_stage()
            self.store.clean_work()
            self.assertFalse(self.run.exists())

    def test_legacy_read_only_cleanup_checks_live_and_saved_mail(self):
        with self.locked():
            registry = self.state / "local-runs.jsonl"
            self.write(registry, A.encode({"run": str(self.run), "class": "read-only"}))
            saved = self.state / "runs" / self.run.name

            def assert_patch_refusal():
                result = self.shell("""
                    source <(sed -n '/^clean_lc() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
                    RUN=$1
                    clean_lc clean-legacy-report "$RUN"
                """, self.run, pass_fds=(7,))
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("[clean-report-patches]", result.stderr)

            for root in (self.run, saved):
                self.write(root / "out/report.md", b"DONE\n# Findings\nNone\n")
                mail = root / "out/patches/one.patch"
                self.write(mail, b"one")
                assert_patch_refusal()
                self.assertEqual(mail.read_bytes(), b"one")
                mail.unlink()
                link = mail.with_name("linked.patch")
                link.symlink_to("../report.md")
                assert_patch_refusal()
                self.assertEqual(os.readlink(link), "../report.md")
                link.unlink()
                rc, err = self.cli_clean("clean-legacy-report", str(self.run))
                self.assertEqual(rc, 0, err)
                if root == self.run:
                    self.run.rename(self.root / "aside")

    def test_pending_review_checks_owned_out_until_recursive_deletion(self):
        with self.locked():
            self.prepare()
            self.register(**{"class": "read-only"})
            self.store.clean_begin()
            self.store.clean_stage()
            row = self.store.clean_pending()
            item = row["work"]["run"]
            tomb = Path(self.store._work_tomb(item, row["identity"]))
            self.run.rename(tomb)
            self.write(self.run / "out/report.md", b"replacement")
            self.assertEqual(self.store.clean_outputs()["report"], str(tomb / "out"))
            item["phase"] = "staged"
            self.store._clean_commit(row)
            self.assertIsNone(self.store.clean_outputs()["report"])
            (tomb / "out").symlink_to(self.run / "out")
            self.assertEqual(self.store.clean_outputs()["report"], str(tomb / "out"))

    def test_clean_outputs_lists_the_owned_run_where_cleanup_moved_it_and_never_a_replacement(self):
        with self.locked():
            retained = self.outputs_run()
            self.assertEqual(self.store.clean_outputs()["inspect"], str(self.run))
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
                    self.assertEqual(self.store.clean_outputs()["live"], str(tomb))
                    self.assertEqual(self.store.clean_outputs()["inspect"], None if phase == "staged" else str(tomb))
                    self.assertEqual([(g["label"], g["out"]) for g in self.store.clean_outputs()["generations"]][:1],
                                     [("live", str(tomb / "out"))])
            # Only confirmed absence after the staging commit excuses inspection.
            clone = tomb / "clone"
            clone.symlink_to(self.root / "absent")
            self.assertEqual(self.store.clean_outputs()["inspect"], str(tomb))
            clone.unlink()
            real_lstat = os.lstat
            def inaccessible(path, *args, **kwargs):
                if path == str(clone):
                    raise PermissionError("cannot search tombstone")
                return real_lstat(path, *args, **kwargs)
            with mock.patch.object(A.os, "lstat", inaccessible), self.assertRaises(PermissionError):
                self.store.clean_outputs()
            # A directory at the tombstone's name that the intent does not own is no generation either.
            tomb.rename(tomb.with_name(tomb.name + ".moved"))
            tomb.mkdir(mode=0o700)
            (tomb / "out").mkdir()
            self.assertEqual([g["label"] for g in self.store.clean_outputs()["generations"]], ["saved"] + retained)
            # Even a matching inode at the source after staging is no longer
            # subject to deletion. Model reuse without relying on the filesystem.
            item["inode"] = [self.run.stat().st_dev, self.run.stat().st_ino]
            self.store._clean_commit(row)
            self.assertIsNone(self.store.clean_outputs()["live"])

    def cli_clean(self, *args, data=None):
        """attempts.py ARGS under the lock this test holds, its standard input a pipe that is written DATA and closed, or left open."""
        proc = subprocess.Popen([sys.executable, "-I", str(ROOT / "lib/attempts.py"), *args], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(7,), cwd="/")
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
        """Nothing is deleted for a RUN that was renamed by hand, and clean says so; in the same boot it finishes without a word, as ever.

        An ordinary clean also reads the product after it looked for the directories, and that must not lose the note."""
        for point in ("ordinary", "before", "source"):
            for rebooted in (True, False):
                with self.subTest(point=point, rebooted=rebooted), self.locked():
                    record = self.stopped_clean("source") if point == "source" else self.remounted_run(legacy=False, **{"class": "write"})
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
                            self.store.clean_begin(discard=point == "before")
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

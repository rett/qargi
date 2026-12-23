"""The per-call member sandbox through bin/qargi, including its refusal status."""
import os

# hermetic clears the caller's QARGI_* variables.
REQUIRE = os.environ.get("QARGI_TEST_REQUIRE_SANDBOX") == "1"
import hermetic
import fcntl
import json
import secrets
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import test_member_sandbox as fixtures
import attempts
import member_sandbox

QARGI = Path(__file__).resolve().parents[1] / "bin/qargi"


class Box(fixtures.Scratch):
    def setUp(self):
        super().setUp()
        self.register(in_session_runtime="claude-code")

    def call(self, script=b"echo unboxed", run=None):
        return subprocess.run([QARGI, "__box", run or self.run_dir], cwd=self.clone, input=script,
                              capture_output=True, timeout=20)

    def register(self, **changes):
        self.row.update(changes)
        self.registry.write_text(json.dumps(self.row) + "\n")

    def require_box(self):
        ok, why = member_sandbox.probe("per_call")
        if not ok:
            reason = "skip member sandbox: " + why
            if REQUIRE or member_sandbox.gate.probe_namespaces()[0]:
                self.fail(reason)
            self.skipTest(reason)

    def private_evidence(self):
        """What prepare records of RUN and its TMP outside the run."""
        self.state.chmod(0o700)
        self.registry.chmod(0o600)
        self.run_dir.chmod(0o700)
        store = attempts.Store(self.run_dir)
        self.registry.write_text("")  # prepare allocates before registration
        tmp = store.make_tmp()
        work = {"run": store._work_identity(str(self.run_dir)), "tmp": tmp}
        Path(store.path).mkdir(mode=0o700, parents=True)
        fixtures.put(Path(store.path, "work.json"), json.dumps(work)).chmod(0o600)
        self.register(lifecycle=1)
        return store, tmp


class Dispatch(Box):
    def setUp(self):
        super().setUp()
        self.fake = fixtures.put(self.root / "record", fixtures.FAKE)
        self.fake.chmod(0o700)
        os.environ["QARGI_BWRAP"] = str(self.fake)
        self.capture = self.root / "captured"

    def refused(self, reason, launched=False, **kwargs):
        result = self.call(**kwargs)
        self.assertEqual(result.returncode, 125, result.stderr)
        self.assertEqual(result.stdout, b"")
        self.assertRegex(result.stderr.decode(), r"\Aqargi box: .*" + reason + r".*\n\Z")
        self.assertEqual(self.capture.exists(), launched)

    def test_command_dispatch_and_other_run_never_launch(self):
        os.environ["QARGI_MEMBER_RUN"] = str(self.sibling)
        self.refused("QARGI_MEMBER_RUN")
        os.environ["QARGI_MEMBER_RUN"] = str(self.run_dir)
        for value in (1, None):
            self.register(command_request=value)
            self.refused("command runtime")

    def test_requestless_or_inconsistent_identity_never_launches(self):
        del self.row["in_session_runtime"]
        self.register(lifecycle=1, runtime="claude-code")
        self.refused("in-session runtime")
        for runtime in (None, "", True, " ", "other"):
            self.register(in_session_runtime=runtime)
            self.refused("in-session runtime")

    def test_registry(self):
        self.refused("unknown run", run=self.root)
        alias = self.root / "alias"
        alias.symlink_to(self.run_dir)
        self.refused("unknown run", run=alias)
        self.register(closed=True)
        self.refused("closed")
        self.register(closed=False, cleaned=True)
        self.refused("cleaned")
        self.registry.unlink()
        self.refused("registry")

    def test_script(self):
        self.refused("1 MiB", script=b"x" * ((1 << 20) + 1))
        self.refused("1 MiB", script="é".encode() * (1 << 19) + b"\n")
        self.refused("invalid script", script=b"exit 0\0")
        self.refused("utf-8", script=b"\xff")

    def test_redirected_tmp(self):
        self.tmp.rmdir()
        self.tmp.symlink_to(self.other)
        self.refused("TMP")

    def test_prepared_tmp(self):
        # A real lifecycle row has private ownership evidence, even for RUN/tmp.
        self.isolate_allocation_locks()
        _, tmp = self.private_evidence()
        self.refused("TMP the registry names")
        self.register(tmpdir=tmp["path"])
        self.refused("helper report", launched=True)
        self.capture.unlink()
        Path(tmp["path"]).rename(self.run_dir / "original")
        # Simulate replacement directly. Prepare refuses to allocate into a registered run.
        Path(tmp["path"]).mkdir(mode=0o700)
        (Path(tmp["path"]) / attempts.TMP_TOKEN).write_text("0" * 32 + "\n")
        self.refused("TMP.*replaced")

    def test_refused_bind(self):
        self.answers(binds=[str(self.home)])
        self.refused("bind")

    def test_missing_bwrap(self):
        os.environ["QARGI_BWRAP"] = str(self.root / "missing")
        self.refused("bwrap")

    def test_missing_containment(self):
        fixtures.put(self.root / "report", '{"phase":"done","exit":0,"left":false}\n')
        self.refused("not contained", launched=True)

    def test_bwrap_error(self):
        self.fake.write_text(fixtures.FAKE + 'sys.exit("bwrap: setup failed\\nmore detail")\n')
        self.refused("bwrap: setup failed", launched=True)

    def test_registry_only_and_script_status(self):
        self.register(**{"class": "read-only"})
        for name, value in (("class", "write"), ("project", "q"), ("tmpdir", str(self.other))):
            (self.run_dir / name).write_text(value)
        # A script may itself return 125 without a refusal.
        fixtures.put(self.root / "report", '{"phase":"contained"}\n{"phase":"done","exit":125,"left":false}\n')
        self.fake.write_text(fixtures.FAKE + 'os.write(2, b"script error\\n")\n')
        script = b"printf 'one\\ntwo\\n'\nexit 125\n"
        result = self.call(script)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (125, b"", b"script error\n"))
        args, spec, data = json.loads(self.capture.read_text())
        self.assertEqual(spec["argv"], ["/bin/bash", "-c", script.decode()])
        self.assertEqual(spec["cwd"], str(self.clone))
        self.assertEqual(spec["env"]["TMP"], str(self.tmp))
        self.assertEqual(spec["env"]["TMPDIR"], str(self.tmp))
        self.assertIn(("--ro-bind", str(self.clone), str(self.clone)), list(zip(args, args[1:], args[2:])))
        self.assertIn(str(self.project), args)
        self.assertEqual(json.loads(data[str(self.registry)]), self.row)

    def test_long_stderr(self):
        fixtures.put(self.root / "report", '{"phase":"contained"}\n{"phase":"done","exit":23,"left":false}\n')
        self.fake.write_text(fixtures.FAKE + 'sys.stderr.buffer.write(b"x" * (1 << 20))\n')
        result = self.call()
        self.assertEqual(result.returncode, 23)
        self.assertEqual(result.stderr, b"x" * (1 << 20))


class Live(Box):
    def test_per_call(self):
        self.require_box()
        canary = fixtures.put(self.home / "private", secrets.token_hex())
        script = r'''
set -eu
test "$PWD" = "$CLONE"
test /dev/null -ef /proc/self/fd/0
echo clone > written
echo out > "$OUT/written"
if touch "$RUN_DIR/outside" 2>/dev/null; then exit 1; fi
if cat %s 2>/dev/null; then exit 2; fi
test "$(awk -F: 'NR > 2 {gsub(/ /, "", $1); print $1}' /proc/net/dev)" = lo
exec 9>"$OUT/lock"
flock 9
sleep 120 &
kill -0 "$!"
exit 37
''' % shlex.quote(str(canary))
        result = self.call(script.encode())
        self.assertEqual(result.returncode, 37, result.stderr)
        self.assertEqual((result.stdout, result.stderr), (b"", b""))
        self.assertEqual((self.clone / "written").read_text(), "clone\n")
        self.assertEqual((self.out / "written").read_text(), "out\n")
        self.assertFalse((self.run_dir / "outside").exists())
        # The background child inherited the locked descriptor.
        with (self.out / "lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


class Product(Box):
    """The member's own verbs on its product, in the real box, where the lead's private record of the run is masked."""
    SCAN = "secret-scan pass 1 commits, 0 allowed"
    BINDING = "binding to the lead's record: not checked"
    BASE = "a" * 40

    def setUp(self):
        super().setUp()
        self.require_box()
        command, _ = self.installed_command()
        shutil.copyfile(QARGI, command)
        shutil.copytree(QARGI.parents[1] / "lib", self.tool / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        self.store, tmp = self.private_evidence()
        self.record = Path(self.store.path, "state.json")
        fixtures.put(self.record, "{}\n").chmod(0o600)
        self.register(tmpdir=tmp["path"], base="main", slug="example")
        fixtures.put(self.run_dir / "refs.before", "local refs/heads/main %s\n" % self.BASE)
        self.role("read-only", "review")

    def role(self, cls, ability):
        self.register(**{"class": cls, "ability": ability})
        fixtures.put(self.run_dir / "class", cls + "\n")
        fixtures.put(self.run_dir / "ability", ability + "\n")

    def report(self, line=SCAN, name="report.md"):
        fixtures.put(self.out / name, "# Findings\nNone\n# Checked\n%s\nverdict: accept\n" % line)

    def manifest(self, **changes):
        fixtures.put(self.out / "manifest.json", json.dumps({"status": "DONE", "commits": []} | changes))

    def dispatched(self, verdict=SCAN):
        fixtures.put(self.run_dir / "dispatch.json", json.dumps({"outcome": "running", "secret_scan": verdict, "report_attempt": 1}))

    def member(self, command, status=0):
        result = self.call(("test ! -e \"$QARGI_STATE/attempts\" || exit 99\n" + command).encode())
        text = (result.stdout + result.stderr).decode()
        self.assertEqual(result.returncode, status, text)
        self.assertNotIn("Traceback", text)
        return text

    def lead(self, *args, cwd=None):
        """The lead's check of the same product, and the check program alone. Neither may pass without the private record."""
        for command in ([QARGI, "review", "check"], [sys.executable, "-I", QARGI.parents[1] / "lib/review_check.py"]):
            result = subprocess.run([*command, self.out, *args], cwd=cwd or self.root, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn(self.BINDING, result.stdout)
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL report secret scan: ", result.stdout)

    def test_review_check_of_a_report(self):
        self.report()
        self.manifest()
        for command in ('qargi review check "$OUT" --lead', "qargi review check ../out"):
            text = self.member(command)
            self.assertIn("OK report-only run", text)
            self.assertIn(self.BINDING, text)
        # The scan qargi recorded for this run is in the box. The report must quote it.
        self.dispatched()
        self.member('qargi review check "$OUT"')
        self.report("SECRET_SCAN=" + self.SCAN)
        self.assertIn(self.BINDING, self.member('qargi review check "$OUT"'))
        for line in ("nothing", "SECRET_SCAN=secret-scan pass 2 commits, 0 allowed"):
            self.report(line)
            self.assertIn("quote the SECRET_SCAN= line", self.member('qargi review check "$OUT"', 1))
        self.report("SECRET_SCAN=" + self.SCAN)
        self.dispatched("secret-scan fail 1 commits, 0 allowed, 1 not allowed")
        self.assertIn("did not pass", self.member('qargi review check "$OUT"', 1))

    def test_review_check_without_commits(self):
        self.role("write", "build")
        self.manifest(status="BLOCKED", blocked_reason="example")
        text = self.member('qargi review check "$OUT"')
        self.assertIn("OK no commits (status BLOCKED)", text)
        self.assertIn(self.BINDING, text)
        self.manifest(gates=[{"name": "secret-scan", "result": "pass", "exit_code": 0, "verdict_line": self.SCAN}])
        text = self.member('qargi review check "$OUT" --allow-empty')
        self.assertIn("OK no commits (status DONE)", text)
        self.assertIn(self.BINDING, text)

    def test_local_report(self):
        published, manifest = self.out / "report.md", self.out / "manifest.json"
        refs = self.run_dir / "refs.before"
        local = refs.read_text()
        self.report(name="draft.txt")
        command = 'qargi local report "$RUN_DIR" --from draft.txt'
        for text in (local, "remote %s refs/heads/main\n" % self.BASE):
            with self.subTest(refs=text.split()[0]):
                refs.write_text(text)
                self.member(command)
                self.assertEqual(published.read_text(), (self.out / "draft.txt").read_text())
                self.assertEqual(json.loads(manifest.read_text())["base"], {"branch": "main", "sha": self.BASE})
                self.assertIn(self.BINDING, self.member('qargi review check "$OUT" --lead'))
                published.unlink()
                manifest.unlink()
        # A new manifest needs the base. One the member wrote is kept, whatever the run says of its base.
        refs.write_text("local refs/heads/other %s\n" % self.BASE)
        self.assertIn("nothing was written", self.member(command, 1))
        self.assertEqual([p.name for p in self.out.iterdir()], ["draft.txt"])
        self.manifest(task="mine")
        self.assertIn("kept", self.member(command))
        self.assertEqual(json.loads(manifest.read_text())["task"], "mine")
        self.assertTrue(published.exists())
        # The lead's call still takes the base from the private record alone, with or without a manifest.
        refs.write_text(local)
        published.unlink()
        for step in (lambda: None, manifest.unlink):
            step()
            before = sorted(p.name for p in self.out.iterdir())
            for cwd in (self.root, self.clone):
                result = subprocess.run([QARGI, "local", "report", self.run_dir, "--from", "draft.txt"], cwd=cwd, capture_output=True, text=True)
                self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                self.assertEqual(sorted(p.name for p in self.out.iterdir()), before)

    def test_a_saved_copy_is_the_leads(self):
        self.report()
        self.manifest()
        saved = self.state / "runs" / self.run_dir.name
        shutil.copytree(self.out, saved / "out")
        os.environ["QARGI_MEMBER_RUN"] = str(saved)
        result = subprocess.run([QARGI, "review", "check", saved / "out"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("a saved copy is the lead's to check", result.stdout)

    def test_the_lead_needs_the_private_record(self):
        def absent():
            self.record.unlink()

        def unreadable():
            fixtures.put(self.record, "{}\n").chmod(0)

        def malformed():
            self.record.chmod(0o600)

        for cls, ability in (("read-only", "review"), ("write", "build")):
            self.role(cls, ability)
            self.manifest(status="BLOCKED", blocked_reason="example")
            if cls == "read-only":
                self.report()
            else:
                (self.out / "report.md").unlink()
            for damage in (absent, unreadable, malformed):
                with self.subTest(cls=cls, damage=damage.__name__):
                    damage()
                    self.lead("--lead")
                    # Standing in the run is not the member state: only the mark of a started member is.
                    self.lead("--lead", cwd=self.clone)
            self.member('qargi review check "$OUT"')


if __name__ == "__main__":
    unittest.main(verbosity=2)

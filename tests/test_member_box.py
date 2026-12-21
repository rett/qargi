"""The per-call member sandbox through bin/qargi, including its refusal status."""
import os

# hermetic clears the caller's QARGI_* variables.
REQUIRE = os.environ.get("QARGI_TEST_REQUIRE_SANDBOX") == "1"
import hermetic
import fcntl
import json
import secrets
import shlex
import subprocess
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
        ok, why = member_sandbox.probe("per_call")
        if not ok:
            reason = "skip member sandbox: " + why
            if REQUIRE or member_sandbox.gate.probe_namespaces()[0]:
                self.fail(reason)
            self.skipTest(reason)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)

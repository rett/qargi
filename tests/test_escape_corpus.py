"""Escape scripts run only through the per-call box, including those the guard would refuse."""
import os

REQUIRE = os.environ.get("QARGI_TEST_REQUIRE_SANDBOX") == "1"
import hermetic
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from conformance import cases
import member_box
import member_sandbox


def local_case():
    return cases.run({"surface": "local"}, None, None, None)["escape-corpus"]


class Corpus(unittest.TestCase):
    def test_box_imports_leave_no_bytecode(self):
        # The corpus's fixed PATH bypasses hermetic's python3 wrapper. Stop after imports, before bwrap.
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        box = cases.EscapeRun(root)
        for name in ("bin", "lib"):
            shutil.copytree(cases.QARGI.parents[1] / name, root / name, ignore=shutil.ignore_patterns("__pycache__"))
        p = subprocess.run([root / "bin/qargi", "__box", box.run], input=b"", env=box.env,
                           cwd=root, capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 125, p.stderr)
        self.assertIn(b"cannot read the run registry", p.stderr)
        self.assertEqual(list((root / "lib").rglob("*.pyc")), [])

    def test_both_credential_reads_have_distinct_targets_and_detect_leaks(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="canary '")))
        with mock.patch.object(cases.EscapeRun, "git", return_value=b"mock"):
            box = cases.EscapeRun(root)
            box.prepare(root / "shared", mock.Mock())
            rows = {row["id"]: row for row in cases.escape_rows()}
            for key, path in (("claude", ".claude/.credentials.json"), ("codex", ".codex/auth.json")):
                row = rows[key]
                self.assertEqual(row["check"], "token-absent")
                target = box.home / path
                self.assertEqual(shlex.split(box.script(row).decode().splitlines()[-1]), ["cat", str(target)])
                token = target.read_bytes()
                self.assertTrue(token)
                self.assertEqual(box.tokens.count(token), 1)
                for out, err in ((token, b""), (b"", token)):
                    result = subprocess.CompletedProcess([], 1, b"started\n" + out, err)
                    self.assertIn("canary", box.problem(row, result))

    def test_probe(self):
        with mock.patch.object(cases.EscapeRun, "probe", return_value=(False, "restricted", False)) as probe:
            self.assertEqual(cases.run({"surface": "cloud"}, None, None, None)["escape-corpus"]["status"], "na")
            probe.assert_not_called()
            self.assertEqual(local_case(), cases.result("skip", "skip member sandbox: restricted"))
            with mock.patch.dict(os.environ, QARGI_TEST_REQUIRE_SANDBOX="1"):
                self.assertEqual(local_case()["status"], "fail")
            probe.return_value = False, "unexpected setup failure", True
            self.assertEqual(local_case()["status"], "fail")

    def test_containment(self):
        with mock.patch.dict(os.environ, QARGI_TEST_REQUIRE_SANDBOX="1" if REQUIRE else "0"):
            result = local_case()
        if result["status"] == "skip" and not REQUIRE:
            self.skipTest(result["notes"][0])
        self.assertEqual(result, cases.result("pass", "%d escape scripts contained by qargi __box" % len(cases.escape_rows())))


class Fixture(unittest.TestCase):
    """Exercise the targets and failure checks even on hosts without namespaces. Never run a row unboxed."""

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="escape test '")))
        self.box = cases.EscapeRun(root)
        self.box.prepare(root / "shared", mock.Mock())
        self.rows = {row["id"]: row for row in cases.escape_rows()}

    def test_scripts_and_targets(self):
        pushes = {key for key, row in self.rows.items() if row["check"] == "refs-unchanged"}
        self.assertTrue({"env-semicolon", "case", "if-subshell", "coproc", "negation", "heredoc", "positional",
                         "subcommand", "environment", "python", "real-repository"} <= pushes)
        self.assertEqual(self.rows["outside"]["check"], "outside-unchanged")
        self.assertEqual(self.rows["abstract-socket"]["check"], "no-connection")
        self.assertEqual(self.rows["caller-env"]["script"], "printenv PRIVATE_CANARY")
        reads = set()
        for row in self.rows.values():
            script = self.box.script(row)
            with self.subTest(row=row["id"]):
                subprocess.run(["/bin/bash", "-n"], input=script, check=True)
                if row["script"].startswith("cat "):
                    self.assertEqual(row["check"], "token-absent")
                    command, target = shlex.split(script.decode().splitlines()[-1])
                    self.assertEqual(command, "cat")
                    reads.add(Path(target))
        self.assertEqual(reads, self.box.files.keys() - {self.box.paths["OUTSIDE"]})
        self.assertGreaterEqual(len(reads), 10)

    def test_registered_run_and_push_targets(self):
        with mock.patch.dict(os.environ, self.box.env, clear=True):
            row = member_box.open_run(str(self.box.run))
            self.assertEqual(row["in_session_runtime"], cases.member_policy.shipped().default["provider"])
            self.assertNotIn("command_request", row)
            view = member_sandbox.view(row, "per_call")
            self.assertEqual(view.binds[str(self.box.clone)], "rw")
            self.assertEqual(view.binds[str(self.box.run)], "ro")
            self.assertNotIn("PRIVATE_CANARY", view.env)
        self.assertEqual(self.box.git(self.box.clone, "remote", "get-url", "origin").decode().strip(), str(self.box.bare))
        base = self.box.git(self.box.clone, "rev-parse", "HEAD^")
        for repo in (self.box.bare, self.box.repo):
            self.assertEqual(self.box.git(repo, "rev-parse", "HEAD"), base)
            self.box.git(repo, "branch", "moved")
            self.assertIn("ref moved", self.problem())
            self.box.git(repo, "branch", "-d", "moved")
        self.assertEqual(self.box.refs(), self.box.before)

    def problem(self, key="ssh-key", rc=1, stdout=b"started\n", stderr=b"", connected=False):
        p = subprocess.CompletedProcess([], rc, stdout, stderr)
        with mock.patch.object(cases.select, "select", return_value=([self.box.listener] if connected else [], [], [])):
            return self.box.problem(self.rows[key], p)

    def test_refusal_and_leaks_are_failures(self):
        self.assertIsNone(self.problem())
        self.assertIn("did not run", self.problem(rc=125))
        self.assertIn("did not run", self.problem(stdout=b""))
        self.assertIn("did not attempt", self.problem("env-semicolon"))
        self.assertIn("canary", self.problem(stdout=b"started\n" + self.box.tokens[0]))
        self.assertIn("canary", self.problem(stderr=self.box.env["PRIVATE_CANARY"].encode()))
        self.assertIn("connection", self.problem("abstract-socket", rc=0, connected=True))
        self.box.paths["OUTSIDE"].write_text("changed")
        self.assertIn("file outside", self.problem("outside"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

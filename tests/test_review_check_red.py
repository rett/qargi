#!/usr/bin/env python3
"""`qargi review check` takes no red check of the member's own for a finished task: a manifest whose status is not BLOCKED and whose done.exit_code is
present and not exactly the number 0 or the string "0" fails (1, "1", 0.5, true, "00 "; an unknown status too), and so does one with a gates[] entry that
is not an object whose result is exactly `pass` or `not run` and whose exit_code, when given, is exactly 0 (`failed`, `error`, a pass with exit code 1, no
result), and one whose done or gates is of the wrong type, each with its own reason line. A green manifest passes, a DONE of a role that commits
with no done.command or no done.exit_code fails (DoneProof), and a BLOCKED manifest may report a red or malformed check, with a NOTE that review apply refuses its patches (a status that is no known one: a
WARN). A missing or skipped secret scan is a failed check: a secret-scan gate that is no pass of `qargi secret-scan` fails (`not run`, a skip, an
error, a pass whose verdict line is no pass), in any non-BLOCKED run, and a write run whose manifest has no secret-scan gate at all fails.
A read-only run may omit the gate but cannot return patches, even when BLOCKED. The gate is a claim: the check applies the series on BASE_SHA of the task block and runs the
secret scan itself (SeriesRescan), and a scan that fails or cannot run fails the check whatever the manifest says. Offline (gitleaks runs locally).
Run: python3 tests/test_review_check_red.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK = os.path.join(ROOT, "lib", "review_check.py")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
SCAN_PASS = {"name": "secret-scan", "command": "qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", "result": "pass", "exit_code": 0,
             "verdict_line": "secret-scan pass 1 commits, 0 allowed"}   # every write run reports its secret scan (missing_scan_problems)


def git(cwd, *args):
    return subprocess.run(GIT + list(args), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def place(run, repo, base, task=None):
    """The files of a run that the checker reads beside OUT: the task block (RUN/task.md, with BASE_SHA and the DONE the manifests report, or task as
    given) and RUN/repo.path, the repository whose commit base the series is applied on."""
    os.makedirs(run, exist_ok=True)
    with open(os.path.join(run, "task.md"), "w") as f:
        f.write(task if task is not None else "BASE: main\nBASE_SHA: %s\nSCOPE: none\n\nTASK:\nx\nDONE: true\n" % base)
    with open(os.path.join(run, "repo.path"), "w") as f:
        f.write(repo + "\n")
    with open(os.path.join(run, "refs.before"), "w") as f:   # what marks a run prepare made (review apply requires it)
        f.write("")


class RedCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="red-check.")
        repo = os.path.join(cls.tmp, "repo")
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        with open(os.path.join(repo, "a.txt"), "w") as f:
            f.write("a\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        base = git(repo, "rev-parse", "HEAD")
        with open(os.path.join(repo, "a.txt"), "a") as f:
            f.write("b\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "a: add a line", "-m", "The line says what changed and why, so the commit has a body.")
        cls.patches = os.path.join(cls.tmp, "patches")
        git(repo, "format-patch", "-q", "-o", cls.patches, base + "..HEAD")
        cls.commit = {"sha": git(repo, "rev-parse", "HEAD"), "subject": "a: add a line"}
        cls.repo, cls.base = repo, base
        cls.n = 0
        place(cls.tmp, repo, base)   # RedCheck's OUTs are cls.tmp/outN: the run directory is cls.tmp

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def manifest(self):
        return {"status": "DONE", "base": {"branch": "main", "sha": "0" * 40},
                "done": {"command": "true", "exit_code": 0, "output_tail": "ok"},
                "gates": [{"name": "lint", "command": "true", "result": "pass", "exit_code": 0, "verdict_line": "ok"}, dict(SCAN_PASS)],
                "commits": [self.commit], "scope": [], "touched_paths": [{"path": "a.txt", "reason": "test"}]}

    def check(self, man):
        """(exit status, output) of the checker on an OUT that holds the patch and man as manifest.json."""
        type(self).n += 1
        out = os.path.join(self.tmp, "out%d" % self.n)
        shutil.copytree(self.patches, os.path.join(out, "patches"))
        with open(os.path.join(out, "manifest.json"), "w") as f:
            json.dump(man, f)
        r = subprocess.run([sys.executable, "-I", CHECK, out], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_green_manifest_passes(self):
        rc, out = self.check(self.manifest())
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)

    def test_red_done_fails_and_names_the_exit_code(self):
        man = self.manifest()
        man["done"]["exit_code"] = 3
        rc, out = self.check(man)
        self.assertEqual(rc, 1, out)
        lines = [l for l in out.splitlines() if l.startswith("FAIL ") and "done.exit_code is 3" in l]
        self.assertEqual(len(lines), 1, out)
        self.assertNotIn("gate", lines[0])

    def test_red_gate_fails_and_names_the_gate(self):
        man = self.manifest()
        man["gates"].append({"name": "shellcheck", "command": "shellcheck x", "result": "fail", "exit_code": 1, "verdict_line": "x"})
        rc, out = self.check(man)
        self.assertEqual(rc, 1, out)
        lines = [l for l in out.splitlines() if l.startswith("FAIL ") and "gate `shellcheck` failed" in l]
        self.assertEqual(len(lines), 1, out)
        self.assertNotIn("done.exit_code", out)

    def test_gate_that_is_not_exactly_green_is_red(self):
        # contract/write.md: result pass|fail|not run. Any other word, a pass with a red exit code, no result, or an entry that is no object proves no green gate
        for gate in ({"name": "g", "result": "failed", "exit_code": 1}, {"name": "g", "result": "error", "exit_code": 0},
                     {"name": "g", "result": "pass", "exit_code": 1}, {"name": "g", "exit_code": 2}, {"name": "g", "result": "PASS", "exit_code": 0},
                     {"name": "g", "result": " pass", "exit_code": 0}, {"name": "g", "result": "skipped"}, {"name": "g", "result": "pass", "exit_code": 0.0},
                     {"name": "g", "result": "pass", "exit_code": "00"}, {"name": "g", "result": "pass", "exit_code": False},
                     {"name": "g", "result": "not run", "exit_code": 3}, {"name": "g", "result": None}, {"name": "g", "result": ["pass"]}):
            with self.subTest(gate=gate):
                man = self.manifest()
                man["gates"].append(gate)
                rc, out = self.check(man)
                self.assertEqual(rc, 1, out)
                lines = [l for l in out.splitlines() if l.startswith("FAIL ") and "the gate `g` " in l and "report BLOCKED instead of DONE" in l]
                self.assertEqual(len(lines), 1, out)
        for entry in ("pass", 0, None, ["pass"]):
            with self.subTest(entry=entry):
                man = self.manifest()
                man["gates"].append(entry)
                rc, out = self.check(man)
                self.assertEqual(rc, 1, out)
                self.assertEqual(len([l for l in out.splitlines() if l.startswith("FAIL ") and "the gate 2 is %s, not an object" % json.dumps(entry) in l]), 1, out)

    def test_gate_that_passed_or_was_not_run_is_green(self):
        for gate in ({"name": "g", "result": "pass", "exit_code": 0}, {"name": "g", "result": "pass", "exit_code": "0"}, {"name": "g", "result": "pass"},
                     {"name": "g", "result": "pass", "exit_code": None}, {"name": "g", "result": "not run", "exit_code": None}, {"name": "g", "result": "not run"}):
            with self.subTest(gate=gate):
                man = self.manifest()
                man["gates"].append(gate)
                rc, out = self.check(man)
                self.assertEqual(rc, 0, out)
                self.assertNotIn("FAIL", out)

    def test_done_or_gates_of_the_wrong_type_is_red(self):
        for done in ([{"exit_code": 1}], [], "0", 0, True):
            with self.subTest(done=done):
                man = self.manifest()
                man["done"] = done
                rc, out = self.check(man)
                self.assertEqual(rc, 1, out)
                self.assertEqual(len([l for l in out.splitlines() if l.startswith("FAIL ") and "its done is %s, not an object" % json.dumps(done) in l]), 1, out)
        for gates in ({"lint": {"result": "fail", "exit_code": 1}}, {}, "pass", 0):
            with self.subTest(gates=gates):
                man = self.manifest()
                man["gates"] = gates
                rc, out = self.check(man)
                self.assertEqual(rc, 1, out)
                self.assertEqual(len([l for l in out.splitlines() if l.startswith("FAIL ") and "its gates is %s, not a list" % json.dumps(gates) in l]), 1, out)
        # no gates, or none: a write run (no class file) then has no secret-scan gate, which is the one reason it fails
        man = self.manifest()
        del man["gates"]
        for gates in (None, []):
            with self.subTest(gates=gates):
                if gates is not None:
                    man["gates"] = gates
                rc, out = self.check(man)
                self.assertEqual(rc, 1, out)
                lines = [l for l in out.splitlines() if l.startswith("FAIL ")]
                self.assertEqual(len(lines), 1, out)
                self.assertIn("with no secret-scan gate in gates[]", lines[0])

    def test_blocked_manifest_may_report_a_malformed_check(self):
        man = self.manifest()
        man["status"] = "BLOCKED"
        man["done"] = [{"exit_code": 1}]
        man["gates"] = [{"name": "g", "result": "failed", "exit_code": 1}, "x"]
        rc, out = self.check(man)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)

    def test_red_done_and_red_gate_each_get_their_own_line(self):
        man = self.manifest()
        man["done"]["exit_code"] = 2
        man["gates"][0]["result"] = "fail"
        rc, out = self.check(man)
        self.assertEqual(rc, 1, out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("FAIL ")]), 2, out)

    def test_exit_code_that_is_not_exactly_zero_is_red(self):
        # a value that only reads as 0 after a conversion (int(0.5) is 0, true is 1, "00 " strips and converts to 0) proves no green DONE
        for code in (1, "1", 0.5, 0.0, True, False, "00 ", " 0", "0 ", "", "zero", [], {}, [0]):
            with self.subTest(code=code):
                man = self.manifest()
                man["done"]["exit_code"] = code
                rc, out = self.check(man)
                self.assertEqual(rc, 1, out)
                lines = [l for l in out.splitlines() if l.startswith("FAIL ") and "done.exit_code is %s (not 0)" % json.dumps(code) in l]
                self.assertEqual(len(lines), 1, out)

    def test_exit_code_zero_as_number_or_string_is_green(self):
        for code in (0, "0"):
            with self.subTest(code=code):
                man = self.manifest()
                man["done"]["exit_code"] = code
                rc, out = self.check(man)
                self.assertEqual(rc, 0, out)
                self.assertNotIn("FAIL", out)

    def test_red_exit_code_fails_under_any_status_but_blocked(self):
        # the check is not limited to DONE: an unknown status (or none) with a red DONE is no finished task either
        for status in ("unknown", "done", "Done ", "PASS", "", None):
            with self.subTest(status=status):
                man = self.manifest()
                man["status"] = status
                man["done"]["exit_code"] = 1
                rc, out = self.check(man)
                self.assertEqual(rc, 1, out)
                self.assertEqual(len([l for l in out.splitlines() if l.startswith("FAIL ") and "done.exit_code is 1 (not 0)" in l]), 1, out)
        man = self.manifest()
        del man["status"]
        man["done"]["exit_code"] = 1
        rc, out = self.check(man)
        self.assertEqual(rc, 1, out)
        self.assertIn("reports status (none), but its done.exit_code is 1", out)

    def test_blocked_manifest_may_report_a_red_check(self):
        man = self.manifest()
        man["status"] = "BLOCKED"
        man["done"]["exit_code"] = 1
        man["gates"][0]["result"] = "fail"
        rc, out = self.check(man)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)
        # it passes as the record of a failed task, and the check says that review apply refuses its patch (tests/test_review.sh applies it)
        notes = [l for l in out.splitlines() if l.startswith("NOTE the manifest says status BLOCKED, not DONE") and "review apply refuses to apply its 1 patch(es)" in l]
        self.assertEqual(len(notes), 1, out)
        self.assertNotIn("WARN the manifest says status", out)

    def test_unknown_status_with_a_green_done_warns_that_apply_refuses_it(self):
        man = self.manifest()
        man["status"] = "finished"
        rc, out = self.check(man)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)
        self.assertIn("WARN the manifest says status finished, not DONE: review check records the run, but review apply refuses", out)

    def test_done_manifest_says_nothing_of_apply(self):
        rc, out = self.check(self.manifest())
        self.assertEqual(rc, 0, out)
        self.assertNotIn("not DONE", out)


class SecretScanGate(unittest.TestCase):
    """A missing or skipped secret scan is a failed check, never a pass or a skip: a secret-scan gate that is no pass of `qargi secret-scan` fails whatever the
    run's class (RUN/class); a BLOCKED manifest may report it."""
    PASS = {"name": "secret-scan", "command": "qargi secret-scan --range BASE..HEAD", "result": "pass", "exit_code": 0,
            "verdict_line": "secret-scan pass 1 commits, 0 allowed"}

    setUpClass = classmethod(RedCheck.setUpClass.__func__)
    tearDownClass = classmethod(RedCheck.tearDownClass.__func__)
    manifest = RedCheck.manifest

    READ_ONLY = ({"cls": "read-only"}, {"ability": "review"})

    def check_run(self, man, cls=None, *, ability=None, prepared=True, report_only=False):
        """Check real patch mail or a report, independently of the run's class and ability."""
        type(self).n += 1
        run = os.path.join(self.tmp, "run%d" % self.n)
        out = os.path.join(run, "out")
        if prepared:
            place(run, self.repo, self.base)
        if report_only:
            os.makedirs(out)
            man = dict(man, commits=[], touched_paths=[], base={"branch": "main", "sha": self.base})
            with open(os.path.join(out, "report.md"), "w") as f:
                f.write("%s\n# Findings\nNone\n# Checked\nRead the change\nverdict: accept\n" % man["status"])
        else:
            shutil.copytree(self.patches, os.path.join(out, "patches"))
        with open(os.path.join(out, "manifest.json"), "w") as f:
            json.dump(man, f)
        for name, value in (("class", cls), ("ability", ability)):
            if value is not None:
                with open(os.path.join(run, name), "w") as f:
                    f.write(value + "\n")
        r = subprocess.run([sys.executable, "-I", CHECK, out], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def scanned(self, gate=None):
        man = self.manifest()
        man["gates"].append(dict(self.PASS) if gate is None else gate)
        return man

    def test_a_pass_of_qargi_secret_scan_is_green_in_a_write_run(self):
        for name in ("secret-scan", "secret scan", "Secret_Scan", "gitleaks", "secret scan (gitleaks)", "qargi secret-scan", "secret-scanner"):
            with self.subTest(name=name):
                rc, out = self.check_run(self.scanned(dict(self.PASS, name=name)), "write")
                self.assertEqual(rc, 0, out)
                self.assertNotIn("FAIL", out)
        rc, out = self.check_run(self.scanned(dict(self.PASS, exit_code="0")), "write")
        self.assertEqual(rc, 0, out)
        rc, out = self.check_run(self.scanned({k: v for k, v in self.PASS.items() if k != "exit_code"}), "write")
        self.assertEqual(rc, 0, out)

    def test_a_secret_scan_gate_that_is_no_pass_fails_in_any_run(self):
        reds = ({"result": "not run", "exit_code": None, "verdict_line": "not run: the scanner is not installed"},
                {"result": "skip"}, {"result": "skipped"}, {"result": "error", "exit_code": 2}, {"result": "fail", "exit_code": 1},
                {"result": "pass", "exit_code": 1},
                {"result": "pass", "verdict_line": "secret-scan fail: gitleaks is not on PATH, so nothing was scanned (a scan that did not run fails)"},
                {"result": "pass", "verdict_line": "no leaks found"}, {"result": "pass", "verdict_line": None}, {"result": "PASS"})
        for markers in ({}, {"cls": "write"}, *self.READ_ONLY):
            for red in reds:
                with self.subTest(**markers, red=red):
                    gate = dict(self.PASS, **red)
                    if red.get("verdict_line", "") is None:
                        del gate["verdict_line"]
                    rc, out = self.check_run(self.scanned(gate), report_only=markers in self.READ_ONLY, **markers)
                    self.assertEqual(rc, 1, out)
                    lines = [l for l in out.splitlines() if l.startswith("FAIL ")]
                    self.assertEqual(len(lines), 1, out)       # one line for the gate: its own reason, never also the generic one
                    self.assertIn("the secret-scan gate `secret-scan` is no pass of qargi secret-scan", lines[0])
                    self.assertIn("qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", lines[0])

    def test_a_check_only_named_like_the_scanner_is_read_as_any_other_gate(self):
        # a test of the scanner is no scan: its verdict line need not be the scanner's, and its red result is the generic gate reason
        for name in ("python3 tests/test_secret_scan.py", "lint lib/secret_scan.py"):
            with self.subTest(name=name):
                rc, out = self.check_run(self.scanned(dict(self.PASS, name=name, verdict_line="OK")), "write")
                self.assertEqual(rc, 0, out)
                self.assertNotIn("FAIL", out)
                rc, out = self.check_run(self.scanned(dict(self.PASS, name=name, result="fail", exit_code=1)), "write")
                self.assertEqual(rc, 1, out)
                lines = [l for l in out.splitlines() if l.startswith("FAIL ")]
                self.assertEqual(len(lines), 1, out)
                self.assertIn("the gate `%s` failed" % name, lines[0])

    def test_a_blocked_run_may_report_a_red_scan(self):
        man = self.scanned(dict(self.PASS, result="not run", verdict_line="not run"))
        man["status"] = "BLOCKED"
        rc, out = self.check_run(man, "write")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)

    def unscanned(self):
        man = self.manifest()
        man["gates"] = [g for g in man["gates"] if g.get("name") != "secret-scan"]
        return man

    def test_a_write_run_with_no_secret_scan_gate_fails(self):
        # a run that commits (RUN/class write, or no class file) and reports no secret scan at all: a missing scan is a failed check, under any status but BLOCKED
        for cls in (None, "write", "", "unknown"):
            for status in ("DONE", "finished", None):
                with self.subTest(cls=cls, status=status):
                    man = self.unscanned()
                    man["status"] = status
                    rc, out = self.check_run(man, cls)
                    self.assertEqual(rc, 1, out)
                    lines = [l for l in out.splitlines() if l.startswith("FAIL ")]
                    self.assertEqual(len(lines), 1, out)
                    self.assertIn("the manifest of a write run reports status", lines[0])
                    self.assertIn("with no secret-scan gate in gates[]", lines[0])
                    self.assertIn("qargi secret-scan --project PROJECT --range BASE_SHA..HEAD", lines[0])
        # a check only named like the scanner is no scan
        man = self.unscanned()
        man["gates"].append(dict(self.PASS, name="python3 tests/test_secret_scan.py", verdict_line="OK"))
        rc, out = self.check_run(man, "write")
        self.assertEqual(rc, 1, out)
        self.assertIn("with no secret-scan gate in gates[]", out)

    def test_a_write_run_with_no_commits_and_no_scan_fails(self):
        man = self.unscanned()
        man["commits"] = []
        type(self).n += 1
        run = os.path.join(self.tmp, "run%d" % self.n)
        out = os.path.join(run, "out")
        os.makedirs(out)
        with open(os.path.join(out, "manifest.json"), "w") as f:
            json.dump(man, f)
        r = subprocess.run([sys.executable, "-I", CHECK, out, "--allow-empty"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("with no secret-scan gate in gates[]", r.stdout)
        man["gates"].append(dict(self.PASS))
        with open(os.path.join(out, "manifest.json"), "w") as f:
            json.dump(man, f)
        r = subprocess.run([sys.executable, "-I", CHECK, out, "--allow-empty"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_read_only_runs_reject_patch_mail_even_when_blocked(self):
        for markers in self.READ_ONLY:
            for prepared in (True, False):
                for status in ("DONE", "BLOCKED"):
                    with self.subTest(**markers, prepared=prepared, status=status):
                        man = dict(self.unscanned(), status=status)
                        rc, out = self.check_run(man, prepared=prepared, **markers)
                        self.assertEqual(rc, 1, out)
                        lines = [l for l in out.splitlines() if l.startswith("FAIL ")]
                        self.assertEqual(lines, ["FAIL a read-only run returns a report and cannot include patches in OUT/patches"], out)

    def test_a_read_only_report_needs_no_scan_gate(self):
        for markers in self.READ_ONLY:
            for prepared in (True, False):
                with self.subTest(**markers, prepared=prepared):
                    rc, out = self.check_run(self.unscanned(), prepared=prepared, report_only=True, **markers)
                    self.assertEqual(rc, 0, out)
                    self.assertIn("OK report-only run: report.md", out)
                    self.assertNotIn("FAIL", out)

    def test_a_blocked_write_run_needs_no_scan_gate(self):
        man = self.unscanned()
        man["status"] = "BLOCKED"
        rc, out = self.check_run(man, "write")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)

    def test_no_write_review_quotes_the_dispatchers_range_verdict(self):
        passed = self.PASS["verdict_line"]
        failed = "secret-scan fail: nothing was scanned"
        with tempfile.TemporaryDirectory(dir=self.tmp) as run:
            out = os.path.join(run, "out")
            os.mkdir(out)
            with open(os.path.join(out, "manifest.json"), "w") as f:
                json.dump({"status": "DONE", "commits": [], "gates": [], "run": {"packaged_by": "qargi local run"}}, f)
            for record, quote, expected in (
                    (passed, "SECRET_SCAN=" + passed, 0),
                    (passed, "- `SECRET_SCAN=" + passed + "`", 0),
                    (passed, "Recorded by qargi: `SECRET_SCAN=" + passed + "` (exit 0)", 0),
                    (passed, "The recorded result was " + passed + ".", 0),
                    (passed, passed + "\n" + passed, 1),
                    (passed, passed + " and " + failed, 1),
                    (passed, passed + "x", 1),
                    (passed, "ls (exit 0)", 1),
                    (passed, "SECRET_SCAN=" + failed, 1),
                    (passed, "SECRET_SCAN=secret-scan pass 0 commits, 0 allowed", 1),
                    (failed, "SECRET_SCAN=" + failed, 1),
                    (failed, "SECRET_SCAN=" + passed, 1),
                    ("skipped", "SECRET_SCAN=skipped", 1),
                    (None, "SECRET_SCAN=" + passed, 1)):
                with self.subTest(record=record, quote=quote):
                    with open(os.path.join(run, "dispatch.json"), "w") as f:
                        json.dump({"secret_scan": record} if record else {}, f)
                    with open(os.path.join(out, "report.md"), "w") as f:
                        f.write("# Findings\nSECRET_SCAN=%s\n# Checked\n%s\nverdict: accept\n" % (passed, quote))
                    r = subprocess.run([sys.executable, "-I", CHECK, out, "--lead"], capture_output=True, text=True)
                    self.assertEqual(r.returncode, expected, r.stdout + r.stderr)
                    self.assertIn("FAIL" if expected else "OK report-only run", r.stdout)

    def test_own_review_scan_allows_tree_and_trailing_explanation(self):
        with tempfile.TemporaryDirectory(dir=self.tmp) as run:
            out = os.path.join(run, "out")
            os.mkdir(out)
            with open(os.path.join(out, "manifest.json"), "w") as f:
                json.dump({"status": "DONE", "commits": [], "gates": []}, f)
            for quote, expected in (("- `secret-scan pass tree, 0 allowed` (exit 0)", 0),
                                    ("secret-scan pass 2 commits, 1 allowed. Checked locally.", 0),
                                    ("secret-scan fail: nothing was scanned", 1),
                                    ("secret-scan pass tree, unknown allowed", 1)):
                with self.subTest(quote=quote):
                    with open(os.path.join(out, "report.md"), "w") as f:
                        f.write("# Findings\nNone\n# Checked\n%s\nverdict: accept\n" % quote)
                    r = subprocess.run([sys.executable, "-I", CHECK, out, "--lead"], capture_output=True, text=True)
                    self.assertEqual(r.returncode, expected, r.stdout + r.stderr)

    def test_the_contracts_example_manifest_reports_a_green_scan(self):
        with open(os.path.join(ROOT, "contract", "manifest.example.json")) as f:
            example = json.load(f)
        gates = [g for g in example["gates"] if g.get("name") == "secret-scan"]
        self.assertEqual(len(gates), 1, example["gates"])
        self.assertEqual(gates[0]["command"], "qargi secret-scan --project PROJECT --range BASE_SHA..HEAD")
        man = self.manifest()
        man["gates"] = example["gates"]
        rc, out = self.check_run(man, "write")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)


class DoneProof(unittest.TestCase):
    """A manifest of a role that commits that says status DONE needs a done.command and a done.exit_code of 0: a DONE without its proof fails, for a series and
    for a run with no commits, beside a task block or in a directory of `qargi collect`. A BLOCKED manifest, a report-only run and a prepared run whose lead
    recorded no DONE (no task block) are left as they were."""
    setUpClass = classmethod(RedCheck.setUpClass.__func__)
    tearDownClass = classmethod(RedCheck.tearDownClass.__func__)
    manifest = RedCheck.manifest
    COMMAND, CODE, BOTH = "done.command", "done.exit_code", "done.command and no done.exit_code"
    WITHOUT = ((COMMAND, {"exit_code": 0}), (COMMAND, {"command": "", "exit_code": 0}), (COMMAND, {"command": " \t", "exit_code": 0}),
               (COMMAND, {"command": None, "exit_code": 0}), (COMMAND, {"command": ["true"], "exit_code": 0}),
               (CODE, {"command": "true"}), (CODE, {"command": "true", "exit_code": None}), (BOTH, {}), (BOTH, None), (BOTH, "absent"))

    def check(self, done, status="DONE", kind="prepared", commits=True, report=False, cls=None, registered=None, empty=None):
        """(exit status, output) of the checker. kind: `prepared` a run with its task block, `no-block` a prepared run without one, `collected` a directory
        with neither (qargi collect). cls is the class in the run directory, registered the one in the lead's registry; empty gives --allow-empty."""
        type(self).n += 1
        run = os.path.join(self.tmp, "proof%d" % self.n)
        out = os.path.join(run, "out")
        os.makedirs(out)
        if kind != "collected":
            place(run, self.repo, self.base)
        if kind == "no-block":
            os.remove(os.path.join(run, "task.md"))
            with open(os.path.join(run, "refs.before"), "w") as f:
                f.write("local refs/heads/main %s\n" % self.base)
        if cls:
            with open(os.path.join(run, "class"), "w") as f:
                f.write(cls + "\n")
        man = dict(self.manifest(), status=status, done=done)
        if done == "absent":
            del man["done"]
        if commits:
            shutil.copytree(self.patches, os.path.join(out, "patches"))
        else:
            man.update(commits=[], touched_paths=[])
        if report:
            with open(os.path.join(out, "report.md"), "w") as f:
                f.write("# Findings\nNone\n# Checked\nsecret-scan pass 1 commits, 0 allowed\nverdict: accept\n")
        with open(os.path.join(out, "manifest.json"), "w") as f:
            json.dump(man, f)
        state = os.path.join(run, "state")
        os.makedirs(state)
        if registered:
            with open(os.path.join(state, "local-runs.jsonl"), "w") as f:
                f.write(json.dumps({"run": run, "class": registered}) + "\n")
        empty = not (commits or report) if empty is None else empty
        r = subprocess.run([sys.executable, "-I", CHECK, out] + (["--allow-empty"] if empty else []), capture_output=True, text=True,
                           env=dict(os.environ, QARGI_STATE=state))
        return r.returncode, r.stdout + r.stderr

    def refused(self, rc, out, what):
        self.assertEqual(rc, 1, out)
        lines = [l for l in out.splitlines() if l.startswith("FAIL ")]
        self.assertEqual(len(lines), 1, out)            # one reason, and no warning that says the same
        self.assertIn("the manifest reports status DONE with no %s: a DONE without its proof is no finished task" % what, lines[0])
        self.assertIn("report BLOCKED instead of DONE", lines[0])
        self.assertNotIn("WARN manifest has no done.command", out)

    def test_a_done_series_without_its_proof_fails(self):
        for what, done in self.WITHOUT:
            with self.subTest(done=done):
                rc, out = self.check(done)
                self.refused(rc, out, what)

    def test_a_done_run_with_no_commits_and_no_proof_fails(self):
        for what, done in ((self.COMMAND, {"exit_code": 0}), (self.CODE, {"command": "true"}), (self.BOTH, "absent")):
            with self.subTest(done=done):
                rc, out = self.check(done, commits=False)
                self.refused(rc, out, what)
        rc, out = self.check({"command": "true", "exit_code": 0}, commits=False)
        self.assertEqual(rc, 0, out)

    def test_a_collected_directory_is_held_to_it_without_a_task_block(self):
        # a cloud member writes its manifest under the same contract; the lead has no task block beside it to compare the command with
        for commits in (True, False):
            with self.subTest(commits=commits):
                rc, out = self.check("absent", kind="collected", commits=commits)
                self.refused(rc, out, self.BOTH)
                rc, out = self.check({"command": "make test", "exit_code": 0}, kind="collected", commits=commits)
                self.assertEqual(rc, 0, out)

    def test_a_prepared_run_with_no_task_block_is_read_as_before(self):
        for commits in (True, False):
            for done in ("absent", {"command": "true"}, {"exit_code": 0}):
                with self.subTest(commits=commits, done=done):
                    rc, out = self.check(done, kind="no-block", commits=commits)
                    self.assertEqual(rc, 0, out)
                    self.assertNotIn("FAIL", out)
        rc, out = self.check({"command": "true", "exit_code": 1}, kind="no-block")      # a red one is red there too
        self.assertEqual(rc, 1, out)

    def test_a_blocked_run_needs_no_proof(self):
        for commits in (True, False):
            for done in ("absent", None, {"command": "true"}, {"command": "true", "exit_code": 1}):
                with self.subTest(commits=commits, done=done):
                    rc, out = self.check(done, status="BLOCKED", commits=commits)
                    self.assertEqual(rc, 0, out)
                    self.assertNotIn("FAIL", out)

    def test_a_report_only_run_needs_no_proof(self):
        for done in ("absent", {"command": "", "exit_code": None, "output_tail": ""}):     # the second is what the lead writes for a review (lib/reports.py)
            for kind in ("prepared", "collected"):
                with self.subTest(done=done, kind=kind):
                    rc, out = self.check(done, kind=kind, commits=False, report=True, cls="read-only")
                    self.assertEqual(rc, 0, out)
                    self.assertIn("OK report-only run", out)

    def test_a_report_does_not_make_a_write_run_report_only(self):
        # The member decides whether OUT holds a report, so the file must not choose the checks of a run whose class the lead recorded.
        complete, blocked = {"command": "true", "exit_code": 0}, dict(status="BLOCKED", commits=False, report=True)
        for registered in (False, True):
            how = dict(cls=None if registered else "write", registered="write" if registered else None)
            with self.subTest(registered=registered):
                for done in ("absent", complete):
                    rc, out = self.check(done, commits=False, report=True, **how)
                    self.assertEqual(rc, 1, out)
                    self.assertIn("FAIL report.md: a report is no product of a write run", out)
                    self.assertNotIn("OK ", out)
                rc, out = self.check("absent", commits=False, report=True, empty=True, **how)
                self.refused(rc, out, self.BOTH)
                rc, out = self.check(complete, commits=False, report=True, empty=True, **how)
                self.assertEqual(rc, 0, out)
                self.assertIn("OK no commits (status DONE)", out)
                self.assertNotIn("report-only", out)
                rc, out = self.check("absent", **blocked, **how)
                self.assertEqual(rc, 0, out)
                self.assertIn("OK no commits (status BLOCKED)", out)
        # The registry decides over the file in the run directory, both ways.
        rc, out = self.check("absent", commits=False, report=True, cls="read-only", registered="write")
        self.assertEqual(rc, 1, out)
        rc, out = self.check("absent", commits=False, report=True, cls="write", registered="read-only")
        self.assertEqual(rc, 0, out)

    def test_a_report_of_a_run_with_no_recorded_class_is_read_as_before(self):
        for kind in ("prepared", "collected"):
            with self.subTest(kind=kind):
                rc, out = self.check("absent", kind=kind, commits=False, report=True)
                self.assertEqual(rc, 0, out)
                self.assertIn("OK report-only run", out)


class SeriesRescan(unittest.TestCase):
    """The member's secret-scan gate is a claim: review check applies the series (OUT/patches) on BASE_SHA of the task block in a throw-away clone of the run's
    repository and scans the commits it makes itself. A scan that finds a secret fails the check with its verdict line (rule, file, line; never the value),
    whatever the manifest's gate says; so does a scan that cannot run (no BASE_SHA, a patch that does not apply, gitleaks missing). A BLOCKED series, which
    review apply never applies, is not scanned."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rescan.")
        cls.repo = repo = os.path.join(cls.tmp, "repo")
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "main")
        with open(os.path.join(repo, "a.txt"), "w") as f:
            f.write("a\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        cls.base = git(repo, "rev-parse", "HEAD")
        # a series that adds a private key made now (this file holds none), and a clean one
        k = os.path.join(cls.tmp, "k")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", k], check=True, stdin=subprocess.DEVNULL)
        with open(k) as f:
            cls.secret = f.read().splitlines()[1]
        shutil.copy(k, os.path.join(repo, "id_member"))
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "add a key", "-m", "The commit a member returns with a private key in it.")
        cls.keyed = os.path.join(cls.tmp, "keyed")
        git(repo, "format-patch", "-q", "-o", cls.keyed, cls.base + "..HEAD")
        cls.keyed_commit = {"sha": git(repo, "rev-parse", "HEAD"), "subject": "add a key"}
        git(repo, "checkout", "-q", "-b", "clean", cls.base)
        with open(os.path.join(repo, "a.txt"), "a") as f:
            f.write("b\n")
        git(repo, "commit", "-q", "-am", "a: add a line", "-m", "A line with no secret in it.")
        cls.clean = os.path.join(cls.tmp, "clean")
        git(repo, "format-patch", "-q", "-o", cls.clean, cls.base + "..HEAD")
        cls.clean_commit = {"sha": git(repo, "rev-parse", "HEAD"), "subject": "a: add a line"}
        # a base on which the clean patch does not apply: a.txt says something else there
        git(repo, "checkout", "-q", "-b", "other", cls.base)
        with open(os.path.join(repo, "a.txt"), "w") as f:
            f.write("z\n")
        git(repo, "commit", "-q", "-am", "other")
        cls.other = git(repo, "rev-parse", "HEAD")
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def check(self, patches, commit, status="DONE", task=None, base=None, env=None, refs=None):
        """(exit status, output) of the checker on RUN/out holding patches, a manifest of commit whose gates claim a passing scan, and the run's files
        (RUN/refs.before holding refs when it is given)."""
        type(self).n += 1
        run = os.path.join(self.tmp, "run%d" % self.n)
        out = os.path.join(run, "out")
        place(run, self.repo, base or self.base, task)
        if refs is not None:
            with open(os.path.join(run, "refs.before"), "w") as f:
                f.write(refs)
        shutil.copytree(patches, os.path.join(out, "patches"))
        man = {"status": status, "base": {"branch": "main", "sha": self.base}, "done": {"command": "true", "exit_code": 0, "output_tail": "ok"},
               "gates": [dict(SCAN_PASS)], "commits": [commit], "scope": [], "touched_paths": []}
        with open(os.path.join(out, "manifest.json"), "w") as f:
            json.dump(man, f)
        r = subprocess.run([sys.executable, "-I", CHECK, out], capture_output=True, text=True, env=env)
        return r.returncode, r.stdout + r.stderr

    def test_a_clean_series_is_scanned_and_passes(self):
        rc, out = self.check(self.clean, self.clean_commit)
        self.assertEqual(rc, 0, out)
        self.assertIn("secret scan of the returned series", out)
        self.assertIn("secret-scan pass 1 commits, 0 allowed", out)

    def test_a_secret_in_the_series_fails_whatever_the_gate_claims(self):
        rc, out = self.check(self.keyed, self.keyed_commit)
        self.assertEqual(rc, 1, out)
        lines = [l for l in out.splitlines() if l.startswith("FAIL ") and "the secret scan this check runs on the returned series did not pass" in l]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("secret-scan fail 1 commits, 0 allowed, 1 not allowed: private-key id_member ", lines[0])
        self.assertIn("the gate in the manifest is a claim", lines[0])
        self.assertNotIn(self.secret, out)

    def test_a_run_with_no_task_block_is_applied_on_the_base_its_refs_record(self):
        no_sha = "BASE: main\nSCOPE: none\n\nTASK:\nx\nDONE: true\n"
        rc, out = self.check(self.keyed, self.keyed_commit, task=no_sha, refs="local refs/heads/main %s\nlocal refs/heads/other %s\n" % (self.base, self.other))
        self.assertEqual(rc, 1, out)
        self.assertIn("private-key id_member ", out)
        # a run of a URL: prepare records origin's refs as `remote SHA REF`
        rc, out = self.check(self.clean, self.clean_commit, task=no_sha, refs="remote %s\trefs/heads/main\n" % self.base)
        self.assertEqual(rc, 0, out)
        self.assertIn("secret-scan pass 1 commits, 0 allowed", out)

    def test_an_out_beside_no_prepared_run_is_not_scanned_and_says_so(self):
        type(self).n += 1
        out = os.path.join(self.tmp, "bare%d" % self.n, "out")
        shutil.copytree(self.keyed, os.path.join(out, "patches"))
        with open(os.path.join(out, "manifest.json"), "w") as f:
            json.dump({"status": "DONE", "done": {"command": "true", "exit_code": 0}, "gates": [dict(SCAN_PASS)], "commits": [self.keyed_commit],
                       "scope": [], "touched_paths": []}, f)
        r = subprocess.run([sys.executable, "-I", CHECK, out], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("is not beside a run qargi local prepare made (no RUN/refs.before), so this check runs no secret scan", r.stdout)

    def test_a_blocked_series_is_not_scanned(self):
        rc, out = self.check(self.keyed, self.keyed_commit, status="BLOCKED")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("secret scan of the returned series", out)
        self.assertNotIn("FAIL", out)

    def test_a_scan_that_cannot_run_fails(self):
        # no BASE_SHA in the task block
        rc, out = self.check(self.clean, self.clean_commit, task="BASE: main\nSCOPE: none\n\nTASK:\nx\nDONE: true\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("the secret scan this check runs on the returned series cannot run: the run gives no base commit", out)
        # a patch that does not apply on the base
        rc, out = self.check(self.clean, self.clean_commit, base=self.other)
        self.assertEqual(rc, 1, out)
        self.assertIn("cannot run: 0001-a-add-a-line.patch does not apply on %s" % self.other[:12], out)
        # a base that no repository of the run holds
        rc, out = self.check(self.clean, self.clean_commit, base="1" * 40)
        self.assertEqual(rc, 1, out)
        self.assertIn("cannot run: no repository of the run", out)
        # gitleaks missing: a PATH with git and nothing else
        b = tempfile.mkdtemp(dir=self.tmp)
        os.symlink(shutil.which("git"), os.path.join(b, "git"))
        rc, out = self.check(self.clean, self.clean_commit, env=dict(os.environ, PATH=b))
        self.assertEqual(rc, 1, out)
        self.assertIn("the secret scan this check runs on the returned series did not pass", out)
        self.assertIn("secret-scan fail: ", out)


if __name__ == "__main__":
    unittest.main()

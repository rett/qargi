#!/usr/bin/env python3
"""`qargi review check` takes no red check of the member's own for a finished task: a manifest with status DONE whose done.exit_code is present and
not 0 fails, and so does one with a gates[] entry whose result is `fail`, each with its own reason line. A green manifest passes, a manifest with no
done.exit_code is read as before, and a BLOCKED manifest may report a red check. Offline. Run: python3 tests/test_review_check_red.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import copy, json, os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK = os.path.join(ROOT, "lib", "review_check.py")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]


def git(cwd, *args):
    return subprocess.run(GIT + list(args), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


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
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def manifest(self):
        return {"status": "DONE", "base": {"branch": "main", "sha": "0" * 40},
                "done": {"command": "true", "exit_code": 0, "output_tail": "ok"},
                "gates": [{"name": "lint", "command": "true", "result": "pass", "exit_code": 0, "verdict_line": "ok"}],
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

    def test_red_done_and_red_gate_each_get_their_own_line(self):
        man = self.manifest()
        man["done"]["exit_code"] = 2
        man["gates"][0]["result"] = "fail"
        rc, out = self.check(man)
        self.assertEqual(rc, 1, out)
        self.assertEqual(len([l for l in out.splitlines() if l.startswith("FAIL ")]), 2, out)

    def test_missing_exit_code_is_read_as_before(self):
        man = self.manifest()
        del man["done"]["exit_code"]
        rc, out = self.check(man)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)
        man2 = copy.deepcopy(man)
        del man2["done"]
        rc, out = self.check(man2)
        self.assertEqual(rc, 0, out)

    def test_blocked_manifest_may_report_a_red_check(self):
        man = self.manifest()
        man["status"] = "BLOCKED"
        man["done"]["exit_code"] = 1
        man["gates"][0]["result"] = "fail"
        rc, out = self.check(man)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("FAIL", out)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""When a case that needs the owner's signature tools may be skipped (tests/owner_sig_harness.py unusable(), tests/fixtures.sh owner_tools): only where the product
itself refuses the tools and uid 0 is not mapped. On a normal host, and always on CI, not one of these cases is skipped.
Offline. Run: python3 tests/test_owner_tools_skip.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import glob
import importlib
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
import owner_sig_harness as H  # noqa: E402

HARNESS = os.path.join(HERE, "owner_sig_harness.py")
CI = os.environ.get("CI") == "true" or os.environ.get("GITHUB_ACTIONS") == "true"
NORMAL = H.owner_uid_mapped()                                 # uid 0 is a uid here, as on every host outside a user namespace


def refuses(code):
    def tool():
        raise H.O.OwnerSigError(code, "the directory /usr/bin is owned by uid 65534, not 0")
    return tool


def good():
    return "/usr/bin/true"


def text(name):
    with open(os.path.join(HERE, name), encoding="utf-8") as f:
        return f.read()


def users(word, ending):
    names = (os.path.basename(p) for p in glob.glob(os.path.join(HERE, "test_*" + ending)))
    return sorted(n for n in names if n != os.path.basename(__file__) and re.search(word, text(n), re.M))


class Reason(unittest.TestCase):
    def test_only_an_unmapped_owner_and_the_products_own_refusal_together(self):
        for code in ("keygen-unsafe", "git-unsafe"):
            self.assertIn(code, H.unusable((good, refuses(code)), mapped=False))
            self.assertIsNone(H.unusable((good, refuses(code)), mapped=True), "a tool that is not root's on a host with uid 0 is a failure")
        for code in ("keygen-missing", "git-missing", "usage"):
            self.assertIsNone(H.unusable((refuses(code),), mapped=False), code)
        self.assertIsNone(H.unusable((good, good), mapped=False), "the product takes the tools: nothing is skipped")

    def test_what_a_uid_map_says(self):
        for want, rows in ((True, ("         0          0 4294967295\n", "0 1000 1\n", "1 100000 65536\n0 1000 1\n", "", "no map\n")),
                           (False, ("1000 1000 1\n", "      1000       1000          1\n1001 100000 5\n"))):
            for row in rows:
                self.assertIs(H.owner_uid_mapped(row), want, row)

    def test_a_namespace_without_uid_0_gives_the_reason(self):
        argv = ["bwrap", "--unshare-user", "--uid", "1000", "--gid", "1000", "--dev-bind", "/", "/", "--"]
        if os.geteuid() == 0 or subprocess.run(argv + ["true"], capture_output=True).returncode != 0:
            self.skipTest("this host cannot make a user namespace with another uid (bwrap)")
        r = subprocess.run(argv + [sys.executable, HARNESS], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertRegex(r.stdout, r"^skip: the owner's signature tools are refused here, for uid 0 is not mapped in this user namespace: keygen-unsafe: .* owned by uid \d+, not 0\n$")


class NothingIsSkipped(unittest.TestCase):
    def setUp(self):
        if CI:
            self.assertTrue(NORMAL, "CI runs where uid 0 is mapped")
        elif not NORMAL:
            self.skipTest("uid 0 is not mapped here: this is where the cases are skipped")

    def test_no_reason_on_this_host(self):
        self.assertIsNone(H.UNUSABLE)
        r = subprocess.run([sys.executable, HARNESS], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (1, "", ""))

    def test_no_python_case_carries_a_skip(self):
        marked = 0
        for name in users(r"^\s*@H\.needs_owner_tools", ".py"):
            marked += len(re.findall(r"^\s*@H\.needs_owner_tools", text(name), re.M))
            module = importlib.import_module(name[:-3])
            for case in vars(module).values():
                if isinstance(case, type) and issubclass(case, unittest.TestCase):
                    for test in [case] + [getattr(case, t) for t in dir(case) if t.startswith("test")]:
                        self.assertFalse("owner's signature tools" in str(getattr(test, "__unittest_skip_why__", "")), (name, test))
        self.assertGreater(marked, 50)

    def test_no_shell_case_is_left_out(self):
        names = users(r"\bowner_tools ", ".sh")
        self.assertGreater(len(names), 3)
        for name in names:
            self.assertNotRegex(text(name), r"(?m)^\s*owner_tools *\(\)|owner_sig_harness\.py unusable|UNUSABLE", name)
        ask = 'cd "$1/.." && . tests/fixtures.sh && owner_tools "a case" && echo runs; ROOT=$PWD; cd / && owner_tools "a case" && echo "runs elsewhere"'
        r = subprocess.run(["bash", "-c", ask, "bash", HERE], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "runs\nruns elsewhere\n", ""))


if __name__ == "__main__":
    unittest.main()

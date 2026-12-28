#!/usr/bin/env python3
"""The comments of the shell and Python files stay within the caps of tests/comment_lint.py or the numbers of tests/comment-budget.txt, and those
numbers only shrink; then the lint on texts of its own. Offline. Run: python3 tests/test_comment_lint.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import os, subprocess, tempfile, unittest

import comment_lint as L

FILE = "tests/comment-budget.txt"


def git(root, *args):
    r = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def raised(root, budget):
    """What BUDGET raises over any budget that develop had, up to where HEAD left it; None: it had none. With the tip alone a rise already on develop would be
    compared with itself."""
    base = git(root, "merge-base", "HEAD", "origin/develop").strip()
    old = base and [git(root, "show", c + ":" + FILE) for c in git(root, "log", "--first-parent", "--format=%H", base, "--", FILE).split()]
    return sorted({m for text in old for m in L.raised(L.read_budget(text)[0], budget)}) if old else None


class Repository(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sizes = {rel: L.measure(rel, text) for rel, text in L.files(L.ROOT)}
        with open(L.BUDGET, encoding="utf-8") as f:
            cls.budget, cls.bad = L.read_budget(f.read())

    def test_every_file_is_within_the_caps_or_its_budget(self):
        self.assertGreater(len(self.sizes), 100)
        found = self.bad + L.problems(self.sizes, self.budget)
        self.assertEqual(found, [], "\n" + "\n".join(found))

    def test_the_budget_only_shrinks(self):
        found = raised(L.ROOT, self.budget)
        if found is None:
            self.skipTest("origin/develop is not here, or has had no " + FILE)
        self.assertEqual(found, [], "a number of %s is never raised: cut comments" % FILE)


class Shrinks(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        git(self.root, "init", "-q", "-b", "develop")
        git(self.root, "config", "user.name", "t")
        git(self.root, "config", "user.email", "t@example.invalid")
        os.mkdir(os.path.join(self.root, "tests"))

    def commit(self, text, push=False):
        with open(os.path.join(self.root, FILE), "w") as f:
            f.write(text)
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "x")
        if push:
            git(self.root, "update-ref", "refs/remotes/origin/develop", "HEAD")
        return raised(self.root, L.read_budget(text)[0])

    def test_on_a_branch_and_on_develop_itself(self):
        self.assertIsNone(self.commit("a long=9\n"))
        self.assertEqual(self.commit("a long=9\n", push=True), [])
        self.assertEqual(self.commit("a long=5\n", push=True), [])
        git(self.root, "checkout", "-q", "-b", "cut")
        self.assertEqual(self.commit("a long=4\n"), [])
        self.assertEqual(self.commit("a long=5\nb long=1\n"), ["b: long none -> 1"])
        self.assertEqual(self.commit("a long=6\n"), ["a: long 5 -> 6"])
        git(self.root, "checkout", "-q", "develop")
        for _ in range(2):                                              # the second push has the rise in the one before it
            self.assertEqual(self.commit("a long=6\n", push=True), ["a: long 5 -> 6"])


class Scanner(unittest.TestCase):
    def bodies(self, rel, text):
        return [b for _, b, _ in (L.python_comments if rel.endswith(".py") else L.shell_comments)(text)]

    def test_shell(self):
        text = ("#!/bin/bash\n# one\nx=${a#b} y=${#a} z=\"# no\" w='# no\n# no' # two\ncat <<'EOF' # three\n# no\nEOF\ncat <<-E\n\t# no\n\tE\n"
                "v=\"$(cat <<<x # four\n)\" u=$'\\'# no'; f() { :; } # five\ng '#' a#b \\# \"\\\"# no\"\n")
        self.assertEqual(self.bodies("a.sh", text), ["#!/bin/bash", "# one", "# two", "# three", "# four", "# five"])

    def test_python(self):
        text = ('"""module"""\n# one\nx = "# no"  # two\ny = {"a":\n     "no"}\n\n\ndef f(a={"b": 1},\n      c=":"):  # three\n    r"""doc f"""\n    return """# no\n'
                'def g():\n    "no"\n"""\n\n\nclass C:\n    \'doc C\'\n    s = "def h(): \'no\'"\n')
        self.assertEqual(self.bodies("a.py", text), ['"""module"""', "# one", "# two", "# three", '"""doc f"""', "'doc C'"])


class Rules(unittest.TestCase):
    CODE = "true\n" * 4000

    def size(self, text, rel="a.sh"):
        return L.measure(rel, text)[0]

    def test_a_header_and_a_block_have_a_cap_of_their_own(self):
        at_cap, over = "# " + "x" * 397 + "\n# " + "x" * 78 + "\n", "# " + "x" * 398 + "\n# " + "x" * 78 + "\n"
        self.assertEqual(self.size("true\n" + at_cap + self.CODE)["long"], 0)
        self.assertEqual(self.size("true\n" + over + self.CODE)["long"], 1)
        self.assertEqual(self.size("#!/bin/bash\n" + over + self.CODE), dict.fromkeys(L.KEYS, 0))
        self.assertEqual(self.size("#!/bin/bash\n# " + "x" * L.HEADER + "\n" + self.CODE)["header"], L.HEADER + 2)
        self.assertEqual(self.size('"""' + "x" * L.HEADER + '"""\n' + "x = 1\n" * 4000, "a.py")["header"], L.HEADER + 6)

    def test_the_share_counts_from_the_size_of_a_header(self):
        line = "true  # " + "x" * 98 + "\n"
        self.assertEqual(self.size(line * 8)["share"], 0)
        self.assertGreater(self.size(line * 9)["share"], 90)

    def test_words_of_history(self):
        for words in ("it used to fail", "the guard of 2b41028 refused", "finding 7", "round 4", "since 2026-12-13", "until now"):
            self.assertEqual(self.size("true # %s\n" % words)["history"], 1, words)
        for words in ("a run that no longer exists", "an ed25519 key", "used to sign", "the old file stays", "0123456789ab", "deadbeef"):
            self.assertEqual(self.size("true # %s\n" % words)["history"], 0, words)

    def test_what_is_not_counted(self):
        long = "x" * 5000
        zero = dict.fromkeys(L.KEYS, 0)
        self.assertEqual(self.size("cat <<E\n# %s\nE\n# shellcheck disable=SC2016 # %s\n" % (long, long)), zero)
        self.assertEqual(self.size('"""%s"""\nprint(__doc__)\n' % long, "a.py"), zero)
        self.assertNotEqual(self.size('"""%s"""\nprint(f.__doc__)\n' % long, "a.py"), zero)
        self.assertEqual(self.size('def f():\n    """R1: %s"""\n' % long, "tests/test_seat_contract.py"), zero)
        self.assertGreater(self.size("import a  # noqa: F401 (%s)\n" % long, "a.py")["long"], 0)

    def test_the_budget(self):
        sizes = {"a": ({"share": 30, "header": 0, "long": 90, "history": 0}, [("long", 7, 570)]), "b": (dict.fromkeys(L.KEYS, 0), [])}
        self.assertEqual(L.read_budget("# c\na share=30 long=90\n"), ({"a": {"share": 30, "long": 90}}, []))
        for bad in ("a", "a share", "a size=3", "a share=1\na share=2"):
            self.assertEqual(len(L.read_budget(bad)[1]), 1, bad)
        self.assertEqual(L.problems(sizes, {"a": {"share": 30, "long": 95}}), [])
        over = L.problems(sizes, {"a": {"share": 30}})
        self.assertEqual(len(over), 1)
        self.assertIn("line 7 (570)", over[0])
        cut = {"a": {"share": 40, "long": 90}, "b": {"history": 1}, "gone": {"header": 900}}
        self.assertEqual((L.problems(sizes, cut), L.note(sizes, cut)[:15]), ([], "3 in the budget"))
        self.assertEqual(L.note(sizes, {"a": {"share": 30, "long": 90}}), "")
        self.assertEqual(L.raised({"a": {"share": 30}}, {"a": {"share": 29}}), [])
        self.assertEqual(len(L.raised({"a": {"share": 30}}, {"a": {"share": 31, "long": 1}, "b": {"history": 1}})), 3)
        self.assertEqual(L.read_budget(L.lowered(sizes, None))[0], {"a": {"share": 30, "long": 90}})
        self.assertEqual(L.read_budget(L.lowered(sizes, {"a": {"share": 40, "long": 50}}))[0], {"a": {"share": 30, "long": 50}})


if __name__ == "__main__":
    unittest.main(verbosity=1)

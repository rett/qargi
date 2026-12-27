#!/usr/bin/env python3
"""The comments of the shell and Python files stay within the caps of tests/comment_lint.py or the numbers of tests/comment-budget.txt, and those
numbers only shrink; then the lint on texts of its own. Offline. Run: python3 tests/test_comment_lint.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import subprocess, unittest

import comment_lint as L


def git(*args):
    r = subprocess.run(["git", "-C", L.ROOT] + list(args), capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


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
        base = git("merge-base", "HEAD", "origin/develop")
        old = base and git("show", base.strip() + ":tests/comment-budget.txt")
        if not old:
            self.skipTest("no tests/comment-budget.txt at a merge base with origin/develop")
        self.assertEqual(L.raised(L.read_budget(old)[0], self.budget), [], "a number of tests/comment-budget.txt is never raised: cut comments")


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
        self.assertEqual(len(L.problems(sizes, {"a": {"share": 40, "long": 90}, "b": {"history": 1}, "gone": {"header": 900}})), 3)
        self.assertEqual(L.raised({"a": {"share": 30}}, {"a": {"share": 29}}), [])
        self.assertEqual(len(L.raised({"a": {"share": 30}}, {"a": {"share": 31, "long": 1}, "b": {"history": 1}})), 3)
        self.assertEqual(L.read_budget(L.lowered(sizes, None))[0], {"a": {"share": 30, "long": 90}})
        self.assertEqual(L.read_budget(L.lowered(sizes, {"a": {"share": 40, "long": 50}}))[0], {"a": {"share": 30, "long": 50}})


if __name__ == "__main__":
    unittest.main(verbosity=1)

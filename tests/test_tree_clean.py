#!/usr/bin/env python3
"""No tracked file is of a kind that a workplace's check of outgoing commits refuses (CONTRIBUTING.md says why): the texts of MARKERS, a link, a submodule, a path
element of NAMES, a file over SIZE. Not a secret scan. A finding names the file and the line, never the text. Offline. Run: python3 tests/test_tree_clean.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import os, subprocess, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# In two parts, so that this file passes its own test.
MARKERS = [b"sk-ant-" + end for end in (b"api", b"admin", b"oat", b"ort", b"sid")] + [b"claudeAi" + b"Oauth"]
NAMES = (b".credentials.json", b"active_config", b".git")
MODES = {"120000": "a symbolic link", "160000": "a submodule"}
SIZE = 4 * 1024 * 1024


def git(root, *args):
    return subprocess.run(["git", "-C", root] + list(args), check=True, capture_output=True).stdout


def path_problems(path):
    shown = path
    for m in MARKERS:
        shown = shown.replace(m, b"[...]")
    out = ["the path holds the start of a credential"] if shown != path else []
    out += ["the path has an element named %s" % n.decode() for n in NAMES if n in path.split(b"/")]
    return os.fsdecode(shown), out


def problems(root):
    """-> [message] for the files in the index of root, read from its work tree."""
    out = []
    for entry in git(root, "ls-files", "--stage", "-z").split(b"\0")[:-1]:
        meta, path = entry.split(b"\t", 1)
        shown, found = path_problems(path)
        full = os.path.join(os.fsencode(root), path)
        kind = MODES.get(meta.split()[0].decode()) or (MODES["120000"] if os.path.islink(full) else None)
        if kind:
            found.append(kind)
        elif os.path.exists(full):
            with open(full, "rb") as f:
                data = f.read()
            if len(data) > SIZE:
                found.append("%d bytes, more than %d" % (len(data), SIZE))
            if any(m in data for m in MARKERS):
                found += ["line %d holds the start of a credential: build it at run time from two parts" % n
                          for n, line in enumerate(data.split(b"\n"), 1) if any(m in line for m in MARKERS)]
        out += ["%s: %s" % (shown, x) for x in found]
    return out


class Tree(unittest.TestCase):
    def test_the_tracked_files_of_the_repository(self):
        self.assertGreater(git(ROOT, "ls-files", "-z").count(b"\0"), 500)
        found = problems(ROOT)
        self.assertEqual(found, [], "\n" + "\n".join(found))


class Check(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = t.name
        git(self.root, "init", "-q")

    def put(self, name, data=b"plain\n"):
        with open(os.path.join(os.fsencode(self.root), name), "wb") as f:
            f.write(data)
        git(self.root, "add", "-A")

    def test_a_clean_tree(self):
        self.put(b"a.txt", b"sk-ant- api, .credentials.json and active_config in a text\n")
        self.put(b"at-the-limit", b"x" * SIZE)
        self.put(b".gitignore")
        self.assertEqual(problems(self.root), [])

    def test_each_marker_is_found_by_file_and_line_and_not_printed(self):
        for m in MARKERS:
            self.put(b"a.txt", b"one\n\xff\0" + m + b"03\n")
            found = problems(self.root)
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].startswith("a.txt: line 2 "), found)
            self.assertNotIn(m.decode(), found[0])

    def test_a_marker_in_a_path(self):
        for m in MARKERS:
            shown, found = path_problems(b"d/" + m + b"/f")
            self.assertEqual((shown, len(found)), ("d/[...]/f", 1))

    def test_links(self):
        self.put(b"a.txt")
        os.symlink("a.txt", os.path.join(self.root, "link"))
        os.symlink("nowhere", os.path.join(self.root, "dangling"))
        git(self.root, "add", "-A")
        git(self.root, "update-index", "--add", "--cacheinfo", "160000," + "1" * 40 + ",sub")
        self.assertEqual(problems(self.root), ["dangling: a symbolic link", "link: a symbolic link", "sub: a submodule"])

    def test_a_file_replaced_by_a_link_that_is_not_added(self):
        self.put(b"a.txt")
        os.unlink(os.path.join(self.root, "a.txt"))
        os.symlink("/", os.path.join(self.root, "a.txt"))
        self.assertEqual(problems(self.root), ["a.txt: a symbolic link"])

    def test_refused_names(self):
        self.put(b".credentials.json")
        self.assertEqual(problems(self.root), [".credentials.json: the path has an element named .credentials.json"])
        for path in (b"a/active_config", b"active_config/b", b"a/.git/config"):
            self.assertEqual(len(path_problems(path)[1]), 1, path)
        for path in (b"my.credentials.json", b"active_config.py", b".github/x", b".gitignore"):
            self.assertEqual(path_problems(path)[1], [], path)

    def test_a_file_over_the_size(self):
        self.put(b"big", b"x" * (SIZE + 1))
        self.assertEqual(problems(self.root), ["big: %d bytes, more than %d" % (SIZE + 1, SIZE)])


if __name__ == "__main__":
    unittest.main(verbosity=1)

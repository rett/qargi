#!/usr/bin/env python3
"""lib/checkout_exclude.py, the exclude line of each file qargi writes in a checkout: the exact anchored, escaped line, which hides that
one path and no other; the owner's lines kept byte for byte; a second add or remove changes nothing; the line removed again; a linked
worktree writes the file git resolves for it (its repository's); a tracked path refused with checkout-tracked-conflict and nothing
written; the file locked against writers at the same time; no write through a symbolic link. And the writer the link engine
(lib/linker.py, behind packs link and project link) is, in each of its modes: the plan shows the lines, link adds them first and a failed
link that put everything back takes them out again, the lines of removed entries and of an unlink go, a tracked path is refused in the
plan, and scope user writes none. Offline, temporary directories only. Run: python3 tests/test_checkout_exclude.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import fcntl
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import checkout_exclude as CE  # noqa: E402
import linker  # noqa: E402

TOOL = os.path.join(ROOT, "lib", "checkout_exclude.py")


def git(repo, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.net", "-C", repo] + list(args), capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError("git %s: %s" % (" ".join(args), r.stderr))
    return r.stdout


def cli(*args):
    return subprocess.run([sys.executable, "-I", TOOL] + list(args), capture_output=True, text=True)


def touch(path, text="x\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def raw(path):
    with open(path, "rb") as f:
        return f.read()


def untracked(repo):
    """The untracked paths git status shows, each file on its own."""
    out = subprocess.run(["git", "-C", repo, "status", "--porcelain", "-z", "-uall"], capture_output=True).stdout
    return sorted(os.fsdecode(e[3:]) for e in out.split(b"\0") if e.startswith(b"?? "))


class Base(unittest.TestCase):
    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp())
        self.repo = os.path.join(self.t, "repo")
        git(self.t, "init", "-q", self.repo)
        self.x = os.path.join(self.repo, ".git", "info", "exclude")
        os.makedirs(os.path.dirname(self.x), exist_ok=True)

    def tearDown(self):
        subprocess.run(["rm", "-rf", self.t])


class Line(unittest.TestCase):
    def test_the_line_is_anchored_and_escaped(self):
        self.assertEqual(CE.line_of(".claude/skills"), "/.claude/skills")
        self.assertEqual(CE.line_of("a*b"), "/a\\*b")
        self.assertEqual(CE.line_of("q?x/[ab]"), "/q\\?x/\\[ab]")
        self.assertEqual(CE.line_of("b\\c"), "/b\\\\c")
        self.assertEqual(CE.line_of("#h"), "/#h")
        self.assertEqual(CE.line_of("!n"), "/!n")
        self.assertEqual(CE.line_of("tr  "), "/tr\\ \\ ")
        self.assertEqual(CE.line_of("a b/c"), "/a b/c")

    def test_a_path_that_has_no_line_is_a_caller_defect(self):
        for bad in ("", "/abs", "a//b", "a/./b", "../x", "a/..", ".", ".git/info/exclude", "a\nb", "a\tb", "x/"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                CE.line_of(bad)
        r = cli("line", "../x")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_the_command_prints_the_lines(self):
        r = cli("line", "a*b", ".rt/agents")
        self.assertEqual((r.returncode, r.stdout), (0, "/a\\*b\n/.rt/agents\n"))


class Exact(Base):
    def test_each_line_hides_its_path_and_no_other(self):
        names = ["a*b", "axb", "q?x", "qyx", "[ab]", "a", "b\\c", "bc", "tr ", "tr", "t\t", "t", "#h", "!n", "d/e f", "d/ef"]
        for n in names:
            touch(os.path.join(self.repo, n))
        hide = ["a*b", "q?x", "[ab]", "b\\c", "tr ", "#h", "!n", "d/e f"]
        path, added = CE.add(self.repo, [n for n in hide if "\t" not in n])
        self.assertEqual(path, self.x)
        self.assertEqual(len(added), len(hide))
        self.assertEqual(untracked(self.repo), sorted(["axb", "qyx", "a", "bc", "tr", "t\t", "t", "d/ef"]))

    def test_a_directory_line_hides_what_is_below_it(self):
        touch(os.path.join(self.repo, ".rt", "agents", "a.md"))
        touch(os.path.join(self.repo, ".rt", "other.md"))
        CE.add(self.repo, [".rt/agents"])
        self.assertEqual(untracked(self.repo), [".rt/other.md"])

    def test_a_link_is_hidden_by_its_line(self):
        os.makedirs(os.path.join(self.repo, ".rt"))
        os.symlink(self.t, os.path.join(self.repo, ".rt", "skills"))
        CE.add(self.repo, [".rt/skills"])
        self.assertEqual(untracked(self.repo), [])


class Lines(Base):
    def test_the_owners_lines_stay_byte_for_byte(self):
        mine = b"# mine\nbuild/\n\n*.log\r\n/x\n"
        with open(self.x, "wb") as f:
            f.write(mine)
        CE.add(self.repo, [".rt/agents"])
        self.assertEqual(raw(self.x), mine + b"/.rt/agents\n")
        CE.remove(self.repo, [".rt/agents"])
        self.assertEqual(raw(self.x), mine)

    def test_a_file_without_a_last_newline_gets_one_before_the_line(self):
        with open(self.x, "wb") as f:
            f.write(b"build/")
        CE.add(self.repo, ["one"])
        self.assertEqual(raw(self.x), b"build/\n/one\n")

    def test_a_second_add_changes_nothing(self):
        with open(self.x, "wb") as f:
            f.write(b"build/\n")
        self.assertEqual(CE.add(self.repo, ["one", "two"])[1], ["/one", "/two"])
        before = os.stat(self.x)
        self.assertEqual(CE.add(self.repo, ["two", "one"])[1], [])
        after = os.stat(self.x)
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
        self.assertEqual(raw(self.x), b"build/\n/one\n/two\n")

    def test_a_line_already_there_is_not_written_again(self):
        with open(self.x, "wb") as f:
            f.write(b"/one\n")
        self.assertEqual(CE.add(self.repo, ["one", "one"])[1], [])
        self.assertEqual(raw(self.x), b"/one\n")

    def test_remove_takes_only_its_lines_and_a_second_remove_changes_nothing(self):
        with open(self.x, "wb") as f:
            f.write(b"/one\nbuild/\n/two\n/one\n")
        self.assertEqual(CE.remove(self.repo, ["one"])[1], ["/one"])
        self.assertEqual(raw(self.x), b"build/\n/two\n")
        before = os.stat(self.x)
        self.assertEqual(CE.remove(self.repo, ["one"])[1], [])
        self.assertEqual(os.stat(self.x).st_mtime_ns, before.st_mtime_ns)

    def test_remove_without_a_file_makes_none(self):
        os.unlink(self.x) if os.path.exists(self.x) else None
        self.assertEqual(CE.remove(self.repo, ["one"])[1], [])
        self.assertFalse(os.path.lexists(self.x))

    def test_add_makes_the_file_and_its_directory(self):
        subprocess.run(["rm", "-rf", os.path.dirname(self.x)])
        CE.add(self.repo, ["one"])
        self.assertEqual(raw(self.x), b"/one\n")

    def test_the_mode_of_the_file_stays(self):
        with open(self.x, "wb") as f:
            f.write(b"build/\n")
        os.chmod(self.x, 0o640)
        CE.add(self.repo, ["one"])
        self.assertEqual(os.stat(self.x).st_mode & 0o777, 0o640)

    def test_the_command_adds_and_removes(self):
        r = cli("add", "--verb", "agent add", "--project", "alpha", self.repo, "one", "two")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(raw(self.x).splitlines()[-2:], [b"/one", b"/two"])
        r = cli("remove", self.repo, "two")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(b"/two", raw(self.x).splitlines())
        self.assertIn(b"/one", raw(self.x).splitlines())


class Case(Base):
    """core.ignoreCase: git matches a line regardless of case, so a line must not be written while another case variant exists."""

    def test_a_case_variant_refuses_the_line_when_git_ignores_case(self):
        touch(os.path.join(self.repo, ".rt", "Agents", "theirs.md"))
        with open(self.x, "wb") as f:
            f.write(b"build/\n")
        git(self.repo, "config", "core.ignorecase", "true")
        r = cli("add", self.repo, ".rt/agents")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("core.ignoreCase is true", r.stderr)
        self.assertEqual(raw(self.x), b"build/\n")
        self.assertEqual(untracked(self.repo), [".rt/Agents/theirs.md"])

    def test_a_variant_of_a_directory_on_the_way_counts_too(self):
        touch(os.path.join(self.repo, ".RT", "agents"))
        git(self.repo, "config", "core.ignorecase", "true")
        self.assertEqual(cli("add", self.repo, ".rt/agents").returncode, 1)

    def test_case_variants_do_not_matter_when_git_matches_case(self):
        touch(os.path.join(self.repo, ".rt", "Agents", "theirs.md"))
        git(self.repo, "config", "core.ignorecase", "false")
        r = cli("add", self.repo, ".rt/agents")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(untracked(self.repo), [".rt/Agents/theirs.md"])


class Where(Base):
    def test_a_linked_worktree_writes_the_file_git_resolves(self):
        touch(os.path.join(self.repo, "README"))
        git(self.repo, "add", "README")
        git(self.repo, "commit", "-q", "-m", "one")
        wt = os.path.join(self.t, "wt")
        git(self.repo, "worktree", "add", "-q", wt)
        os.makedirs(os.path.join(wt, ".rt"))
        os.symlink(self.t, os.path.join(wt, ".rt", "skills"))
        self.assertEqual(CE.exclude_file(wt), self.x)
        path, added = CE.add(wt, [".rt/skills"])
        self.assertEqual((path, added), (self.x, ["/.rt/skills"]))
        self.assertIn(b"/.rt/skills", raw(self.x).splitlines())
        own = subprocess.run(["git", "-C", wt, "rev-parse", "--path-format=absolute", "--git-dir"], capture_output=True, text=True).stdout.strip()
        self.assertFalse(os.path.exists(os.path.join(own, "info", "exclude")), "the worktree has no exclude file of its own")
        self.assertEqual(untracked(wt), [])
        CE.remove(wt, [".rt/skills"])
        self.assertNotIn(b"/.rt/skills", raw(self.x).splitlines())

    def test_a_directory_below_the_top_anchors_at_the_top(self):
        sub = os.path.join(self.repo, "sub")
        touch(os.path.join(sub, ".rt", "skills", "s"))
        touch(os.path.join(self.repo, ".rt", "skills", "s"))
        CE.add(sub, [".rt/skills"])
        self.assertIn(b"/sub/.rt/skills", raw(self.x).splitlines())
        self.assertEqual(untracked(self.repo), [".rt/skills/s"])

    def test_outside_a_work_tree_nothing_is_written(self):
        plain = os.path.join(self.t, "plain")
        os.makedirs(plain)
        self.assertEqual(CE.add(plain, ["one"]), (None, []))
        self.assertEqual(CE.remove(plain, ["one"]), (None, []))
        r = cli("add", plain, "one")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.listdir(plain), [])
        self.assertEqual(cli("file", plain).returncode, 3, "in no work tree: exit 3, not a failure")


class Trust(Base):
    """The exclude file written is the one of the work tree's own repository, reached without following a link."""

    def other(self):
        o = os.path.join(self.t, "other")
        git(self.t, "init", "-q", o)
        ox = os.path.join(o, ".git", "info", "exclude")
        with open(ox, "wb") as f:
            f.write(b"# theirs\n")
        return o, ox

    def test_info_that_is_a_link_into_another_repository_is_refused(self):
        o, ox = self.other()
        subprocess.run(["rm", "-rf", os.path.dirname(self.x)])
        os.symlink(os.path.dirname(ox), os.path.dirname(self.x))
        r = cli("add", self.repo, "one")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("symbolic link or not a directory", r.stderr)
        self.assertEqual(raw(ox), b"# theirs\n")
        self.assertEqual(cli("file", self.repo).returncode, 1)

    def test_a_git_file_naming_a_repository_that_does_not_register_the_tree_is_refused(self):
        o, ox = self.other()
        stray = os.path.join(self.t, "stray")
        os.makedirs(stray)
        with open(os.path.join(stray, ".git"), "w") as f:
            f.write("gitdir: %s\n" % os.path.join(o, ".git"))
        r = cli("add", stray, "one")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("does not record", r.stderr)
        self.assertEqual(raw(ox), b"# theirs\n")

    def test_a_worktree_whose_registration_points_elsewhere_is_refused(self):
        touch(os.path.join(self.repo, "README"))
        git(self.repo, "add", "README")
        git(self.repo, "commit", "-q", "-m", "one")
        wt = os.path.join(self.t, "wt")
        git(self.repo, "worktree", "add", "-q", wt)
        reg = os.path.join(self.repo, ".git", "worktrees", "wt", "gitdir")
        with open(reg, "w") as f:
            f.write(os.path.join(self.t, "elsewhere", ".git") + "\n")
        before = raw(self.x) if os.path.exists(self.x) else b""
        r = cli("add", wt, "one")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("does not register the worktree", r.stderr)
        self.assertEqual(raw(self.x) if os.path.exists(self.x) else b"", before)

    def test_a_path_with_a_unicode_line_separator_is_read_whole(self):
        odd = os.path.join(self.t, "r\u2028x")
        git(self.t, "init", "-q", odd)
        touch(os.path.join(odd, "README"))
        git(odd, "add", "README")
        git(odd, "commit", "-q", "-m", "one")
        wt = os.path.join(self.t, "wt2")
        git(odd, "worktree", "add", "-q", wt)
        path, added = CE.add(wt, ["one"])
        self.assertEqual((path, added), (os.path.join(odd, ".git", "info", "exclude"), ["/one"]))
        r = cli("file", wt)
        self.assertEqual((r.returncode, r.stdout), (0, os.path.join(odd, ".git", "info", "exclude") + "\n"), r.stderr)

    def test_inside_a_git_directory_is_a_failure_not_a_missing_repository(self):
        r = cli("add", os.path.join(self.repo, ".git"), "one")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(cli("file", os.path.join(self.repo, ".git")).returncode, 1)

    def test_file_refuses_an_exclude_file_that_is_a_link_and_writes_nothing(self):
        target = os.path.join(self.t, "elsewhere")
        with open(target, "wb") as f:
            f.write(b"theirs\n")
        os.unlink(self.x) if os.path.lexists(self.x) else None
        os.symlink(target, self.x)
        r = cli("file", self.repo)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(raw(target), b"theirs\n")


class Tracked(Base):
    def setUp(self):
        super().setUp()
        touch(os.path.join(self.repo, ".rt", "agents", "t.md"))
        touch(os.path.join(self.repo, "xy"))
        git(self.repo, "add", "-f", ".rt/agents/t.md", "xy")
        git(self.repo, "commit", "-q", "-m", "track")
        with open(self.x, "wb") as f:
            f.write(b"build/\n")

    def test_a_tracked_path_is_refused_and_nothing_written(self):
        for verb, rel in (("packs link", ".rt/agents"), ("agent add", ".rt/agents/t.md")):
            with self.subTest(rel=rel):
                r = cli("add", "--verb", verb, "--project", "alpha", self.repo, "other", rel)
                self.assertEqual(r.returncode, 1, r.stderr)
                self.assertIn("qargi: refused [checkout-tracked-conflict] %s: the repository tracks %s; nothing was written over it" % (verb, rel), r.stderr)
                self.assertTrue(r.stderr.startswith('qargi-refusal/1 {"code":"checkout-tracked-conflict"'), r.stderr)
                self.assertEqual(raw(self.x), b"build/\n")

    def test_check_refuses_the_same_and_writes_nothing(self):
        r = cli("check", "--verb", "agent refresh", self.repo, ".rt/agents/t.md")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("[checkout-tracked-conflict]", r.stderr)
        self.assertEqual(cli("check", self.repo, ".rt/agents/new.md").returncode, 0)
        self.assertEqual(raw(self.x), b"build/\n")

    def test_a_tracked_file_deleted_from_the_work_tree_is_still_tracked(self):
        os.unlink(os.path.join(self.repo, ".rt", "agents", "t.md"))
        self.assertEqual(cli("add", self.repo, ".rt/agents/t.md").returncode, 1)
        self.assertEqual(raw(self.x), b"build/\n")

    def test_a_name_with_a_control_character_has_no_line_but_is_asked_about(self):
        self.assertFalse(CE.has_line("a\x1bb"))
        self.assertTrue(CE.has_line("a b"))
        self.assertEqual(CE.tracked(self.repo, ["a\x1bb", ".rt/agents"]), [".rt/agents"])

    def test_a_path_is_literal_not_a_pattern(self):
        self.assertEqual(CE.tracked(self.repo, ["x*", "x?", ".rt/agent*"]), [])
        self.assertEqual(CE.tracked(self.repo, [".rt", "xy"]), [".rt", "xy"])
        path, added = CE.add(self.repo, ["x*"])
        self.assertEqual(added, ["/x\\*"])

    def test_a_verb_that_is_not_a_verb_is_left_out_of_the_message(self):
        r = cli("add", "--verb", "install.sh --project", self.repo, "xy")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("refused [checkout-tracked-conflict] this verb: the repository tracks xy", r.stderr)


class Safety(Base):
    def test_a_symbolic_link_is_not_written_through(self):
        target = os.path.join(self.t, "elsewhere")
        with open(target, "wb") as f:
            f.write(b"theirs\n")
        os.unlink(self.x) if os.path.lexists(self.x) else None
        os.symlink(target, self.x)
        r = cli("add", self.repo, "one")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("is a symbolic link", r.stderr)
        self.assertEqual(raw(target), b"theirs\n")
        self.assertTrue(os.path.islink(self.x))
        r = cli("remove", self.repo, "one")
        self.assertEqual(r.returncode, 1, r.stderr)

    def read_only(self):
        """info/ and the file without write permission, as a read-only mount shows them to a writer."""
        if os.getuid() == 0:
            self.skipTest("root writes anyway")
        os.chmod(self.x, 0o444)
        os.chmod(os.path.dirname(self.x), 0o555)
        self.addCleanup(lambda: os.path.isdir(os.path.dirname(self.x)) and os.chmod(os.path.dirname(self.x), 0o755))

    def test_lines_that_are_there_need_no_write(self):
        with open(self.x, "wb") as f:
            f.write(b"theirs\n/one\n/d/two\n")
        self.read_only()
        before = os.stat(self.x)
        r = cli("add", self.repo, "one", "d/two")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(cli("remove", self.repo, "other").returncode, 0)
        after = os.stat(self.x)
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))

    def test_with_nothing_to_change_the_file_is_never_opened_for_writing(self):
        with open(self.x, "wb") as f:
            f.write(b"/one\n")
        where = CE.locate(self.repo)
        with mock.patch.object(CE, "_locked", side_effect=AssertionError("the file was opened for writing")):
            self.assertEqual(CE.edit(where, add=["/one"], remove=["/none"]), ([], []))

    def test_a_missing_line_of_a_read_only_file_is_refused_and_named(self):
        with open(self.x, "wb") as f:
            f.write(b"theirs\n/one\n")
        self.read_only()
        r = cli("add", self.repo, "one", "two", "d/t*ree")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(r.stderr.count("\n"), 1)
        self.assertRegex(r.stderr, r"cannot change .*: Permission denied; it lacks these lines, to be added where it can be written: /two, /d/t\\\*ree; nothing was written")
        self.assertEqual(raw(self.x), b"theirs\n/one\n")
        r = cli("remove", self.repo, "one")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertNotIn("lacks", r.stderr)

    def test_a_line_that_only_passes_is_done_without_in_a_read_only_file(self):
        with open(self.x, "wb") as f:
            f.write(b"/one\n")
        where = CE.locate(self.repo)
        self.assertEqual(CE.edit_tx(where, add=["/one", "/.tmp"], passing=["/.tmp"]).added, ["/.tmp"], "a file that can be written gets it")
        self.assertEqual(CE.edit_tx(where, remove=["/.tmp"]).removed, ["/.tmp"])
        self.read_only()
        self.assertEqual(CE.edit_tx(where, add=["/one", "/.tmp"], passing=["/.tmp"]).added, [])
        with self.assertRaisesRegex(CE.Failure, "written: /two$"):
            CE.edit_tx(where, add=["/one", "/two", "/.tmp"], passing=["/.tmp"])
        self.assertEqual(raw(self.x), b"/one\n")

    def test_a_held_lock_stops_the_writer_and_nothing_is_written(self):
        with open(self.x, "wb") as f:
            f.write(b"build/\n")
        fd = os.open(self.x, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with mock.patch.object(CE, "LOCK_WAIT", 0.2), self.assertRaises(CE.Failure) as e:
                CE.add(self.repo, ["one"])
            self.assertIn("another writer holds", str(e.exception))
        finally:
            os.close(fd)
        self.assertEqual(raw(self.x), b"build/\n")
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.x))), ["exclude"])

    def test_writers_at_the_same_time_lose_no_line(self):
        with open(self.x, "wb") as f:
            f.write(b"# mine\n")
        procs = [subprocess.Popen([sys.executable, "-I", TOOL, "add", self.repo] + ["p%d-%d" % (i, j) for j in range(5)],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for i in range(8)]
        errs = [p.communicate()[1] for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 8, errs)
        lines = raw(self.x).splitlines()
        self.assertEqual(lines[0], b"# mine")
        self.assertEqual(sorted(lines[1:]), sorted(("/p%d-%d" % (i, j)).encode() for i in range(8) for j in range(5)))
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.x))), ["exclude"], "no temporary file is left")

    def opened(self, pid):
        """True once the process pid holds the exclude file open (it then waits for the lock), within 20 seconds."""
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            fds = os.path.join("/proc", str(pid), "fd")
            try:
                if any(os.readlink(os.path.join(fds, n)) == self.x for n in os.listdir(fds)):
                    return True
            except OSError:
                pass
            time.sleep(0.02)
        return False

    def test_a_writer_that_waited_takes_the_file_that_replaced_the_one_it_waited_on(self):
        with open(self.x, "wb") as f:
            f.write(b"# mine\n")
        old = os.open(self.x, os.O_RDWR)
        fcntl.flock(old, fcntl.LOCK_EX)
        p = subprocess.Popen([sys.executable, "-I", TOOL, "add", self.repo, "late"], stderr=subprocess.PIPE)
        try:
            self.assertTrue(self.opened(p.pid), "the writer opened the file and waits for its lock")
            tmp = self.x + ".new"
            with open(tmp, "wb") as f:
                f.write(b"# mine\n/early\n")
            os.rename(tmp, self.x)                      # another writer replaced the file while p waited on the old one
        finally:
            os.close(old)
        self.assertEqual(p.wait(timeout=30), 0, p.stderr.read())
        p.stderr.close()
        self.assertEqual(raw(self.x), b"# mine\n/early\n/late\n")


class Engine(Base):
    """The link engine as packs link and project link drive it: plan, then apply that plan."""

    def setUp(self):
        super().setUp()
        touch(os.path.join(self.repo, "README"))
        git(self.repo, "add", "README")
        git(self.repo, "commit", "-q", "-m", "one")
        with open(self.x, "wb") as f:
            f.write(b"# mine\nbuild/\n")
        self.state = os.path.join(self.t, "state")
        self.src = os.path.join(self.state, "render", "alpha", "rt", "agents")
        for n in ("a.md", "b.md", "c*d.md"):
            touch(os.path.join(self.src, n))
        self.here = os.getcwd()
        os.chdir(self.t)                    # the engine refuses to apply in a member run, which the working directory may be
        self.env = mock.patch.dict(os.environ, {"QARGI_TEST_FAULT": ""})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        os.chdir(self.here)
        super().tearDown()

    def link(self, mode, checkout=None, dest=".rt/agents", root=None):
        return linker.Link("agents", "alpha", checkout or self.repo, dest, self.src, mode, self.state, root=root)

    def go(self, verb, lk):
        """(exit status, stdout, stderr) of plan then apply."""
        import contextlib
        import io
        out, err = io.StringIO(), io.StringIO()
        rc = 0
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                facts = linker.plan(verb, lk)
                linker.show_plan(facts, lk)
                if facts["state"] != "linked":
                    linker.cmd_apply(verb, lk, linker.token_of(facts))
        except SystemExit as e:
            rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def lines(self):
        return raw(self.x).decode().splitlines()

    def temp_lines(self):
        import re
        return [l for l in self.lines() if re.search(r"/\.qargi-(link|unlink|manifest|old|copy)\.[0-9]", l)]

    def test_the_backup_of_a_real_directory_is_hidden_while_it_is_there(self):
        touch(os.path.join(self.repo, ".rt", "agents", "mine.md"), "mine\n")
        self.assertEqual(untracked(self.repo), [".rt/agents/mine.md"])
        rc, out, err = self.go("link", self.link("dir-symlink"))
        self.assertEqual(rc, 0, err)
        self.assertIn("    /.rt/agents.qargi-backup", out)
        self.assertEqual(self.lines(), ["# mine", "build/", "/.rt/agents", "/.rt/agents.qargi-backup"])
        self.assertTrue(os.path.isdir(os.path.join(self.repo, ".rt", "agents.qargi-backup")))
        self.assertEqual(untracked(self.repo), [], "neither the link nor the backup shows in git status")
        rc, out, err = self.go("unlink", self.link("dir-symlink"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.lines(), ["# mine", "build/"])
        self.assertEqual(untracked(self.repo), [".rt/agents/mine.md"], "the directory is back, visible as before the link")

    def test_no_line_of_a_temporary_name_outlives_a_whole_apply(self):
        touch(os.path.join(self.repo, ".rt", "agents", "mine.md"), "mine\n")
        for mode, dest in (("dir-symlink", ".rt/agents"), ("entry-symlinks", ".rt/e"), ("copy", ".rt/c")):
            with self.subTest(mode=mode):
                for verb in ("link", "unlink"):
                    rc, out, err = self.go(verb, self.link(mode, dest=dest))
                    self.assertEqual(rc, 0, err)
                    self.assertEqual(self.temp_lines(), [], (mode, verb))
                    self.assertIn("temporary names apply makes beside them", out)
        self.assertEqual(self.lines(), ["# mine", "build/"])

    def test_a_temporary_name_a_stop_leaves_behind_keeps_its_line(self):
        touch(os.path.join(self.repo, ".rt", "agents", "mine.md"), "mine\n")
        rc, out, err = self.go("link", self.link("dir-symlink"))
        self.assertEqual(rc, 0, err)
        os.environ["QARGI_TEST_FAULT"] = "after-restore"
        rc, out, err = self.go("unlink", self.link("dir-symlink"))
        self.assertEqual(rc, 1, out)
        stray = ".rt/.qargi-unlink.%d" % os.getpid()
        self.assertTrue(os.path.islink(os.path.join(self.repo, stray)), err)
        self.assertEqual(self.lines(), ["# mine", "build/", "/" + stray])
        self.assertEqual(untracked(self.repo), [".rt/agents/mine.md"], "the leftover name does not show; the restored directory does")

    def test_entries_each_link_has_its_line_and_the_owners_stay(self):
        touch(os.path.join(self.repo, ".rt", "agents", "axd.md"))          # the user's own file beside the links
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 0, err)
        want = ["/.rt/agents/a.md", "/.rt/agents/b.md", "/.rt/agents/c\\*d.md"]
        self.assertIn("    " + want[2], out)
        self.assertEqual(self.lines(), ["# mine", "build/"] + want)
        self.assertEqual(untracked(self.repo), [".rt/agents/axd.md"])
        os.unlink(os.path.join(self.src, "b.md"))
        touch(os.path.join(self.src, "e.md"))
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.lines(), ["# mine", "build/", "/.rt/agents/a.md", "/.rt/agents/c\\*d.md", "/.rt/agents/e.md"])
        rc, out, err = self.go("unlink", self.link("entry-symlinks"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.lines(), ["# mine", "build/"])

    def test_copy_each_copy_and_the_manifest_have_their_line(self):
        rc, out, err = self.go("link", self.link("copy"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(self.lines()[2:]), sorted(["/.rt/agents/a.md", "/.rt/agents/b.md", "/.rt/agents/c\\*d.md",
                                                           "/.rt/agents" + linker.COPY_SUFFIX]))
        self.assertEqual(untracked(self.repo), [])
        rc, out, err = self.go("unlink", self.link("copy"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.lines(), ["# mine", "build/"])

    def test_dir_symlink_in_a_linked_worktree_writes_the_repositorys_file(self):
        wt = os.path.join(self.t, "wt")
        git(self.repo, "worktree", "add", "-q", wt)
        rc, out, err = self.go("link", self.link("dir-symlink", checkout=wt))
        self.assertEqual(rc, 0, err)
        self.assertIn("excluded: 1 line added to %s" % self.x, out)
        self.assertEqual(self.lines(), ["# mine", "build/", "/.rt/agents"])
        self.assertEqual(untracked(wt), [])
        rc, out, err = self.go("unlink", self.link("dir-symlink", checkout=wt))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.lines(), ["# mine", "build/"])

    def test_a_link_that_put_everything_back_takes_its_lines_out(self):
        os.environ["QARGI_TEST_FAULT"] = "after-entry-2"
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 1, out)
        self.assertIn("put back; nothing was changed", err)
        self.assertEqual(self.lines(), ["# mine", "build/"])

    def test_a_link_stopped_half_way_keeps_its_lines(self):
        os.environ["QARGI_TEST_FAULT"] = "after-entry-2,rollback"
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 1, out)
        self.assertIn("Run the same command again to finish it", err)
        self.assertEqual(len(self.lines()), 5)
        self.assertEqual(untracked(self.repo), [])
        os.environ["QARGI_TEST_FAULT"] = ""
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(self.lines()), 5, "the run that finishes it writes no line twice")

    def test_a_tracked_entry_is_refused_in_the_plan_and_nothing_is_written(self):
        touch(os.path.join(self.repo, ".rt", "agents", "a.md"), "theirs\n")
        git(self.repo, "add", "-f", ".rt/agents/a.md")
        git(self.repo, "commit", "-q", "-m", "a")
        os.unlink(os.path.join(self.repo, ".rt", "agents", "a.md"))
        for mode in ("entry-symlinks", "copy"):
            with self.subTest(mode=mode):
                rc, out, err = self.go("link", self.link(mode))
                self.assertEqual(rc, 1, out)
                self.assertIn("refused [checkout-tracked-conflict] packs link: the repository tracks .rt/agents/a.md; nothing was written over it", err)
                self.assertEqual(self.lines(), ["# mine", "build/"])
                self.assertEqual(sorted(os.listdir(os.path.join(self.repo, ".rt", "agents"))), [])

    def test_a_stale_link_with_a_control_character_in_its_name_is_removed_and_has_no_line(self):
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 0, err)
        esc = "\x1b[31mred.md"
        os.symlink(os.path.join(self.src, esc), os.path.join(self.repo, ".rt", "agents", esc))   # a link of ours whose entry is gone
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 0, err)
        self.assertFalse(os.path.lexists(os.path.join(self.repo, ".rt", "agents", esc)))
        self.assertEqual(self.lines(), ["# mine", "build/", "/.rt/agents/a.md", "/.rt/agents/b.md", "/.rt/agents/c\\*d.md"])

    def test_a_failed_link_that_changed_nothing_gives_back_the_exact_bytes(self):
        mine = b"/.rt/agents/a.md\n!/.rt/agents/a.md\n# owner\n/x\n/x\nbuild/"   # a negation after the line, a duplicate, no last newline
        with open(self.x, "wb") as f:
            f.write(mine)
        os.environ["QARGI_TEST_FAULT"] = "after-entry-2"
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 1, out)
        self.assertIn("put back; nothing was changed", err)
        self.assertEqual(raw(self.x), mine)

    def test_an_unlink_stopped_half_way_keeps_the_lines_of_the_links_left(self):
        rc, out, err = self.go("link", self.link("entry-symlinks"))
        self.assertEqual(rc, 0, err)
        os.environ["QARGI_TEST_FAULT"] = "after-entry-1,rollback"
        rc, out, err = self.go("unlink", self.link("entry-symlinks"))
        self.assertEqual(rc, 1, out)
        left = sorted(n for n in os.listdir(os.path.join(self.repo, ".rt", "agents")))
        self.assertEqual(len(left), 2, left)
        self.assertEqual(sorted(self.lines()[2:]), sorted("/.rt/agents/" + n.replace("*", "\\*") for n in left))
        self.assertEqual(untracked(self.repo), [], "the links still there stay hidden")

    def test_a_line_another_worktree_still_needs_stays(self):
        wt = os.path.join(self.t, "wt")
        git(self.repo, "worktree", "add", "-q", wt)
        for co in (self.repo, wt):
            rc, out, err = self.go("link", self.link("dir-symlink", checkout=co))
            self.assertEqual(rc, 0, err)
        self.assertEqual(self.lines(), ["# mine", "build/", "/.rt/agents"])
        rc, out, err = self.go("unlink", self.link("dir-symlink", checkout=wt))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.lines(), ["# mine", "build/", "/.rt/agents"], "the main work tree's link still needs it")
        self.assertEqual(untracked(self.repo), [])
        rc, out, err = self.go("unlink", self.link("dir-symlink"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.lines(), ["# mine", "build/"])

    def test_unlink_refuses_a_path_the_repository_started_to_track(self):
        for mode, dest, tracked_rel in (("dir-symlink", ".rt/d", ".rt/d"), ("entry-symlinks", ".rt/e", ".rt/e/a.md"),
                                        ("copy", ".rt/c", ".rt/c/a.md")):
            with self.subTest(mode=mode):
                rc, out, err = self.go("link", self.link(mode, dest=dest))
                self.assertEqual(rc, 0, err)
                git(self.repo, "add", "-f", tracked_rel)
                git(self.repo, "commit", "-q", "-m", "track " + mode)
                before = raw(self.x)
                rc, out, err = self.go("unlink", self.link(mode, dest=dest))
                self.assertEqual(rc, 1, out)
                self.assertIn("refused [checkout-tracked-conflict] packs unlink: the repository tracks %s" % tracked_rel, err)
                self.assertTrue(os.path.lexists(os.path.join(self.repo, tracked_rel)))
                self.assertEqual(raw(self.x), before)

    def test_a_tracked_backup_is_not_moved_back(self):
        touch(os.path.join(self.repo, ".rt", "agents", "mine.md"), "mine\n")
        rc, out, err = self.go("link", self.link("dir-symlink"))
        self.assertEqual(rc, 0, err)
        git(self.repo, "add", "-f", ".rt/agents.qargi-backup/mine.md")
        git(self.repo, "commit", "-q", "-m", "track the backup")
        rc, out, err = self.go("unlink", self.link("dir-symlink"))
        self.assertEqual(rc, 1, out)
        self.assertIn("the repository tracks .rt/agents.qargi-backup", err)
        self.assertTrue(os.path.islink(os.path.join(self.repo, ".rt", "agents")))

    def test_a_temporary_name_that_is_someone_elses_is_left_alone_and_gets_no_line(self):
        dest = os.path.join(self.repo, ".rt", "c")
        theirs = os.path.join(dest, ".qargi-copy.%d.1" % os.getpid())
        touch(os.path.join(theirs, "keep.txt"), "theirs\n")
        before = raw(self.x)
        rc, out, err = self.go("link", self.link("copy", dest=".rt/c"))
        self.assertEqual(rc, 1, out)
        self.assertEqual(open(os.path.join(theirs, "keep.txt")).read(), "theirs\n", "the owner's directory at the name is not removed")
        self.assertEqual(raw(self.x), before)
        self.assertNotIn("/.rt/c/.qargi-copy.%d.1" % os.getpid(), self.lines())

    def test_a_link_is_refused_where_its_line_would_hide_a_case_variant(self):
        touch(os.path.join(self.repo, ".rt", "Agents", "theirs.md"))
        git(self.repo, "config", "core.ignorecase", "true")
        before = raw(self.x)
        rc, out, err = self.go("link", self.link("dir-symlink"))
        self.assertEqual(rc, 1, out)
        self.assertIn("core.ignoreCase is true", err)
        self.assertFalse(os.path.lexists(os.path.join(self.repo, ".rt", "agents")))
        self.assertEqual(raw(self.x), before)

    def test_scope_user_writes_no_line(self):
        home = os.path.join(self.t, "home")
        os.makedirs(home)
        rc, out, err = self.go("link", self.link("dir-symlink", checkout="", root=home))
        self.assertEqual(rc, 0, err)
        self.assertNotIn("exclude", out)
        self.assertEqual(self.lines(), ["# mine", "build/"])


class Refusal(unittest.TestCase):
    def test_the_code_is_raised_here_and_live(self):
        r = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "lib", "refusal.py"), "check"], capture_output=True, text=True)
        self.assertNotIn("checkout-tracked-conflict", "\n".join(l for l in r.stdout.splitlines() if l.startswith("fail:")))
        with open(os.path.join(ROOT, "lib", "checkout_exclude.py")) as f:
            self.assertIn('refusal.refuse("checkout-tracked-conflict"', f.read())

    def test_the_sites_name_every_verb_that_raises_it(self):
        # the removals refuse a tracked member file (lib/agent.sh refuse_if_tracked, lib/project.sh remove_refuse_tracked) and the unlinks a
        # tracked link or backup (lib/linker.py refuse_tracked), as the adds and links do
        import json
        with open(os.path.join(ROOT, "lib", "refusals.json"), encoding="utf-8") as f:
            sites = json.load(f)["codes"]["checkout-tracked-conflict"]["sites"]
        named = {v for s in sites for v in s["verbs"]}
        want = {"agent add", "agent rename", "agent refresh", "agent remove", "project link", "project unlink", "project remove",
                "packs link", "packs unlink", "install.sh --project"}
        self.assertEqual(sorted(want - named), [])


if __name__ == "__main__":
    unittest.main()

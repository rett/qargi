#!/usr/bin/env python3
"""The archive that a discard makes before it removes a run (lib/run_archive.py): it holds what was returned, the commits, and the uncommitted, untracked and ignored files, with
odd names, and can be restored; it is private, follows no link, leaves the sign-in copies out, is never replaced, is used again by a rerun after an interruption, and is not
made at all when it would be over the limit, a file cannot be read or changes, or what was written does not read back. Offline.
Run: python3 tests/test_run_archive.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import contextlib, io, os, socket, stat, subprocess, sys, tarfile, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
import run_archive as R  # noqa: E402

NAME = "qargi.ABC123"


def git(d, *args):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@example.net", *args], check=True, capture_output=True, text=True).stdout.strip()


class Case(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.addCleanup(subprocess.run, ["chmod", "-R", "u+rwX", t.name], check=False)
        self.t = Path(t.name)
        self.state, self.run_dir = self.t / "state", self.t / "scratch" / NAME
        self.clone = self.run_dir / "clone"
        self.clone.mkdir(parents=True)
        self.state.mkdir()
        git(self.clone, "init", "-q", "-b", "main")
        (self.clone / "a.txt").write_text("one\n")
        (self.clone / ".gitignore").write_text("*.log\n")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-q", "-m", "first")
        (self.clone / "b.txt").write_text("only here\n")
        git(self.clone, "add", "-A")
        git(self.clone, "commit", "-q", "-m", "a commit that exists nowhere else")
        (self.clone / "a.txt").write_text("changed, not committed\n")
        (self.clone / "new file\n\u00fc.txt").write_text("untracked\n")
        (self.clone / "build.log").write_text("ignored\n")
        (self.clone / "tool.sh").write_text("#!/bin/sh\n")
        (self.clone / "tool.sh").chmod(0o4755)
        (Path(os.fsdecode(os.fsencode(self.clone) + b"/raw\xff"))).write_text("a name that is not UTF-8\n")
        (self.run_dir / "out" / "patches").mkdir(parents=True)
        (self.run_dir / "out" / "patches" / "0001-x.patch").write_text("patch\n")
        (self.run_dir / "home").mkdir()
        (self.run_dir / "home" / "sign-in").write_text("private\n")
        (self.run_dir / "refs.before").write_text("x\n")
        (self.t / "outside").mkdir()
        (self.t / "outside" / "secret").write_text("not the run's\n")

    def archive(self, *gens):
        return R.archive(str(self.state), NAME, R.sources_of([str(self.run_dir), *map(str, gens)]), '{"run":"x"}\n')

    def fails(self, words, *gens):
        with self.assertRaises(OSError) as e:
            self.archive(*gens)
        self.assertIn(words, str(e.exception))

    def kept(self):
        d = self.state / "runs-archive"
        return sorted(os.listdir(d)) if d.exists() else []

    def restore(self, path):
        to = Path(tempfile.mkdtemp(dir=self.t))
        subprocess.run(["tar", "-xzf", path, "-C", to], check=True)
        return to / NAME


class Making(Case):
    def test_everything_comes_back(self):
        path, size, count, left = self.archive()
        self.assertEqual((size, left), (os.path.getsize(path), 0))
        back = self.restore(path)
        for n in sorted(os.listdir(self.clone)):
            if n != ".git":
                self.assertEqual((back / "clone" / n).read_bytes(), (self.clone / n).read_bytes(), ascii(n))
        self.assertEqual(git(back / "clone", "rev-parse", "HEAD"), git(self.clone, "rev-parse", "HEAD"))
        self.assertEqual(git(back / "clone", "show", "HEAD:b.txt"), "only here")
        self.assertEqual(git(back / "clone", "status", "--porcelain"), git(self.clone, "status", "--porcelain"))
        self.assertEqual((back / "out" / "patches" / "0001-x.patch").read_text(), "patch\n")
        self.assertEqual((back / "record.json").read_text(), '{"run":"x"}\n')
        self.assertTrue(os.access(back / "clone" / "tool.sh", os.X_OK))

    def test_it_is_private_and_has_no_sign_in(self):
        os.makedirs(self.state / "runs-archive", mode=0o755)
        os.umask(os.umask(0))
        path = self.archive()[0]
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode), 0o700)
        with tarfile.open(path) as tf:
            for ti in tf:
                self.assertEqual(ti.mode & ~0o700, 0, ti.name)
                self.assertEqual((ti.uid, ti.gid, ti.uname, ti.gname), (0, 0, "", ""))
                self.assertNotIn("/home", ti.name)

    def test_no_link_is_followed(self):
        (self.clone / "dir-link").symlink_to(self.t / "outside")
        (self.clone / "file-link").symlink_to(self.t / "outside" / "secret")
        (self.run_dir / "out" / "loop").symlink_to(".")
        path = self.archive()[0]
        with tarfile.open(path) as tf:
            got = {ti.name: ti for ti in tf}
        for n in ("clone/dir-link", "clone/file-link", "out/loop"):
            self.assertTrue(got[NAME + "/" + n].issym(), n)
        self.assertFalse([n for n in got if "secret" in n])

    def test_a_source_that_is_a_link_is_packed_as_the_link(self):
        os.rename(self.run_dir / "out", self.t / "elsewhere")
        (self.run_dir / "out").symlink_to(self.t / "outside")
        with tarfile.open(self.archive("--gen", "saved", self.run_dir / "out")[0]) as tf:
            got = {ti.name: ti.issym() for ti in tf}
        self.assertTrue(got[NAME + "/out"] and got[NAME + "/generations/saved"])
        self.assertFalse([n for n in got if "secret" in n])

    def test_a_link_in_place_of_a_file_between_the_look_and_the_opening(self):
        real, outside = os.stat, self.t / "outside" / "secret"

        def swap(name, **kw):
            st = real(name, **kw)
            if name == "b.txt" and not (self.clone / "b.txt").is_symlink():
                (self.clone / "b.txt").unlink()
                (self.clone / "b.txt").symlink_to(outside)
            return st
        with mock.patch.object(R.os, "stat", swap), self.assertRaises(OSError):
            self.archive()
        self.assertEqual(self.kept(), [])

    def test_sockets_and_pipes_are_left_out_and_counted(self):
        os.mkfifo(self.run_dir / "out" / "pipe")
        here = os.getcwd()
        s = socket.socket(socket.AF_UNIX)
        self.addCleanup(s.close)
        try:
            os.chdir(self.clone)
            s.bind("sock")
        finally:
            os.chdir(here)
        self.assertEqual(self.archive()[3], 2)

    def test_the_generations_of_the_output(self):
        (self.t / "saved").mkdir()
        (self.t / "saved" / "report.md").write_text("saved\n")
        path = self.archive("--gen", "live", self.run_dir / "out", "--gen", "saved", self.t / "saved", "--gen", "a1.saved.1", self.t / "gone")[0]
        back = self.restore(path)
        self.assertEqual((back / "generations" / "saved" / "report.md").read_text(), "saved\n")
        self.assertEqual(os.listdir(back / "generations"), ["saved"])

    def test_nothing_to_archive(self):
        self.assertIsNone(R.archive(str(self.state), NAME, R.sources_of([]), "x"))
        (self.t / "empty" / "dirs").mkdir(parents=True)
        self.assertIsNone(R.archive(str(self.state), "empty", [R.Source("", str(self.t / "empty"))], ""))
        self.assertEqual(self.kept(), [])


class Failing(Case):
    def test_over_the_limit_nothing_is_made(self):
        with mock.patch.object(R, "LIMIT", 20000):
            self.fails("the most that is archived without asking")
        self.assertEqual(self.kept(), [])
        self.assertEqual(R.LIMIT, 512 << 20)

    def test_many_empty_files_count_too(self):
        for n in range(60):
            (self.clone / ("e%d" % n)).touch()
        with mock.patch.object(R, "LIMIT", 60 * R.HEADER):
            self.fails("the most that is archived without asking")

    @unittest.skipIf(os.getuid() == 0, "root reads every file")
    def test_a_file_that_cannot_be_read(self):
        (self.clone / "b.txt").chmod(0)
        self.fails("Permission denied")
        self.assertEqual(self.kept(), [])

    def test_a_clone_with_a_part_of_its_repository_elsewhere(self):
        objects = self.clone / ".git" / "objects"
        (objects / "info" / "alternates").write_text(str(self.t / "outside") + "\n")
        self.fails("a repository outside of it")
        (objects / "info" / "alternates").unlink()
        for nested in (self.clone / "sub" / ".git", self.clone / ".git" / "modules" / "x"):
            (nested / "objects" / "info").mkdir(parents=True)
            (nested / "objects" / "info" / "alternates").write_text(str(self.t / "outside") + "\n")
            self.fails("a repository outside of it")
            (nested / "objects" / "info" / "alternates").unlink()
        os.rename(objects, self.t / "objects")
        objects.symlink_to(self.t / "objects")
        self.fails("a repository outside of it")
        self.assertEqual(self.kept(), [])

    def test_a_linked_hook_holds_no_commit(self):
        (self.clone / ".git" / "hooks").mkdir(exist_ok=True)
        (self.clone / ".git" / "hooks" / "pre-commit").symlink_to("../../tool.sh")
        with tarfile.open(self.archive()[0]) as tf:
            self.assertTrue(tf.getmember(NAME + "/clone/.git/hooks/pre-commit").issym())

    def test_a_linked_archive_directory(self):
        disk = self.t / "disk"
        disk.mkdir()
        (self.state / "runs-archive").symlink_to(disk)
        disk.chmod(0o755)
        self.fails("chmod 700")
        self.assertEqual((os.listdir(disk), stat.S_IMODE(os.stat(disk).st_mode)), ([], 0o755))
        disk.chmod(0o700)
        self.assertEqual(os.path.dirname(self.archive()[0]), str(disk))

    def test_the_stamp_is_of_before_the_archive(self):
        """Whatever changes from the stamp to the removal gives another one: a new file, another content of the same size, another mode; the refs a verify writes do not."""
        look = lambda: R.stamp(R.sources_of([str(self.run_dir)]))
        real, first = R.passed, look()

        def passed(name, sources, record, tar=None):
            w = real(name, sources, record, tar)
            if tar is not None:                                    # the second pass is over: b.txt was read
                (self.clone / "b.txt").write_text("ONLY here\n")
            return w
        with mock.patch.object(R, "passed", passed), mock.patch.object(sys, "stdin", io.StringIO("{}")), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(R.main(["run", str(self.state), NAME, str(self.run_dir)]), 0)
        self.assertEqual(out.getvalue().splitlines()[-1], "stamp " + first)
        self.assertNotEqual(look(), first)
        now = look()
        (self.run_dir / "refs.after").write_text("x")
        self.assertEqual(look(), now)
        (self.clone / "late").write_text("")
        self.assertNotEqual(look(), now)

    def test_chosen_files_of_a_directory(self):
        (self.clone / "build" / "deep").mkdir(parents=True)
        (self.clone / "build" / "deep" / "o").write_text("made\n")
        (self.clone / "build" / "p").symlink_to("/etc")
        run = lambda *a, names=b"build.log\0build/deep/o\0build/p\0": subprocess.run(
            [sys.executable, "-I", str(ROOT / "lib" / "run_archive.py"), *map(str, a)], input=names, capture_output=True)
        r = run("count", self.clone)
        self.assertRegex(r.stdout.decode(), r"\A3 13 [0-9a-f]{64}\n\Z")
        got = run("files", self.state, "wt", self.clone).stdout.decode().splitlines()
        self.assertEqual(got[-1].split()[1], r.stdout.decode().split()[2])
        with tarfile.open(got[0].split()[1]) as tf:
            self.assertEqual(sorted(tf.getnames()), ["wt", "wt/build", "wt/build.log", "wt/build/deep", "wt/build/deep/o", "wt/build/p"])
        self.assertEqual(run("count", self.clone, names=b"build/\0").stdout.split()[0], b"2")
        for bad in (b"../x\0", b"/etc/passwd\0", b"a//b\0"):
            self.assertEqual(run("files", self.state, "wt", self.clone, names=bad).returncode, 64, bad)
        with mock.patch.object(R, "LIMIT", 1000), mock.patch.object(sys, "stdin", mock.Mock(buffer=io.BytesIO(b"build.log\0tool.sh\0"))), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(R.main(["count", str(self.clone)]), 1)
        self.assertIn("MiB", err.getvalue())

    def test_the_count_says_what_could_not_be_archived(self):
        """What the plan of a removal counts is refused there already, not only when the archive is made."""
        nested = self.clone / "build" / "nested" / ".git" / "objects" / "info"
        nested.mkdir(parents=True)
        count = lambda: subprocess.run([sys.executable, "-I", str(ROOT / "lib" / "run_archive.py"), "count", str(self.clone)], input=b"build/\0", capture_output=True)
        self.assertEqual(count().returncode, 0)
        (nested / "alternates").write_text("/elsewhere\n")
        r = count()
        self.assertEqual((r.returncode, r.stdout), (1, b""))
        self.assertIn(b"not archived: 'build/nested/.git/objects/info/alternates' keeps a part of a repository outside of it", r.stderr)
        (nested / "alternates").unlink()
        if os.getuid():
            for shut in (nested, nested.parent / "f"):
                nested.parent.joinpath("f").touch()
                shut.chmod(0)
                r = count()
                shut.chmod(0o700)
                self.assertEqual((r.returncode, b"cannot be read" in r.stderr), (1, True), r.stderr)

    def test_a_file_that_changes_while_it_is_archived(self):
        real, calls = R.passed, []

        def passed(*a):
            calls.append(1)
            if len(calls) == 2:
                (self.clone / "b.txt").write_text("other here\n")
            return real(*a)
        with mock.patch.object(R, "passed", passed):
            self.fails("changed while it was archived")
        self.assertEqual(self.kept(), [])

    def test_an_archive_that_does_not_read_back_is_not_kept(self):
        real = R.L.contents
        with mock.patch.object(R.L, "contents", lambda p: {k: v for k, v in real(p).items() if not k.endswith("b.txt")}):
            self.fails("the archive was not kept: it does not hold")
        with mock.patch.object(R.L, "contents", side_effect=EOFError("cut short")):
            self.fails("it cannot be read back")
        self.assertEqual(self.kept(), [])

    def test_the_directory_of_the_archives_is_a_link(self):
        (self.state / "runs-archive").symlink_to(self.t / "outside")
        with self.assertRaises(OSError):
            self.archive()
        self.assertEqual(os.listdir(self.t / "outside"), ["secret"])

    def test_a_damaged_archive_is_neither_used_nor_replaced(self):
        path = Path(self.archive()[0])
        data = path.read_bytes()
        for bad in (data[:-20], data[:100], b"", data[:-8] + bytes(8)):
            path.write_bytes(bad)
            self.fails("is there already and it cannot be read back")
            self.assertEqual(path.read_bytes(), bad)

    def test_the_command_line(self):
        run = lambda *a: subprocess.run([sys.executable, "-I", str(ROOT / "lib" / "run_archive.py"), *map(str, a)], input="{}\n", capture_output=True, text=True)
        r = run("run", self.state, NAME, self.run_dir)
        self.assertEqual((r.returncode, r.stdout.split()[0]), (0, "archive"), r.stderr)
        self.assertRegex(r.stdout, r"\nstamp [0-9a-f]{64}\n\Z")
        self.assertEqual(run("stamp", self.run_dir).stdout, r.stdout.splitlines()[-1][6:] + "\n")
        self.assertRegex(run("run", self.state, NAME).stdout, r"\Anothing\nstamp [0-9a-f]{64}\n\Z")
        for bad in ((), ("run", self.state), ("path", self.state, NAME), ("run", self.state, NAME, self.run_dir, "--gen", "a/b", "x"), ("run", self.state, NAME, "--gen", "x")):
            self.assertEqual(run(*bad).returncode, 64, bad)
        r = run("path", self.state, "../x", self.run_dir)
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("not archived: ", r.stderr)


class Again(Case):
    def test_a_rerun_after_an_interruption_uses_the_archive(self):
        first = self.archive()[0]
        self.assertEqual(self.archive()[0], first)
        (self.clone / "b.txt").unlink()             # the removal was cut off here
        (self.run_dir / "refs.before").unlink()
        self.assertEqual(self.archive()[0], first)
        self.assertEqual(len(self.kept()), 1)

    def test_what_changed_since_gets_an_archive_of_its_own(self):
        first = self.archive()[0]
        (self.clone / "b.txt").write_text("later\n")
        second = self.archive()[0]
        self.assertNotEqual(first, second)
        self.assertEqual((self.restore(first) / "clone" / "b.txt").read_text(), "only here\n")
        self.assertEqual((self.restore(second) / "clone" / "b.txt").read_text(), "later\n")

    def test_what_a_killed_call_left_goes(self):
        d = self.state / "runs-archive"
        d.mkdir()
        (d / (".%s.999999999.tmp" % NAME)).write_text("cut off")
        (d / (".%s.%d.tmp" % (NAME, os.getppid()))).write_text("of a live process")
        (d / ".other.999999999.tmp").write_text("another run's")
        path = self.archive()[0]
        self.assertEqual(self.kept(), sorted([".%s.%d.tmp" % (NAME, os.getppid()), ".other.999999999.tmp", os.path.basename(path)]))

    def test_the_stamp(self):
        def stamp():
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(R.main(["stamp", str(self.run_dir)]), 0)
            return out.getvalue()
        a = stamp()
        (self.run_dir / "refs.after").write_text("a look at the refs")
        self.assertEqual(stamp(), a)
        f = self.clone / "b.txt"                                   # the same size, and the old time put back
        was = f.stat()
        f.write_text(f.read_text().swapcase())
        os.utime(f, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.assertEqual((f.stat().st_size, f.stat().st_mtime_ns), (was.st_size, was.st_mtime_ns))
        b = stamp()
        self.assertNotEqual(b, a)
        (self.clone / "late").touch()
        self.assertNotEqual(stamp(), b)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""lib/keep_files.py, behind the keeping of side files by `qargi local clean`. The copy still copies, and it makes the copy durable, syncing the
file before its rename, the destination directory after it and the parent of each directory it makes. The inventory hashes each file from the
descriptor it opened (no link followed, no FIFO waited on) and reads no more than the limit and one byte of it. Run: python3 tests/test_keep_files.py"""
import hermetic  # noqa: F401
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))
import keep_files as K

RID = "qargi.abcdef"


class Copy(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.state = self.tmp / "s"
        self.out = self.tmp / "out"
        self.state.mkdir(mode=0o700)
        (self.out / "sub").mkdir(parents=True)
        (self.out / "sub" / "a.txt").write_bytes(b"precious\n")
        (self.out / "b.txt").write_bytes(b"other\n")

    def copy_synced(self, rel):
        """Copies OUT/REL and returns (the result, the (device, inode, is a directory) of each descriptor synced)."""
        synced = []
        real = os.fsync

        def record(fd):
            st = os.fstat(fd)
            synced.append((st.st_dev, st.st_ino, stat.S_ISDIR(st.st_mode)))
            real(fd)

        with mock.patch.object(K.os, "fsync", side_effect=record):
            rc = K.copy(1 << 20, str(self.state), RID, str(self.out), rel)
        return rc, synced

    @staticmethod
    def ident(path):
        st = os.lstat(path)
        return (st.st_dev, st.st_ino, stat.S_ISDIR(st.st_mode))

    def test_the_copy_is_made_and_every_directory_it_makes_and_publishes_in_is_synced(self):
        rc, synced = self.copy_synced(b"sub/a.txt")
        kept = self.state / "runs-kept" / RID
        self.assertEqual(rc, 0)
        self.assertEqual((kept / "sub" / "a.txt").read_bytes(), b"precious\n")
        self.assertEqual([p.name for p in kept.iterdir()], ["sub"], "no temporary file is left")
        self.assertIn(self.ident(kept / "sub" / "a.txt"), synced, "the file is synced")
        for d, why in ((self.state, "the parent of runs-kept, which the copy made"), (self.state / "runs-kept", "the parent of runs-kept/ID"),
                       (kept, "the parent of sub, and the directory the temporary name left"), (kept / "sub", "the directory the copy is published in")):
            self.assertIn(self.ident(d), synced, "%s is synced: %s" % (d, why))

    def test_a_copy_into_directories_that_are_there_syncs_them_and_their_parents(self):
        # runs-kept/ID made by a copy that was killed before it synced their parents: the next copy syncs them, since it cannot tell
        kept = self.state / "runs-kept" / RID
        kept.mkdir(parents=True, mode=0o700)
        rc, synced = self.copy_synced(b"b.txt")
        self.assertEqual(rc, 0)
        self.assertEqual((kept / "b.txt").read_bytes(), b"other\n")
        for d in (self.state, self.state / "runs-kept", kept):
            self.assertIn(self.ident(d), synced, "%s is synced although the copy did not make what is in it" % d)

    def test_a_copy_under_another_name_changes_nothing_of_the_source(self):
        # clean compares the ctime of each file of a run with that before its archive was made: a link to the source would change it
        src = self.out / "sub" / "a.txt"
        paths = src, src.parent, self.out
        before = [os.lstat(p) for p in paths]
        rc = K.main(["keep_files.py", "copy", str(1 << 20), str(self.state), RID, str(self.out), "sub/a.txt", "new/a.txt.saved"])
        self.assertEqual(rc, 0)
        kept = self.state / "runs-kept" / RID
        self.assertEqual((kept / "new" / "a.txt.saved").read_bytes(), b"precious\n")
        self.assertFalse((kept / "sub").exists())
        for old, path in zip(before, paths):
            now = os.lstat(path)
            self.assertEqual((now.st_ctime_ns, now.st_mtime_ns, now.st_nlink), (old.st_ctime_ns, old.st_mtime_ns, old.st_nlink), str(path))
        for bad in ("../x", "", "/x"):
            with mock.patch("sys.stderr", io.StringIO()) as err:
                self.assertEqual(K.main(["keep_files.py", "copy", str(1 << 20), str(self.state), RID, str(self.out), "b.txt", bad]), 1, bad)
            self.assertIn("is not a name that can be kept", err.getvalue())

    def test_a_directory_sync_the_file_system_does_not_do_is_a_warning(self):
        import errno
        real = os.fsync
        for code in (errno.EINVAL, errno.ENOTSUP):
            with self.subTest(errno=errno.errorcode[code]):
                def refuse_directory(fd):
                    if stat.S_ISDIR(os.fstat(fd).st_mode):
                        raise OSError(code, os.strerror(code))
                    real(fd)

                err = io.StringIO()
                with mock.patch.object(K.os, "fsync", side_effect=refuse_directory), mock.patch("sys.stderr", err):
                    rc = K.main(["keep_files.py", "copy", str(1 << 20), str(self.state), RID, str(self.out), "sub/a.txt"])
                self.assertEqual(rc, 0, err.getvalue())
                self.assertEqual((self.state / "runs-kept" / RID / "sub" / "a.txt").read_bytes(), b"precious\n")
                self.assertIn("warning: %s was not synced: its file system does not sync a directory (%s)"
                              % (self.state / "runs-kept" / RID / "sub", os.strerror(code)), err.getvalue())

    def test_a_directory_sync_that_fails_fails_the_copy(self):
        real = os.fsync

        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(5, "Input/output error")
            real(fd)

        err = io.StringIO()
        with mock.patch.object(K.os, "fsync", side_effect=fail_directory), mock.patch("sys.stderr", err):
            rc = K.main(["keep_files.py", "copy", str(1 << 20), str(self.state), RID, str(self.out), "b.txt"])
        self.assertEqual(rc, 1)
        self.assertIn("write failed: Input/output error", err.getvalue())


class SyncKept(unittest.TestCase):
    """keep_files.py sync: a copy that runs-kept holds already, which a clean keeps in place of copying it again, is made as durable as a copy."""

    def setUp(self):
        import hashlib
        self.tmp = Path(tempfile.mkdtemp())
        self.state = self.tmp / "s"
        self.kept = self.state / "runs-kept" / RID
        (self.kept / "sub").mkdir(parents=True, mode=0o700)
        (self.kept / "sub" / "a.txt").write_bytes(b"precious\n")
        self.sha = hashlib.sha256(b"precious\n").hexdigest()

    def run_sync(self, rel="sub/a.txt", sha=None, fsync=None):
        """(exit status, standard error, the (device, inode, is a directory) of each descriptor synced) of keep_files.py sync."""
        synced, real, err = [], os.fsync, io.StringIO()

        def record(fd):
            st = os.fstat(fd)
            synced.append((st.st_dev, st.st_ino, stat.S_ISDIR(st.st_mode)))
            (fsync or real)(fd)

        with mock.patch.object(K.os, "fsync", side_effect=record), mock.patch("sys.stderr", err):
            rc = K.main(["keep_files.py", "sync", str(1 << 20), str(self.state), RID, rel, sha or self.sha])
        return rc, err.getvalue(), synced

    def test_the_file_its_directory_and_the_parent_of_each_directory_on_its_way_are_synced(self):
        # a copy killed after its rename and before its directory sync left the name: nothing proves it durable but a sync now
        rc, err, synced = self.run_sync()
        self.assertEqual((rc, err), (0, ""))
        self.assertIn(Copy.ident(self.kept / "sub" / "a.txt"), synced, "the file is synced")
        for d in (self.state, self.state / "runs-kept", self.kept, self.kept / "sub"):
            self.assertIn(Copy.ident(d), synced, "%s is synced" % d)
        self.assertEqual((self.kept / "sub" / "a.txt").read_bytes(), b"precious\n")

    def test_a_directory_sync_the_file_system_does_not_do_is_a_warning(self):
        import errno

        def refuse_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))

        rc, err, _ = self.run_sync(fsync=refuse_directory)
        self.assertEqual(rc, 0, err)
        self.assertIn("warning: %s was not synced: its file system does not sync a directory" % (self.kept / "sub"), err)

    def test_a_sync_that_fails_fails_it(self):
        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(5, "Input/output error")

        rc, err, _ = self.run_sync(fsync=fail_directory)
        self.assertEqual(rc, 1)
        self.assertIn("write failed: Input/output error", err)

    def test_other_bytes_a_link_and_a_missing_directory_are_refused_and_nothing_is_made(self):
        rc, err, _ = self.run_sync(sha="0" * 64)
        self.assertEqual(rc, 1)
        self.assertIn("sub/a.txt no longer holds the bytes it was kept with", err)
        (self.tmp / "outside").write_bytes(b"precious\n")
        os.symlink(str(self.tmp / "outside"), self.kept / "l.txt")
        rc, err, _ = self.run_sync(rel="l.txt")
        self.assertEqual(rc, 1)
        self.assertIn("l.txt cannot be read", err)
        rc, err, _ = self.run_sync(rel="gone/a.txt")
        self.assertEqual(rc, 1)
        self.assertFalse((self.kept / "gone").exists(), "a missing directory is not made")


class Inventory(unittest.TestCase):
    LIMIT = 1000

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "out"
        (self.out / "sub").mkdir(parents=True)

    def inventory(self, limit=LIMIT):
        """(exit status, [(rel, size, sha)], the end of the list, standard error) of keep_files.py inventory LIMIT OUT."""
        r, w = os.pipe()
        err = io.StringIO()
        saved = os.dup(1)
        try:
            os.dup2(w, 1)
            os.close(w)
            with mock.patch("sys.stderr", err):
                rc = K.main(["keep_files.py", "inventory", str(limit), str(self.out)])
        finally:
            os.dup2(saved, 1)
            os.close(saved)
        with os.fdopen(r, "rb") as f:
            fields = f.read().split(b"\0")
        self.assertEqual(fields[-1], b"", "every field ends with a NUL")
        fields = fields[:-1]
        recs = [tuple(fields[i:i + 3]) for i in range(0, len(fields), 3)]
        return rc, [(a.decode(), int(b), c.decode()) for a, b, c in recs[:-1]], recs[-1], err.getvalue()

    @staticmethod
    def sha(data):
        import hashlib
        return hashlib.sha256(data).hexdigest()

    def test_each_file_is_listed_with_its_size_and_sha256_and_the_list_ends_with_its_count(self):
        (self.out / "sub" / "a.txt").write_bytes(b"precious\n")
        (self.out / "manifest.json").write_bytes(b"{}")
        (self.out / "at-limit.bin").write_bytes(b"x" * self.LIMIT)
        (self.out / "over-limit.bin").write_bytes(b"y" * (self.LIMIT + 1))
        os.symlink("sub/a.txt", self.out / "link")
        rc, recs, end, err = self.inventory()
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(recs, [("at-limit.bin", self.LIMIT, self.sha(b"x" * self.LIMIT)), ("over-limit.bin", self.LIMIT + 1, "-"),
                                ("sub/a.txt", 9, self.sha(b"precious\n"))])
        self.assertEqual(end, (b"", b"3", b"end"))

    def test_no_more_than_the_limit_and_one_byte_is_read_of_a_file_that_grows_past_it(self):
        # the size taken says the file is within the limit; its bytes say otherwise (it grew after its size was taken)
        (self.out / "grow.bin").write_bytes(b"z" * (5 * self.LIMIT))
        real_fstat, real_read, got = os.fstat, os.read, []

        def small_fstat(fd):
            st = real_fstat(fd)
            if stat.S_ISREG(st.st_mode) and st.st_size == 5 * self.LIMIT:
                st = os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, st.st_uid, st.st_gid, 10) + tuple(st)[7:])
            return st

        def counted_read(fd, n):
            data = real_read(fd, n)
            got.append(len(data))
            return data

        with mock.patch.object(K.os, "fstat", side_effect=small_fstat), mock.patch.object(K.os, "read", side_effect=counted_read):
            rc, recs, _, _ = self.inventory()
        self.assertEqual(rc, 0)
        self.assertEqual([r[2] for r in recs], ["-"], "a file found over the limit as it is read is over the limit")
        self.assertLessEqual(sum(got), self.LIMIT + 1)

    def test_a_file_swapped_for_a_fifo_after_it_was_listed_is_not_waited_on(self):
        (self.out / "x.diff").write_bytes(b"x\n")
        real_open = os.open

        def swap(path, flags, *args, **kw):
            if path in ("x.diff", b"x.diff") and not flags & os.O_DIRECTORY:
                os.unlink(path, dir_fd=kw.get("dir_fd"))
                os.mkfifo(path, dir_fd=kw.get("dir_fd"))
            return real_open(path, flags, *args, **kw)

        with mock.patch.object(K.os, "open", side_effect=swap):
            rc, recs, end, err = self.inventory()
        self.assertEqual((rc, recs, end), (1, [], (b"", b"0", b"end")))
        self.assertIn("x.diff: is no longer a regular file", err)

    def test_a_file_swapped_for_a_link_after_it_was_listed_is_not_followed(self):
        (self.out / "x.diff").write_bytes(b"x\n")
        (self.tmp / "outside").write_bytes(b"secret\n")
        real_open = os.open

        def swap(path, flags, *args, **kw):
            if path in ("x.diff", b"x.diff") and not flags & os.O_DIRECTORY:
                os.unlink(path, dir_fd=kw.get("dir_fd"))
                os.symlink(str(self.tmp / "outside"), path, dir_fd=kw.get("dir_fd"))
            return real_open(path, flags, *args, **kw)

        with mock.patch.object(K.os, "open", side_effect=swap):
            rc, recs, _, err = self.inventory()
        self.assertEqual((rc, recs), (1, []))
        self.assertIn("x.diff: cannot be read", err)

    def test_a_list_that_cannot_be_written_exits_3_and_says_so(self):
        (self.out / "a.txt").write_bytes(b"a\n")
        err = io.StringIO()
        saved = os.dup(1)
        full = os.open("/dev/full", os.O_WRONLY)
        try:
            os.dup2(full, 1)
            with mock.patch("sys.stderr", err):
                rc = K.main(["keep_files.py", "inventory", str(self.LIMIT), str(self.out)])
        finally:
            os.dup2(saved, 1)
            os.close(saved)
            os.close(full)
        self.assertEqual(rc, 3)
        self.assertIn("the list could not be written (No space left on device)", err.getvalue())

    def test_the_copy_reads_no_more_than_the_limit_and_one_byte(self):
        (self.out / "grow.bin").write_bytes(b"z" * (5 * self.LIMIT))
        real_fstat, real_read, got = os.fstat, os.read, []

        def small_fstat(fd):
            st = real_fstat(fd)
            if stat.S_ISREG(st.st_mode) and st.st_size == 5 * self.LIMIT:
                st = os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, st.st_uid, st.st_gid, 10) + tuple(st)[7:])
            return st

        def counted_read(fd, n):
            data = real_read(fd, n)
            got.append(len(data))
            return data

        state = self.tmp / "s"
        state.mkdir(mode=0o700)
        with mock.patch.object(K.os, "fstat", side_effect=small_fstat), mock.patch.object(K.os, "read", side_effect=counted_read):
            with self.assertRaisesRegex(K.Refused, "grew past the limit of 1000 bytes"):
                K.copy(self.LIMIT, str(state), RID, str(self.out), b"grow.bin")
        self.assertLessEqual(sum(got), self.LIMIT + 1)


if __name__ == "__main__":
    unittest.main()

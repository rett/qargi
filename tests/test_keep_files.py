#!/usr/bin/env python3
"""lib/keep_files.py copy, the copy behind the keeping of side files by `qargi local clean`: it still copies, and it makes the copy durable,
syncing the file before its rename, the destination directory after it and the parent of each directory it makes. Run: python3 tests/test_keep_files.py"""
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

    def test_a_copy_into_directories_that_are_there_syncs_the_directory_it_is_published_in(self):
        self.assertEqual(self.copy_synced(b"sub/a.txt")[0], 0)
        rc, synced = self.copy_synced(b"b.txt")
        kept = self.state / "runs-kept" / RID
        self.assertEqual(rc, 0)
        self.assertEqual((kept / "b.txt").read_bytes(), b"other\n")
        self.assertIn(self.ident(kept), synced)
        self.assertNotIn(self.ident(self.state), synced, "a directory that was there is not made again, so its parent is not synced")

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


if __name__ == "__main__":
    unittest.main()

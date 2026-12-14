"""Process group cleanup deadlines, with a simulated clock and kernel probes."""
import hermetic  # noqa: F401
from pathlib import Path
import signal
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import local_run as R


class KillGroup(unittest.TestCase):
    def watch(self, gone_at):
        proc = mock.Mock(pid=12345)
        signals = []
        now = 0

        def advance(seconds):
            nonlocal now
            now += 1  # simulate a loaded host resuming once a second
            self.assertLessEqual(now, 35)

        def killpg(pgid, sig):
            self.assertEqual(pgid, proc.pid)
            if sig:
                signals.append((sig, now))
            elif now >= gone_at:
                raise ProcessLookupError

        # An empty /proc sample alone cannot establish that the group is gone.
        with mock.patch.object(R.os, "listdir", return_value=[]), \
                mock.patch.object(R.os, "killpg", killpg), \
                mock.patch.object(R.time, "monotonic", lambda: now), \
                mock.patch.object(R.time, "sleep", advance):
            left = R.kill_group(proc)
        return left, now, signals

    def test_gone_during_term(self):
        self.assertEqual(self.watch(gone_at=2), (0, 2, [(signal.SIGTERM, 0)]))

    def test_reaped_late_after_kill(self):
        self.assertEqual(self.watch(gone_at=17),
                         (0, 17, [(signal.SIGTERM, 0), (signal.SIGKILL, 5)]))

    def test_still_addressable_after_kill_watch(self):
        self.assertEqual(self.watch(gone_at=36),
                         (1, 35, [(signal.SIGTERM, 0), (signal.SIGKILL, 5)]))


if __name__ == "__main__":
    unittest.main()

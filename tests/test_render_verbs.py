#!/usr/bin/env python3
"""lib/render_verbs.py report_answer. `admitted` with CLOCK_ROLLBACK waits (exit 75): the attempt is not known to have settled."""
import hermetic  # first: scrubs the caller's environment
import contextlib, io, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
import render_verbs as V


def checked(answer, code=None, receipts=()):
    out = {"answer": answer, "receipts": list(receipts), "verdict": {"verdict": "ok", "code": None, "at_sequence": None, "head": None,
                                                                      "send_stop": False}}
    if code is not None:
        out["code"] = code
    return out


def run(answer, verb, attempt=None):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = V.report_answer(answer, verb, attempt)
    return rc, out.getvalue(), err.getvalue()


class ReportAnswer(unittest.TestCase):
    def test_admitted_clock_rollback_with_no_receipt_waits(self):
        for verb in ("launch", "retransmit"):
            rc, out, err = run(checked("admitted", "CLOCK_ROLLBACK"), verb, "att-1")
            self.assertEqual(rc, V.EXIT_PENDING, verb)
            self.assertEqual(V.EXIT_PENDING, 75)
            self.assertIn("answer: admitted CLOCK_ROLLBACK\n", out)
            self.assertIn("verdict: ok; head none\n", out)
            self.assertIn("no receipt of attempt att-1 came back", out)
            self.assertIn("no verified receipt of the attempt att-1 came back: the launch is not known to have settled", err)
            self.assertIn("render %s:" % verb, err)

    def test_an_unsigned_error_is_refused_not_pending(self):
        rc, out, err = run(checked("error", "MALFORMED"), "launch", "att-1")
        self.assertEqual(rc, V.EXIT_REFUSED)
        self.assertIn("answer: error MALFORMED\n", out)


if __name__ == "__main__":
    unittest.main()

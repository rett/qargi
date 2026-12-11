#!/usr/bin/env python3
"""lib/render_verbs.py report_answer: what the verbs print and return for the checked answer of a launch, a retransmission or a status.

  admitted CLOCK_ROLLBACK   (draft revision 18, sections 6.1 and 6.2) an immediate launch that committed its admission and then found the
                            clock behind the witnessed floor: the answer is `admitted` with the code, the call consumed, the units reserved,
                            and no receipt. The verb prints the answer and its code and waits (exit 75): nothing says what the broker did
                            with the attempt, so it is not known to have settled, and the lead asks again with status or retransmit

Offline; no broker, no scratch home needed. Run: python3 tests/test_render_verbs.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import contextlib, io, os, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
import render_verbs as V  # noqa: E402


def checked(answer, code=None, receipts=()):
    """The shape of a checked answer (Gate._checked): the broker's answer and code, its verified receipts and the verdict over them."""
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

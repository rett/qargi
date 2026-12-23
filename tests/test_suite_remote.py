#!/usr/bin/env python3
"""The parts of a whole-suite run on another host that decide without running anything (lib/suite_remote.py): the digest of the code, the comparison of two doctor
results, why a run ended, the document and its bounds, a record against the text that was signed, and the skip reports. The verb itself: tests/test_suite_serve.sh.
Run: python3 tests/test_suite_remote.py"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import hermetic  # noqa: F401  (a scratch HOME and no live data)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import marshal_sign as S  # noqa: E402
import suite_remote as R  # noqa: E402

OID = "1" * 40
TREE = "2" * 40


class Scratch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def path(self, *names):
        return os.path.join(self.dir, *names)

    def write(self, name, text):
        os.makedirs(os.path.dirname(self.path(name)), exist_ok=True)
        with open(self.path(name), "w", encoding="utf-8") as f:
            f.write(text)
        return self.path(name)


class CodeDigest(Scratch):
    def setUp(self):
        super().setUp()
        for name, text in (("VERSION", "1.2.3\n"), ("bin/tool", "x"), ("lib/a.py", "a"), ("lib/sub/b.json", "b"), ("docs/x.md", "x")):
            self.write(name, text)
        self.first = R.code_digest(self.dir)

    def test_the_version_and_the_code(self):
        self.assertEqual(self.first["version"], "1.2.3")
        self.assertRegex(self.first["code"], r"\A[0-9a-f]{64}\Z")

    def test_what_does_not_change_it(self):
        self.write("lib/__pycache__/a.pyc", "x")
        self.write("lib/__pycache__/a.pyc.139", "x")     # what a write that was cut off leaves
        self.write("lib/a.pyc", "x")
        self.write("docs/x.md", "y")
        os.utime(self.path("lib/a.py"), (1, 1))
        self.assertEqual(R.code_digest(self.dir), self.first)

    def test_what_changes_it(self):
        seen = {self.first["code"]}
        for name, text in (("lib/sub/b.json", "c"), ("bin/tool", "y"), ("lib/new", ""), ("VERSION", "1.2.4\n")):
            self.write(name, text)
            seen.add(R.code_digest(self.dir)["code"])
        os.rename(self.path("lib/new"), self.path("lib/newer"))
        seen.add(R.code_digest(self.dir)["code"])
        self.assertEqual(len(seen), 6)


class Doctor(unittest.TestCase):
    HERE = {"command": "make doctor", "exit": 0, "lines": ["ok: a 1", "ok: b 2"]}

    def found(self, **changed):
        return R.doctor_differs(self.HERE, dict(copy.deepcopy(self.HERE), **changed))

    def test_equal(self):
        self.assertEqual(self.found(), {"equal": True})

    def test_the_first_difference_is_named(self):
        for changed, what, asked, found in (
                ({"command": "sh doctor"}, "command", "make doctor", "sh doctor"), ({"command": None}, "missing", "make doctor", None), ({"exit": 1}, "exit", 0, 1),
                ({"lines": ["ok: a 1", "ok: b 3"]}, "lines", "ok: b 2", "ok: b 3"), ({"lines": ["ok: a 1"]}, "lines", "ok: b 2", None),
                ({"lines": ["ok: a 1", "ok: b 2", "more"]}, "lines", None, "more"), ({"exit": 1, "lines": []}, "lines", "ok: a 1", None)):
            with self.subTest(changed=changed):
                d = self.found(**changed)
                self.assertEqual((d["equal"], d["what"], d["asked"], d["found"]), (False, what, asked, found))

    def test_a_line_of_another_host_is_shown_without_its_control_characters(self):
        self.assertNotIn("\x1b", self.found(lines=["\x1b[2J"])["text"])


class Reason(unittest.TestCase):
    def test_the_code_of_a_refusal(self):
        contract = 'qargi-refusal/1 {"code":"suite-queue-busy","exit":1}\nqargi: refused [suite-queue-busy] the suite queue is busy\n'
        self.assertEqual(R.reason_of("a warning\n" + contract), ("suite-queue-busy", "a warning\nqargi: refused [suite-queue-busy] the suite queue is busy"))

    def test_the_code_at_the_start_of_a_message(self):
        self.assertEqual(R.reason_of("qargi: verify-env-cpu-no-user-manager: the scope could not be made\n  x\n")[0], "verify-env-cpu-no-user-manager")

    def test_no_code(self):
        self.assertEqual(R.reason_of("qargi: could not: x\n"), (None, "qargi: could not: x"))
        self.assertEqual(R.reason_of(""), (None, ""))


class Document(Scratch):
    def setUp(self):
        super().setUp()
        self.key = self.path("marshal_ed25519")
        self.signers = self.write("signers", S.keygen(self.key, "qargi-b").replace(S.NS, R.NS) + "\n")
        self.request = {"project": "app", "commit": OID, "tree": TREE, "refs": {"refs/remotes/origin/develop": OID, "refs/remotes/origin/master": None}, "qargi": R.code_digest()}
        self.write("request.json", json.dumps(self.request))
        self.record = {"sha": OID, "tree": TREE, "result": "pass", "at": "2026-01-01T00:00:00Z", "command": "true", "seconds": 2, "mode": "", "run": "command", "skips": ["a", "a"],
                       "environment": {"id": "0" * 12, "readback": {"load": 0.25}}}
        self.doctor = {"command": "make doctor", "exit": 0, "lines": ["ok: ü"]}

    def make(self, record=None, log=""):
        return R.write_document(self.dir, record or self.record, self.doctor, self.key, log)

    def stored(self):
        """The record of the asking host: the members of the document and the signed text itself."""
        with open(self.path("document"), encoding="ascii") as f:
            text = f.read()
        with open(self.path("signature"), encoding="ascii") as f:
            sig = f.read()
        return dict(json.loads(text), remote={"principal": "qargi-b", "document": text, "signature": sig, "reference": {}})

    def test_a_record_that_says_what_was_signed(self):
        self.make()
        got = R.check_record(self.stored(), self.signers)
        self.assertEqual(got, {"ok": True, "principal": "qargi-b"})
        self.assertEqual(self.stored()["skips"], ["a", "a"])

    def test_a_record_that_does_not(self):
        self.make()
        good = self.stored()
        changes = {
            "result": lambda r: r.update(result="fail"), "sha": lambda r: r.update(sha="3" * 40), "tree": lambda r: r.pop("tree"), "one more member": lambda r: r.update(more=1),
            "a number for true": lambda r: r.update(seconds=2.0), "no document": lambda r: r.pop("remote"), "another signer": lambda r: r["remote"].update(principal="qargi-c"),
            "both altered": lambda r: (r.update(seconds=3), r["remote"].update(document=r["remote"]["document"].replace('"seconds":2', '"seconds":3'))),
            "a member twice": lambda r: r["remote"].update(document='{"sha":"x",' + r["remote"]["document"][1:]), "no JSON": lambda r: r["remote"].update(document="{"),
            "no signature": lambda r: r["remote"].update(signature="")}
        for name, change in changes.items():
            with self.subTest(name):
                bad = copy.deepcopy(good)
                change(bad)
                self.assertFalse(R.check_record(bad, self.signers)["ok"])

    def test_a_signer_that_is_removed_or_of_another_namespace(self):
        self.make()
        good = self.stored()
        with open(self.signers, encoding="ascii") as f:
            line = f.read()
        self.assertFalse(R.check_record(good, self.write("none", ""))["ok"])
        self.assertFalse(R.check_record(good, self.write("other", line.replace(R.NS, S.NS)))["ok"])
        self.assertFalse(R.check_record(good, self.path("absent"))["ok"])

    def test_the_failing_names_are_bounded(self):
        log = self.write("log", "".join("FAIL: test_%d\n" % i for i in range(R.NAMES_MAX + 5)) + "FAIL: test_1\n--- FAIL: " + "x" * 999 + "\nnot FAIL: this\n")
        self.make(dict(self.record, result="fail"), log)
        doc = self.stored()
        self.assertEqual((len(doc["failing_tests"]), doc["failing_total"]), (R.NAMES_MAX, R.NAMES_MAX + 6))

    def refused(self, cause, *args):
        with self.assertRaises(R.Bad) as e:
            self.make(*args)
        self.assertEqual(e.exception.cause, cause)
        self.assertFalse(os.path.exists(self.path("document")))

    def test_a_long_skip_report_is_signed_whole(self):
        self.make(dict(self.record, skips=["x" * 1000] * 1000))
        self.assertTrue(R.check_record(self.stored(), self.signers)["ok"])

    def test_a_document_that_cannot_be_signed_whole_is_none(self):
        self.refused("document-size", dict(self.record, skips=["x" * 1000] * 1100))

    def test_a_record_of_another_commit_or_tree_is_none(self):
        self.refused("record", dict(self.record, sha="3" * 40))
        self.refused("record", dict(self.record, tree="3" * 40))

    def test_a_qargi_that_changed_during_the_run_gives_none(self):
        self.write("request.json", json.dumps(dict(self.request, qargi={"version": "0", "code": "0" * 64})))
        self.refused("qargi-differs")

    def test_a_key_that_does_not_sign_gives_none(self):
        os.chmod(self.key, 0o644)
        self.refused("key")

    def test_the_public_half_of_another_key_is_no_key(self):
        self.assertTrue(R.key_check(self.key)["ok"])
        S.keygen(self.path("second"), "qargi-b")
        shutil.copy(self.path("second.pub"), self.key + ".pub")
        with self.assertRaises(R.Bad) as e:
            R.key_check(self.key)
        self.assertEqual(e.exception.cause, "key")


class Skips(unittest.TestCase):
    def case(self, report, reference, what, extra=(), lacking=()):
        got = R.compare_skips(report, reference)
        self.assertEqual((got["ok"], got["what"], got["extra"], got["lacking"]), (what is None, what, list(extra), list(lacking)))

    def test_a_pass_that_counts(self):
        self.case([], [], None)
        self.case(["a", "b", "b"], ["b", "a", "b"], None)
        self.case(["a", "b"], ["a", "b", "c", "d"], None, (), ["c", "d"])     # half of the reference is not more than half

    def test_a_line_that_ran_here(self):
        self.case(["a", "x"], ["a"], "extra", ["x"])
        self.case(["a", "a"], ["a", "b"], "extra", ["a"], ["b"])              # twice there and once here
        self.case(["a"], [], "extra", ["a"])

    def test_a_report_that_lost_its_lines(self):
        self.case(None, ["a"], "missing", (), ["a"])
        self.case(None, [], "missing")
        self.case([], ["a"], "empty", (), ["a"])
        self.case(["a"], ["a", "b", "c"], "short", (), ["b", "c"])
        self.case(["x"], ["a", "b", "c"], "short", ["x"], ["a", "b", "c"])


class Lock(Scratch):
    def lock(self, text):
        self.write("lock/pid", text)
        return R.live(self.dir)

    def test_the_holder_of_the_lock(self):
        me = os.getpid()
        self.assertIsNone(R.live(self.dir))
        self.assertEqual(self.lock("%d %s\n" % (me, R.start_token(me))), me)
        self.assertIsNone(self.lock("%d 1\n" % me))              # the pid was given to another process
        gone = subprocess.Popen(["true"])
        gone.wait()
        self.assertIsNone(self.lock("%d 1\n" % gone.pid))
        os.unlink(self.path("lock/pid"))
        os.utime(self.path("lock"))
        self.assertEqual(R.live(self.dir), 0)                    # being taken
        os.utime(self.path("lock"), (1, 1))
        self.assertIsNone(R.live(self.dir))


if __name__ == "__main__":
    unittest.main()

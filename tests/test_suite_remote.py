#!/usr/bin/env python3
"""The parts of a whole-suite run on another host that decide without running anything (lib/suite_remote.py): the digest of the code, the comparison of two doctor
results, why a run ended, the document and its bounds, a record against the text that was signed, and the skip reports; and for the host that asks, what is sent and which
answers it reads. The verbs themselves: tests/test_suite_serve.sh and tests/test_suite_on.sh.
Run: python3 tests/test_suite_remote.py"""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import hermetic  # noqa: F401  (a scratch HOME and no live data)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import marshal_sign as S  # noqa: E402
import suite_remote as R  # noqa: E402

OID = "1" * 40
NONCE = "a" * 32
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
        self.request = {"nonce": NONCE, "project": "app", "commit": OID, "tree": TREE, "refs": {"refs/remotes/origin/develop": OID, "refs/remotes/origin/master": None}, "qargi": R.code_digest()}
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
        self.assertEqual((self.stored()["skips"], self.stored()["nonce"]), (["a", "a"], NONCE))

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


class LocalSkips(Scratch):
    A, B = "a" * 16, "b" * 16

    def judge(self, record):
        got = R.local_skips(record, self.path("p.skips-%s.json" % self.A))
        return got["ok"], got["what"]

    def test_a_suite_that_never_reported_is_held_to_nothing(self):
        for other in ("pq", "p.x"):
            self.write("%s.skips-%s.json" % (other, self.B), "")
        self.assertEqual((True, "silent"), self.judge({}))

    def test_one_that_reported_under_another_identity_has_to_report(self):
        self.write("p.skips-%s.json" % self.B, "")
        self.assertEqual((False, "missing"), self.judge({}))
        self.assertEqual((True, None), self.judge({"skips": []}))
        self.assertEqual((False, "first"), self.judge({"skips": ["a: b"]}))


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


class Sent(Scratch):
    """What the asking host names and sends: the refs, the candidates, the bundle and the request."""

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.path("r")] + list(args), capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def setUp(self):
        super().setUp()
        subprocess.run(["git", "init", "-q", "-b", "develop", self.path("r")], check=True)
        self.git("config", "user.name", "t")
        self.git("config", "user.email", "t@example.net")
        for n in ("one", "two"):
            self.git("commit", "-q", "--allow-empty", "-m", n)
        self.git("branch", "master", "HEAD^")
        self.git("checkout", "-q", "-b", "feature/x")
        self.git("commit", "-q", "--allow-empty", "-m", "three")
        self.head, self.develop, self.first = (self.git("rev-parse", r) for r in ("HEAD", "HEAD^", "HEAD~2"))

    def test_the_refs_and_the_candidates(self):
        self.git("tag", "light")
        self.git("tag", "-a", "-m", "v", "v1", "develop")
        self.git("tag", "tree", "HEAD^{tree}")
        self.git("update-ref", "refs/remotes/origin/master", self.first)
        self.git("update-ref", "refs/remotes/origin/other", self.first)
        got = R.offer(self.path("r"), self.head)
        self.assertEqual(got["refs"], {"refs/remotes/origin/develop": None, "refs/remotes/origin/master": self.first, "refs/tags/light": self.head,
                                       "refs/tags/v1": self.git("rev-parse", "v1"), "refs/tags/tree": self.git("rev-parse", "HEAD^{tree}")})
        self.assertEqual((got["commit"], got["tree"]), (self.head, self.git("rev-parse", "HEAD^{tree}")))
        self.assertEqual(sorted(got["candidates"]), sorted([self.head, self.develop, self.first]))      # each once, and commits only
        self.assertEqual(got["candidates"][0], self.head)

    def test_the_candidates_are_bounded(self):
        for n in range(4):
            self.git("tag", "-a", "-m", "v", "t%d" % n, self.git("commit-tree", "-m", str(n), "HEAD^{tree}"))
        with mock.patch.object(R, "CANDIDATES_MAX", 5):
            got = R.offer(self.path("r"), self.head)["candidates"]
        self.assertEqual(len(got), 5)
        self.assertLess({self.head, self.develop, self.first}, set(got))

    def pack(self, held, refs=None):
        return R.pack(self.path("r"), "x", self.path("b"), {"commit": self.head, "refs": refs or {}, "held": held})

    def test_the_bundle_leaves_out_what_the_other_host_has(self):
        got = self.pack([self.develop])
        with open(self.path("b"), "rb") as f:
            data = f.read()
        self.assertEqual(got, {"ok": True, "commits": 1, "bundle": {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}})
        self.assertIn(b"-" + self.develop.encode(), data)
        self.assertIn(b"refs/heads/feature/x", data)

    def test_no_bundle_when_nothing_is_lacking(self):
        self.assertEqual(self.pack([self.head]), {"ok": True, "commits": 0, "bundle": None})
        self.assertFalse(os.path.exists(self.path("b")))
        self.git("tag", "-a", "-m", "v", "v1")                               # but for a tag object there is one
        self.assertIsNotNone(self.pack([self.head], {"refs/tags/v1": self.git("rev-parse", "v1")})["bundle"])

    def test_a_branch_that_moved_is_not_sent(self):
        self.git("commit", "-q", "--allow-empty", "-m", "four")
        with self.assertRaisesRegex(R.Bad, "feature/x moved while the request was made"):
            self.pack([])

    def test_a_request_is_written_as_it_is_read(self):
        req = {"op": "ask", "project": "app", "commit": OID, "candidates": [OID]}
        R.compose(self.path("req"), req)
        with open(self.path("req"), "rb") as f:
            head, body = f.read().split(b"\n", 1)
        self.assertEqual(head, b"qargi-suite 1 %d" % len(body))
        self.assertEqual(json.loads(body), req)
        with self.assertRaises(R.Bad):
            R.compose(self.path("req"), dict(req, commit="HEAD"))


class Answers(Scratch):
    """The answers that the asking host reads: every member checked, and every text printable."""

    def read(self, answer):
        return R.read_answer(self.write("answer", answer if isinstance(answer, str) else json.dumps(dict({"qargi-suite": 1}, **answer))))

    def ask(self, **changed):
        return dict({"answer": "ask", "principal": "qargi-b", "key": "ssh-ed25519 " + "A" * 68, "qargi": {"version": "1.2.3", "code": "0" * 64}, "held": [],
                     "project": {"stored": True, "command": "true", "environment_id": None}, "state": "none"}, **changed)

    def test_the_answers(self):
        for word in ("started", "running", "done"):
            self.assertEqual(self.read({"answer": word, "more": 1}), {"answer": word})
        self.assertEqual(self.read({"answer": "refused", "code": "key", "text": "a\u001b[1m\n\nb"}), {"answer": "refused", "code": "key", "text": "a?[1m\nb"})
        got = self.read(self.ask())
        self.assertEqual((got["state"], got["queue"], got["document"], got["project"]["problem"]), ("none", None, None, None))

    def test_where_the_run_is(self):
        got = self.read(self.ask(state="queued", queue={"place": 2, "behind": "app2\u001b x", "seconds": -1, "expected_seconds": 60, "expected_approximate": True}))
        self.assertEqual(got["queue"], {"place": 2, "behind": "app2? x", "seconds": None, "expected_seconds": 60, "approximate": True})
        self.assertIsNone(self.read(self.ask(state="running", queue="soon"))["queue"])

    def test_a_result_says_when_it_ended(self):
        for doc, at in (('{"at": "2026-01-01T00:00:00Z"}', "2026-01-01T00:00:00Z"), ('{"at": "2026-13-01T00:00:00Z"}', None), ('{"at": 1}', None), ("[]", None), ("x", None)):
            self.assertEqual(self.read(self.ask(state="done", document=doc, signature="s"))["at"], at, doc)

    def test_a_result_says_which_start_it_belongs_to(self):
        for nonce, want in ((NONCE, NONCE), ("x", None), (None, None), ([], None)):
            self.assertEqual(self.read(self.ask(state="done", document=json.dumps({"nonce": nonce}), signature="s"))["nonce"], want, nonce)

    def test_why_a_run_has_no_result(self):
        got = self.read(self.ask(state="gone", reason={"code": "doctor-differs", "text": "t", "what": "line 1", "asked": None, "found": "ok"}))
        self.assertEqual(got["reason"], {"code": "doctor-differs", "text": "t", "what": "line 1", "here": "nothing", "there": '"ok"'})
        self.assertIsNone(self.read(self.ask(state="gone", reason=None))["reason"])

    def test_what_is_no_answer(self):
        for bad in ("", "Welcome", "[]", '{"answer": "started"}', '{"qargi-suite": true, "answer": "started"}', '{"qargi-suite": 2, "answer": "started"}', '{"qargi-suite": 1}',
                    {"answer": "refused"}, {"answer": "refused", "code": "a b"}, {"answer": ["ask"]}, self.ask(key=None), self.ask(principal="a b"), self.ask(key="ssh-ed25519 A' x"),
                    self.ask(qargi={"version": "1.2.3"}), self.ask(project=None), self.ask(project={"stored": True}), self.ask(held=["x"]), self.ask(held=None), self.ask(state="lost"),
                    self.ask(state="done")):
            with self.assertRaises(R.Bad, msg=bad) as cm:
                self.read(bad)
            self.assertEqual(cm.exception.cause, "no-answer")


class Judge(Scratch):
    """A result against what this host asked for: each rule refuses on its own a document that is signed by the accepted key."""

    def setUp(self):
        super().setUp()
        self.key, self.other = self.path("marshal_ed25519"), self.path("other")
        self.signers = self.write("signers", S.keygen(self.key, "qargi-b").replace(S.NS, R.NS) + "\n")
        S.keygen(self.other, "qargi-b")
        doctor = {"command": "sh doctor", "exit": 0, "lines": ["ok: tool 1.0"]}
        self.want = {"project": "app", "commit": OID, "tree": TREE, "command": "true", "environment_id": None, "doctor": doctor}
        self.reference = {"sha": "3" * 40, "at": "2026-01-01T00:00:00Z", "skips": ["a", "b", "b", "c"]}
        self.doc = {"nonce": NONCE, "project": "app", "sha": OID, "tree": TREE, "result": "pass", "at": "2026-01-02T00:00:09Z", "command": "true", "seconds": 9, "mode": "", "run": "command",
                    "skips": ["a", "b", "b"], "doctor": copy.deepcopy(doctor), "host": {"principal": "qargi-b", "qargi": R.code_digest()}, "refs": {}, "failing_tests": [], "failing_total": 0}

    def judge(self, change=None, key=None, ns=None, after=None, want=None):
        doc = copy.deepcopy(self.doc)
        if change:
            change(doc)
        text = json.dumps(doc)
        sig = S.sign(text.encode(), key or self.key, ns or R.NS)
        return R.judge({"principal": "qargi-b", "document": after(text) if after else text, "signature": sig}, dict(self.want, **(want or {})), self.reference, self.signers)

    def refused(self, code, what, *args, **more):
        got = self.judge(*args, **more)
        self.assertEqual((got["ok"], got.get("code"), got.get("what")), (False, code, what), got)
        return got

    def test_a_pass_that_counts(self):
        got = self.judge()
        self.assertTrue(got["ok"], got)
        self.assertEqual((got["result"], got["started"], got["lines_there"], got["lacking"], got["extra"]), ("pass", "2026-01-02T00:00:00Z", 3, ["c"], []))
        self.assertEqual(got["record"]["remote"]["reference"], {"sha": "3" * 40, "at": "2026-01-01T00:00:00Z", "lines": 4, "lacking": 1})
        self.assertEqual(R.check_record(got["record"], self.signers), {"ok": True, "principal": "qargi-b"})

    def test_what_is_not_the_run_that_was_asked_for(self):
        for what, change in (("project", {"project": "other"}), ("commit", {"sha": "4" * 40}), ("tree", {"tree": "4" * 40}), ("command", {"command": "false"}),
                             ("environment", {"environment": {"id": "0" * 12}}), ("time", {"at": "2999-01-01T00:00:00Z"}), ("time", {"at": "yesterday"}), ("time", {"at": None}),
                             ("document", {"more": 1}), ("document", {"nonce": None}), ("document", {"nonce": "x"}), ("document", {"result": "interrupted"}), ("document", {"seconds": -1}), ("document", {"environment": []}), ("document", {"gates": 1})):
            with self.subTest(change):
                self.refused("invalid", what, lambda d, c=change: d.update(c))
        self.refused("invalid", "environment", want={"environment_id": "0" * 12})
        for text in ("", "x", "[]"):
            self.refused("invalid", "document", after=lambda _, t=text: t)

    def test_the_signature(self):
        self.refused("invalid", "signature", after=lambda t: t.replace('"seconds": 9', '"seconds": 8'))
        self.refused("invalid", "signature", ns="qargi-marshal")
        self.refused("invalid", "signature", key=self.other)
        self.write("signers", "")
        self.refused("invalid", "signature")

    def test_another_qargi_or_doctor(self):
        self.refused("differs", "qargi", lambda d: d["host"]["qargi"].update(code="0" * 64))
        self.refused("differs", "qargi", lambda d: d["host"].update(qargi=None))
        for change in ({"command": "true"}, {"exit": 1}, {"lines": []}, {"lines": ["ok: tool 1.0", "more"]}):
            with self.subTest(change):
                self.refused("differs", "doctor", lambda d, c=change: d["doctor"].update(c))
        got = self.refused("differs", "doctor", lambda d: d["doctor"].update(lines=["ok: tool 2.0"]))
        self.assertIn("tool 1.0", got["here"])
        self.assertIn("tool 2.0", got["there"])

    def test_a_waived_part_of_the_environment(self):
        def parts(word):
            return lambda d: d.update(environment={"id": "0" * 12, "parts": {"signals": word}})
        want = {"environment_id": "0" * 12}
        self.assertTrue(self.judge(parts("applied"), want=want)["ok"])
        self.refused("invalid", "waived", parts("waived-failed"), want=want)

    def test_the_lines_that_were_not_run(self):
        for what, skips in (("missing", None), ("empty", []), ("short", ["a"]), ("extra", ["a", "b", "b", "d"]), ("extra", ["a", "a", "b", "b"])):
            with self.subTest(what):
                self.refused("skips", what, lambda d, s=skips: d.update(skips=s))
        self.assertEqual(self.refused("skips", "extra", lambda d: d["skips"].append("d"))["extra"], ["d"])
        self.refused("invalid", "document", lambda d: d.update(skips=[1]))

    def test_what_is_shown_has_the_form_of_a_run(self):
        gate = {"name": "unit tests (é)", "tier": "feature", "result": "fail", "seconds": 3}
        env = {"parts": {"cpu": "waived-failed", "env": "applied"}, "codes": ["verify-env-cpu-readback"]}
        good = {"result": "fail", "run": "gates", "mode": "-j 6, shard 1/2", "gates": [gate, {"name": "b", "tier": "release", "result": "not run"}], "environment": env}
        self.assertTrue(self.judge(lambda d: d.update(copy.deepcopy(good)), key=self.other)["ok"])
        esc = "\u001b[2J"
        for member, value in ([("mode", esc), ("mode", None), ("run", esc), ("gates", {}), ("gates", ["x"])]
                              + [("gates", [dict(gate, **g)]) for g in ({"name": esc}, {"name": "a\u009b"}, {"name": "a\nb"}, {"name": ""}, {"name": 1}, {"result": esc}, {"tier": esc},
                                                                        {"seconds": esc}, {"more": 1})]
                              + [("environment", dict(env, **e)) for e in ({"parts": {esc: "waived-failed"}}, {"parts": {"cpu": esc}}, {"parts": []}, {"codes": [esc]}, {"codes": ["a-b", 1]},
                                                                           {"codes": "a-b"})]):
            for result in ("fail", "pass"):
                with self.subTest(member=member, value=value, result=result):
                    got = self.refused("invalid", "document", lambda d, m=member, v=value, r=result: d.update(copy.deepcopy(good), result=r, **{m: v}))
                    if (member, value) != ("gates", ["x"]):
                        self.assertIn("member " + member, got["why"])

    def test_a_fail_needs_only_to_be_of_the_commit(self):
        def fail(d):
            d.update(result="fail", failing_tests=["FAIL: x\u001b"], failing_total=3, skips=None)
            d["doctor"]["exit"] = 1
        got = self.judge(fail, key=self.other)
        self.assertEqual((got["ok"], got["result"], got["failing"], got["failing_total"]), (True, "fail", ["FAIL: x?"], 3))
        self.refused("invalid", "commit", lambda d: (fail(d), d.update(sha="4" * 40)))


class Meet(Scratch):
    """The other host before anything is sent to it."""

    def test_the_key_the_project_and_qargi(self):
        key = S.keygen(self.path("k"), "qargi-b").split(" ")[-2:]
        signers = self.write("signers", 'qargi-b namespaces="%s" %s\n' % (R.NS, " ".join(key)))
        good = {"principal": "qargi-b", "key": " ".join(key), "qargi": R.code_digest(), "project": {"stored": True, "problem": None, "command": "true", "environment_id": None}}
        self.assertEqual(R.meet(good, "true", None, signers), {"ok": True})
        self.assertEqual(R.meet(good, "true", None, self.path("none"))["what"], "unknown")
        self.assertEqual(R.meet(good, "true", None, self.write("m", 'qargi-b namespaces="qargi-marshal" %s\n' % " ".join(key)))["what"], "unknown")
        for code, what, change in (("host-unknown", "no-key", {"principal": None, "key": None}), ("host-unknown", "unknown", {"principal": "qargi-c"}),
                                   ("host-unknown", "key-differs", {"key": "ssh-ed25519 " + "A" * 68}), ("differs", "qargi", {"qargi": {"version": "0.0.1", "code": "0" * 64}}),
                                   ("differs", "project", {"project": {"stored": False, "problem": None}}), ("differs", "project", {"project": dict(good["project"], problem="bad")}),
                                   ("differs", "command", {"project": dict(good["project"], command="false")}),
                                   ("differs", "environment", {"project": dict(good["project"], environment_id="0" * 12)})):
            with self.subTest(what):
                got = R.meet(dict(good, **change), "true", None, signers)
                self.assertEqual((got["ok"], got["code"], got["what"]), (False, code, what))


if __name__ == "__main__":
    unittest.main()

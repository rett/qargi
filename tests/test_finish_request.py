#!/usr/bin/env python3
"""lib/finish_request.py: what each answer means for a finish that waits for origin, on a scratch repository and mailbox. Offline. Run: python3 tests/test_finish_request.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import finish_request as F  # noqa: E402
import push_request as P  # noqa: E402

# what the finish does after each word: the table of docs/flow/push-requests.md
DOES = {"pushed": "land", "run-started": "open", "run-passed": "open", "malformed": "anew", "not-supported": "stuck", "tip-moved": "anew", "shape": "drop", "not-forward": "drop", "scan": "open",
        "origin-moved": "look", "owner-first": "open", "no-run": "open", "run-failed": "drop", "run-broken": "open", "run-waits": "open", "review-open": "open", "develop-open": "open",
        "unclear": "look", "not-read": "open", "stopped": "open"}


class Verdict(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t = tempfile.TemporaryDirectory()
        cls.addClassCleanup(t.cleanup)
        cls.repo = os.path.join(t.name, "repo")
        cls.git("init", "-q", cls.repo, at=t.name)
        cls.old = cls.commit("old")
        cls.head = cls.commit("head", cls.old)
        cls.merge = cls.commit("Merge branch 'feature/x' into develop", cls.old, cls.head)
        cls.above, cls.beside = cls.commit("above", cls.merge), cls.commit("beside", cls.old)

    @classmethod
    def git(cls, *args, at=None, data=None):
        return subprocess.run(("git", "-c", "user.name=t", "-c", "user.email=t@example.net") + args, cwd=at or cls.repo, input=data, check=True, capture_output=True, text=True).stdout.strip()

    @classmethod
    def commit(cls, text, *parents):
        return cls.git("commit-tree", cls.git("mktree", data=""), "-m", text, *(w for p in parents for w in ("-p", p)))

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, self.box, self.state = (os.path.join(t.name, n) for n in ("kept", "box", "state"))
        for d in (self.dir, self.box, os.path.join(self.state, "finish-intent")):
            os.makedirs(d)
        self.seq = self.number = 0
        self.request("1" * 32)

    def ctx(self, **more):
        return dict({"repo": self.repo, "dir": self.dir, "journal": os.path.join(self.state, "journal"), "state": self.state, "home": "app", "name": "x", "merge": self.merge, "closing": False, "dry": False,
                     "mailbox": self.box, "project": "app", "role": "lead", "result": "result", "next": "push/develop-next", "form": P.contract()}, **more)

    def request(self, nonce, branch="develop", new=None):
        self.seq += 1
        self.nonce = nonce
        req = {"version": 1, "nonce": nonce, "kind": "push-develop", "branch": branch, "old": self.old, "new": new or self.merge, "head": self.head, "feature": "feature/x"}
        data = (json.dumps(req) + "\n").encode()
        P.put(os.path.join(self.dir, nonce + ".json"), data)
        P.save({"dir": self.dir}, {"nonce": nonce, "state": {"made": "2026-01-01T00:00:00Z", "request": P.hashlib.sha256(data).hexdigest(), "review": "", "sent": [{}], "answers": {}, "looked": [],
                                                            "bad_before": [], "seq": self.seq, "closed": False}})

    def put(self, word, number=None, **more):
        self.number = number or self.number + 1
        nonce = "%030x%02x" % (self.number, self.seq)
        doc = dict(dict.fromkeys(P.contract()["answer_keys"]), v=1, project="app", role="lead", detail="", runs=[], failed=[], at="2026-01-01T00:00:00Z", nonce=nonce, request=self.nonce, word=word,
                   branch="develop", new=self.merge)
        with open(os.path.join(self.box, "%d-result-%s.txt" % (self.number, nonce)), "w") as f:
            f.write(json.dumps(dict(doc, **more)) + "\n")

    def says(self, **more):
        return F.verdict(self.ctx(**more))

    def test_what_each_word_does(self):
        self.assertEqual(set(DOES), {w for w, d in P.contract()["words"].items() if d["state"] != "note"})
        for word, does in dict(DOES, unheard="look").items():
            with self.subTest(word):
                self.setUp()
                self.put(word)
                said = self.says()
                self.assertEqual(said["is"], does)
                self.assertEqual(said["exit"] == 0, does == "land")
                self.assertEqual("next: " in said["lines"][-1], does != "land")
        self.setUp()
        self.assertEqual((self.says()["is"], self.says()["exit"]), ("open", 3))
        self.assertEqual(self.says(merge=self.above)["is"], "none")

    def test_the_details_of_scan(self):
        for detail, does in (("secret-found", "drop"), ("name-found", "drop"), ("encoding", "drop"), ("timeout", "open"), (None, "open")):
            with self.subTest(detail):
                self.setUp()
                self.put("scan", detail=detail)
                self.assertEqual(self.says()["is"], does)

    def test_origin_moved_goes_by_where_origin_is(self):
        for at, does, giveup in ((self.merge, "land", None), (self.above, "land", None), (self.beside, "drop", None), ("a" * 40, "open", "no"), ("short", "look", "no")):
            with self.subTest(at):
                self.setUp()
                self.put("origin-moved", origin=at)
                self.assertEqual(self.says()["is"], does)
                if giveup:
                    self.assertEqual(self.says()["giveup"], giveup)

    def test_a_later_word_undoes_no_push(self):
        for later in list(DOES) + ["unheard"]:
            with self.subTest(later):
                self.setUp()
                self.put("pushed")
                self.put(later)
                self.assertEqual(self.says()["is"], "land")

    def test_nothing_is_dropped_after_an_answer_that_left_it_open_whether_origin_has_the_merge(self):
        for first in ("unclear", "unheard"):
            for final in ("shape", "not-forward", "run-failed"):
                with self.subTest(first=first, final=final):
                    self.setUp()
                    self.put(first)
                    ctx = self.ctx(ended="x")
                    rec = P.take_in(ctx)[0]
                    rec["state"]["looked"] = P.judge(ctx, rec)["look"]
                    P.save(ctx, rec)
                    self.put(final)
                    said = self.says()
                    self.assertEqual((said["is"], said["giveup"]), ("look", "no"))
        self.setUp()                                           # one number, two words: neither proves a push, and neither lets the merge go
        self.put("pushed", number=1)
        self.request("2" * 32)
        self.put("shape", number=2)
        self.assertEqual(self.says()["is"], "land")

    def test_an_answer_that_another_contradicts_needs_a_person(self):
        self.put("pushed", number=1)
        self.seq += 1
        self.put("shape", number=1)
        self.assertEqual(self.says()["is"], "look")

    def test_a_request_that_was_given_up_is_closed_by_tip_moved_alone(self):
        self.put("owner-first")
        self.assertEqual((self.says()["is"], self.says()["giveup"]), ("open", "close"))
        self.assertEqual(self.says(closing=True)["is"], "open")
        self.put("tip-moved")
        self.assertEqual((self.says(closing=True)["is"], self.says()["is"]), ("drop", "anew"))
        self.put("pushed")
        self.assertEqual(self.says(closing=True)["is"], "land")

    def test_a_new_request_after_a_final_word_waits_for_its_own_answer(self):
        self.put("tip-moved")
        self.request("2" * 32)
        self.assertEqual(self.says()["is"], "open")

    def test_the_words_of_a_person_end_it(self):
        for ended, does in (("has", "land"), ("lacks", "drop")):
            with self.subTest(ended):
                self.setUp()
                self.put("unclear")
                F.end(self.ctx(ended=ended))
                self.assertEqual(self.says()["is"], does)
                ctx = self.ctx()
                recs = P.take_in(ctx)
                P.hold(ctx, recs)
                self.assertFalse(P.judge(ctx, recs[0])["open"])
                self.assertEqual(self.merge in P.origin_has(ctx, recs, "develop", None), ended == "has")

    def test_the_run_of_develop(self):
        ctx = self.ctx()
        self.put("run-failed")
        self.assertEqual(F.broken(ctx, P.take_in(ctx)), [])                      # origin does not have it, as far as is known
        self.put("pushed")
        self.assertEqual(F.broken(ctx, P.take_in(ctx)), [self.merge])
        for new, word, left in ((self.beside, "run-passed", [self.merge]), (self.above, "pushed", [self.merge]), (self.above, "run-passed", [])):
            self.request("%032x" % (self.seq + 16), new=new)
            self.put(word, new=new)
            self.assertEqual(F.broken(ctx, P.take_in(ctx)), left)

    def test_the_merge_is_made_again_from_its_bytes(self):
        raw = base64.b64encode(subprocess.run(["git", "-C", self.repo, "cat-file", "commit", self.merge], check=True, capture_output=True).stdout).decode()
        self.assertEqual(F.make(self.ctx(raw=raw))["commit"], self.merge)
        other = F.make(self.ctx(raw=raw), True)["commit"]
        self.assertNotEqual(other, self.merge)
        self.assertEqual(other, F.make(self.ctx(raw=raw), True)["commit"])
        self.assertEqual([self.git("log", "-1", "--format=%P %T %an %B", c) for c in (other, self.merge)][0], self.git("log", "-1", "--format=%P %T %an %B", self.merge))

    def test_a_record_that_this_version_does_not_know_is_refused(self):
        path = os.path.join(self.state, "finish-intent", "app-feature-y.json")
        good = {"schema": 3, "mode": "request", "phase": "sent", "old": self.old, "merge": self.merge, "head": self.head}
        for doc, want in ((good, ["y"]), ({"schema": 1}, []), ({}, [])):
            with open(path, "w") as f:
                json.dump(doc, f)
            self.assertEqual([n for n, _ in F.open_finishes(self.state, "app")], want)
        self.assertEqual(F.open_finishes(self.state, "ap"), [])
        for bad in ("{", json.dumps(dict(good, schema=4)), json.dumps(dict(good, phase="x")), json.dumps(dict(good, merge="x")), json.dumps(dict(good, mode=None))):
            with open(path, "w") as f:
                f.write(bad)
            with self.assertRaises(P.Refused) as caught:
                F.open_finishes(self.state, "app")
            self.assertEqual(caught.exception.code, "finish-request-record")


if __name__ == "__main__":
    unittest.main(verbosity=1)

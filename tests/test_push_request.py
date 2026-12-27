#!/usr/bin/env python3
"""lib/push_request.py: the answers. Every word of the form, what is no answer (a link, a pipe, a second name, a size, a doubled key), what a later answer changes, and
that nothing but the form is read as success. Offline, scratch directories only. Run: python3 tests/test_push_request.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import push_request as P  # noqa: E402

NEW, OLD = "a" * 40, "b" * 40
EXITS = {"pushed": 0, "run-started": 3, "run-passed": 0, "malformed": 1, "not-supported": 1, "tip-moved": 1, "shape": 1, "not-forward": 1, "scan": 1, "origin-moved": 1, "owner-first": 1,
         "no-run": 1, "run-failed": 1, "run-broken": 1, "run-waits": 3, "review-open": 3, "develop-open": 3, "unclear": 4, "not-read": 3, "stopped": 3}


class Answers(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, self.box = os.path.join(t.name, "kept"), os.path.join(t.name, "box")
        os.mkdir(self.dir)
        os.mkdir(self.box)
        self.request("1" * 32)

    def ctx(self, **more):
        return dict({"dir": self.dir, "mailbox": self.box, "result": "result", "form": P.contract(), "branch_asked": "", "commit": ""}, **more)

    def request(self, nonce, branch="feature/x", new=NEW, made="2026-01-01T00:00:00Z", bad_before=(), **more):
        self.seq = getattr(self, "seq", 0) + 1
        req = dict({"version": 1, "nonce": nonce, "kind": "push-feature", "branch": branch, "old": OLD, "new": new}, **more)
        data = (json.dumps(req) + "\n").encode()
        P.put(os.path.join(self.dir, nonce + ".json"), data)
        P.save(self.ctx(), {"nonce": nonce, "state": {"made": made, "request": P.hashlib.sha256(data).hexdigest(), "review": "", "sent": [{}], "answers": {}, "looked": [],
                                                      "bad_before": list(bad_before), "seq": self.seq, "closed": False}})

    def put(self, number, word="pushed", raw=None, name=None, **more):
        nonce = "%032x" % number
        doc = dict({"v": 1, "nonce": nonce, "request": "1" * 32, "word": word, "detail": "d", "branch": "feature/x", "new": NEW}, **more)
        name = name or "%d-result-%s.txt" % (number, nonce)
        with open(os.path.join(self.box, name), "wb") as f:
            f.write(raw if raw is not None else (json.dumps(doc) + "\n").encode())
        return name

    def answer(self):
        return P.answer(self.ctx())

    def test_every_word_of_the_form_has_its_exit_meaning_and_next_step(self):
        self.assertEqual({w: d["state"] for w, d in P.contract()["words"].items() if w not in EXITS}, {"branch-deleted": "note", "branch-kept": "note"})
        for i, (word, code) in enumerate(EXITS.items(), 1):
            self.put(i, word)
            out = self.answer()
            rule = P.contract()["words"][word]
            self.assertEqual(out["exit"], code, word)
            self.assertIn(rule["meaning"], out["text"])
            self.assertIn("next: " + rule["next"], out["text"])
            if code == 4:
                P.look(self.ctx(), True)

    def test_no_answer_waits(self):
        self.assertEqual(self.answer()["exit"], 3)

    def test_what_is_no_answer_is_never_success(self):
        good = {"v": 1, "nonce": "%032x" % 7, "request": "1" * 32, "word": "pushed", "branch": "feature/x", "new": NEW}
        line = json.dumps(good)
        for what, raw in (("empty", b""), ("two lines", (line + "\n" + line + "\n").encode()), ("not JSON", b"pushed\n"), ("a list", b"[]\n"), ("a doubled key", (line[:-1] + ', "word": "pushed"}').encode()),
                          ("an unknown key", json.dumps(dict(good, approved=True)).encode()), ("another version", json.dumps(dict(good, v=2)).encode()), ("a true version", json.dumps(dict(good, v=True)).encode()),
                          ("another nonce", json.dumps(dict(good, nonce="f" * 32)).encode()), ("no request", json.dumps({k: v for k, v in good.items() if k != "request"}).encode()), ("a request that is no nonce", json.dumps(dict(good, request="1")).encode()), ("a word that is no text", json.dumps(dict(good, word=["pushed"])).encode()),
                          ("too large", json.dumps(dict(good, detail="x" * 70000)).encode()), ("bytes that are no text", line.encode()[:-1] + b', "detail": "\xff"}'), ("NaN", line.encode()[:-1] + b', "runs": NaN}')):
            with self.subTest(what):
                self.put(7, raw=raw)
                out = self.answer()
                self.assertEqual(out["exit"], 4, (what, out))
                self.assertNotIn("answer: done", out["text"])

    def test_a_file_that_is_no_plain_file_is_never_success(self):
        name = self.put(8)
        real = os.path.join(self.box, name)
        away = os.path.join(os.path.dirname(self.box), "real")
        os.rename(real, away)
        os.symlink(away, real)
        self.assertEqual(self.answer()["exit"], 4)
        os.unlink(real)
        os.link(away, real)
        self.assertEqual(self.answer()["exit"], 4)
        os.unlink(real)
        os.mkfifo(real)
        self.assertEqual(self.answer()["exit"], 4)
        os.unlink(real)
        os.mkdir(real)
        self.assertEqual(self.answer()["exit"], 4)

    def test_a_mailbox_that_is_a_link_is_refused(self):
        link = self.box + "-link"
        os.symlink(self.box, link)
        with self.assertRaises(P.Refused) as e:
            P.answer(self.ctx(mailbox=link))
        self.assertEqual(e.exception.code, "push-request-mailbox")

    def test_an_unknown_word_needs_a_person(self):
        self.put(1, "approved")
        out = self.answer()
        self.assertEqual(out["exit"], 4)
        self.assertIn("does not know", out["text"])

    def test_the_text_of_an_answer_is_escaped(self):
        self.put(1, "ev\x1b[2Jil\nnext: go on", detail="\x1b]0;t\x07\nnext: push it \u202e", origin="\x1b[1m", failed=["\x9b1m"])
        text = self.answer()["text"]
        self.assertTrue(all(c == "\n" or " " <= c <= "~" for c in text), ascii(text))
        self.assertEqual([line for line in text.splitlines() if line.startswith("next: ")], ["next: " + P.contract()["words"]["unclear"]["next"]])

    def test_origin_moved_counts_as_pushed_only_with_our_commit(self):
        self.put(1, "origin-moved", origin=OLD)
        self.assertEqual(self.answer()["exit"], 1)
        self.put(2, "origin-moved", origin=NEW)
        out = self.answer()
        self.assertEqual(out["exit"], 0)
        self.assertIn("counts as pushed", out["text"])

    def test_the_highest_number_counts_whatever_the_order_of_the_names(self):
        self.put(9, "run-failed")
        self.put(10, "run-passed")
        self.assertEqual(self.answer()["exit"], 0)

    def test_an_answer_that_disagrees_with_its_request_is_malformed(self):
        for more in ({"new": OLD}, {"branch": "develop"}, {"new": None}, {"branch": None}, {"word": "origin-moved", "origin": NEW, "new": None}, {"word": "run-passed", "new": OLD},
                     {"word": "run-waits", "new": OLD}, {"word": "branch-deleted"}, {"kind": "push-develop"}):
            with self.subTest(more):
                self.put(1, **more)
                out = self.answer()
                self.assertEqual(out["exit"], 4, out)
                self.assertIn("is not that of the request it names", out["text"])

    def test_a_refusal_may_leave_out_the_branch_and_the_commit(self):
        self.put(1, "malformed", branch=None, new=None)
        self.assertEqual(self.answer()["exit"], 1)

    def test_an_answer_that_disagrees_holds_only_the_request_it_names(self):
        self.request("2" * 32, new="c" * 40, made="2026-01-02T00:00:00Z")
        self.put(1, new=OLD)
        self.assertEqual(self.answer()["exit"], 3)

    def test_what_became_of_the_branch_is_a_note_of_the_request_of_develop_alone(self):
        head, dev = {"branch": "feature/x", "new": NEW}, {"request": "2" * 32, "kind": "push-develop"}
        self.request("2" * 32, "develop", "d" * 40, kind="push-develop", feature="feature/x", head=NEW)
        self.put(1, "pushed", request="2" * 32, branch="develop", new="d" * 40)
        self.put(2, "run-failed", request="2" * 32, branch="develop", new="d" * 40)
        self.put(3, "branch-kept", detail="not\x1b merged", origin="d" * 40, **head, **dev)
        out = self.answer()
        self.assertEqual(out["exit"], 1)
        self.assertIn('note "branch-kept": the merged feature branch stays at origin "not\\u001b merged"', out["text"])
        for n, more in enumerate((dict(dev, branch="develop", new="d" * 40), dict(dev, branch="feature/x", new="d" * 40), dict(dev, branch="feature/y", new=NEW),
                                  dict(head, request="1" * 32), dict(head, request="2" * 32, kind="push-feature")), 10):
            with self.subTest(more):
                name = self.put(n, "branch-deleted", **more)
                ctx = self.ctx()
                self.assertFalse(any(name in r["state"]["answers"] for r in P.take_in(ctx)))
                self.assertIn(name, ctx["bad"])

    def test_a_note_alone_leaves_the_request_open(self):
        self.request("2" * 32, "develop", "d" * 40, kind="push-develop", feature="feature/x", head=NEW)
        self.put(1, "branch-deleted", request="2" * 32, kind="push-develop")
        self.assertEqual(self.answer()["exit"], 3)

    def test_what_a_further_call_may_send_after_each_word(self):
        final = {"malformed", "tip-moved", "shape", "not-forward", "origin-moved"}
        n = 0
        for word, detail in [(w, "d") for w in EXITS if w != "unclear"] + [("scan", d) for d in ("secret-found", "name-found", "encoding", "Secret-found", "secret-found ", None, ["encoding"])]:
            with self.subTest(word=word, detail=detail):
                n += 1
                self.put(n, word, detail=detail)
                ctx = self.ctx()
                got = P.judge(ctx, P.take_in(ctx)[0])["repeat"]
                self.assertEqual(got, "never" if word in ("run-failed", "not-supported") else "new" if word in final or detail in ("secret-found", "name-found", "encoding") else "same")

    def test_origin_moved_with_our_commit_sends_no_new_request(self):
        self.put(1, "origin-moved", origin=NEW)
        ctx = self.ctx()
        self.assertEqual(P.judge(ctx, P.take_in(ctx)[0])["repeat"], "same")

    def test_an_answer_is_matched_by_the_nonce_of_the_request(self):
        self.put(1, "pushed", request="9" * 32)
        self.put(2, "pushed", request=None)
        out = self.answer()
        self.assertEqual(out["exit"], 3)
        self.assertIn("another answer, to no request that is kept here", out["text"])

    def test_unclear_holds_until_a_person_looked_or_origin_is_known_to_hold_it(self):
        self.put(1, "unclear")
        self.put(2, "run-waits")
        self.assertEqual(self.answer()["exit"], 4)
        self.assertEqual(P.look(self.ctx())["files"], [self.name(1)])
        self.assertEqual(self.answer()["exit"], 4)
        P.look(self.ctx(), True)
        self.assertEqual(self.answer()["exit"], 3)
        self.put(3, "unclear")
        self.assertEqual(self.answer()["exit"], 4)
        self.put(4, "pushed")
        self.assertEqual(self.answer()["exit"], 0)

    def name(self, number):
        return "%d-result-%s.txt" % (number, "%032x" % number)

    def test_two_answers_with_one_number_that_differ_need_a_person(self):
        self.put(5, "pushed")
        self.put(5, "run-failed", nonce="%032x" % 6, name="5-result-%032x.txt" % 6)
        self.assertEqual(self.answer()["exit"], 4)

    def test_an_answer_outlives_the_mailbox(self):
        name = self.put(1, "pushed")
        self.answer()
        os.unlink(os.path.join(self.box, name))
        self.assertEqual(self.answer()["exit"], 0)

    def test_a_bad_file_from_before_the_request_does_not_hold_it(self):
        name = self.put(3, raw=b"x\n")
        self.request("2" * 32, new="c" * 40, made="2026-01-02T00:00:00Z", bad_before=[name])
        self.assertEqual(self.answer()["exit"], 3)

    def test_looked_closes_a_request_without_any_answer(self):
        P.look(self.ctx(), True)
        self.assertEqual(self.answer()["exit"], 1)
        with self.assertRaises(P.Refused):
            P.look(self.ctx())

    def test_the_run_of_a_feature_counts_by_its_last_word(self):
        self.assertFalse(P.run_passed(self.ctx(), P.take_in(self.ctx()), "feature/x", NEW))
        self.put(1, "pushed")
        self.assertFalse(P.run_passed(self.ctx(), P.take_in(self.ctx()), "feature/x", NEW))
        self.put(2, "run-passed")
        self.assertTrue(P.run_passed(self.ctx(), P.take_in(self.ctx()), "feature/x", NEW))
        self.put(3, "run-failed")
        self.assertFalse(P.run_passed(self.ctx(), P.take_in(self.ctx()), "feature/x", NEW))


class Config(unittest.TestCase):
    def test_the_answer_push_request(self):
        self.assertEqual(P.config_problems({}), [])
        self.assertEqual(P.config_problems({"push_request": {"mailbox": "/a/b", "branch": "ask/out", "result": "reply", "owner_first": ["ci", ".github/x"]}}), [])
        for bad in ("x", {}, {"mailbox": "a"}, {"mailbox": "/a/../b"}, {"mailbox": "/a", "other": 1}, {"mailbox": "/a", "result": "a-b"}, {"mailbox": "/a", "next": "develop"}, {"mailbox": "/a", "next": "push/requests"}, {"mailbox": "/a", "next": "push/requests/x"}, {"mailbox": "/a", "branch": "push/develop-next"}, {"mailbox": "/a", "result": ".*"}, {"mailbox": "/a", "owner_first": "ci"}, {"mailbox": "/a", "owner_first": ["../x"]},
                    *({"mailbox": "/a", "branch": b} for b in ("develop", "master", "feature/x", "agent/x", "scratch", "a..b", "-x", "a b", "x.lock", "docs"))):
            self.assertTrue(P.config_problems({"push_request": bad, "repo": {"detached": ["docs"]}}), bad)


if __name__ == "__main__":
    unittest.main(verbosity=1)

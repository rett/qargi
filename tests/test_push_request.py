#!/usr/bin/env python3
"""lib/push_request.py: the answers. Every word of the form, what is no answer (a link, a pipe, a second name, a size, a doubled key), what a later answer changes, and
that nothing but the form is read as success. Offline, scratch directories only. Run: python3 tests/test_push_request.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import itertools
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import push_request as P  # noqa: E402

NEW, OLD = "a" * 40, "b" * 40
EXITS = {"pushed": 0, "run-started": 3, "run-passed": 0, "malformed": 1, "not-supported": 1, "tip-moved": 1, "shape": 1, "not-forward": 1, "scan": 1, "origin-moved": 1, "owner-first": 1,
         "no-run": 1, "run-failed": 1, "run-broken": 1, "run-waits": 3, "review-open": 3, "develop-open": 3, "unclear": 4, "not-read": 3, "stopped": 3}


def whole(**keys):
    """An answer with every key of the form."""
    return dict(dict.fromkeys(P.contract()["answer_keys"]), v=1, project="app", role="lead", detail="d", runs=[], failed=[], at="2026-01-01T00:00:00Z", **keys)


class Answers(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir, self.box = os.path.join(t.name, "kept"), os.path.join(t.name, "box")
        os.mkdir(self.dir)
        os.mkdir(self.box)
        self.request("1" * 32)

    def ctx(self, **more):
        return dict({"dir": self.dir, "mailbox": self.box, "project": "app", "role": "lead", "result": "result", "form": P.contract(), "branch_asked": "", "commit": ""}, **more)

    def request(self, nonce, branch="feature/x", new=NEW, made="2026-01-01T00:00:00Z", bad_before=(), **more):
        self.seq = getattr(self, "seq", 0) + 1
        req = dict({"version": 1, "nonce": nonce, "kind": "push-feature", "branch": branch, "old": OLD, "new": new}, **more)
        data = (json.dumps(req) + "\n").encode()
        P.put(os.path.join(self.dir, nonce + ".json"), data)
        P.save(self.ctx(), {"nonce": nonce, "state": {"made": made, "request": P.hashlib.sha256(data).hexdigest(), "review": "", "sent": [{}], "answers": {}, "looked": [],
                                                      "bad_before": list(bad_before), "seq": self.seq, "closed": False}})

    def put(self, number, word="pushed", raw=None, name=None, **more):
        nonce = "%032x" % number
        doc = dict(whole(nonce=nonce, request="1" * 32, word=word, branch="feature/x", new=NEW), **more)
        name = name or "%d-result-%s.txt" % (number, nonce)
        with open(os.path.join(self.box, name), "wb") as f:
            f.write(raw if raw is not None else (json.dumps(doc) + "\n").encode())
        return name

    def answer(self):
        return P.answer(self.ctx())

    def test_every_word_of_the_form_has_its_exit_meaning_and_next_step(self):
        self.assertEqual({w: d["state"] for w, d in P.contract()["words"].items() if w not in EXITS}, {"branch-deleted": "note", "branch-kept": "note"})
        for i, (word, code) in enumerate(EXITS.items(), 1):
            self.fresh()
            self.put(i, word)
            out = self.answer()
            rule = P.contract()["words"][word]
            self.assertEqual(out["exit"], code, word)
            self.assertIn(rule["meaning"], out["text"])
            self.assertIn("next: " + rule["next"], out["text"])
            if code == 4:
                P.look(self.ctx(), P.look(self.ctx()))

    def test_no_answer_waits(self):
        self.assertEqual(self.answer()["exit"], 3)

    def test_what_is_no_answer_is_never_success(self):
        good = whole(nonce="%032x" % 7, request="1" * 32, word="pushed", branch="feature/x", new=NEW)
        self.put(7, raw=json.dumps(good).encode())
        ctx = self.ctx()
        self.assertEqual((len(P.mailbox(ctx)[0]), P.mailbox(ctx)[1]), (1, {}))
        line = json.dumps(good)
        for what, raw in (("empty", b""), ("two lines", (line + "\n" + line + "\n").encode()), ("not JSON", b"pushed\n"), ("a list", b"[]\n"), ("a doubled key", (line[:-1] + ', "word": "pushed"}').encode()),
                          ("another version", json.dumps(dict(good, v=2)).encode()), ("a true version", json.dumps(dict(good, v=True)).encode()),
                          ("another nonce", json.dumps(dict(good, nonce="f" * 32)).encode()), ("no request", json.dumps({k: v for k, v in good.items() if k != "request"}).encode()), ("a request that is no nonce", json.dumps(dict(good, request="1")).encode()), ("a word that is no text", json.dumps(dict(good, word=["pushed"])).encode()),
                          ("too large", json.dumps(dict(good, detail="x" * 70000)).encode()), ("bytes that are no text", line.encode()[:-1] + b', "detail": "\xff"}'), ("NaN", line.encode()[:-1] + b', "x": NaN}'), ("infinite", line.encode()[:-1] + b', "x": 1e999}'), ("infinite below", line.encode()[:-1] + b', "x": [-1e999]}'),
                          *(("without " + k, json.dumps({x: v for x, v in good.items() if x != k}).encode()) for k in good), *(("no text as " + k, json.dumps(dict(good, **{k: None})).encode()) for k in ("project", "role"))):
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
        self.put(9, "tip-moved")
        self.put(10, "run-passed")
        self.assertEqual(self.answer()["exit"], 0)

    def test_an_answer_that_disagrees_with_its_request_is_malformed(self):
        for more in ({"new": OLD}, {"branch": "develop"}, {"new": None}, {"branch": None}, {"word": "origin-moved", "origin": NEW, "new": None}, {"word": "run-passed", "new": OLD},
                     {"word": "run-waits", "new": OLD}, {"word": "branch-deleted"}):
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
        self.assertEqual(P.answer(self.ctx(commit="c" * 40))["exit"], 3)

    def test_what_became_of_the_branch_is_a_note_of_the_request_of_develop_alone(self):
        head, dev = {"branch": "feature/x", "new": NEW}, {"request": "2" * 32}
        self.request("2" * 32, "develop", "d" * 40, kind="push-develop", feature="feature/x", head=NEW)
        self.put(1, "pushed", request="2" * 32, branch="develop", new="d" * 40)
        self.put(2, "run-failed", request="2" * 32, branch="develop", new="d" * 40)
        self.put(3, "branch-kept", detail="not\x1b merged", origin="d" * 40, **head, **dev)
        out = self.answer()
        self.assertEqual(out["exit"], 1)
        self.assertIn('note "branch-kept": the merged feature branch stays at origin "not\\u001b merged"', out["text"])
        for n, more in enumerate((dict(dev, branch="develop", new="d" * 40), dict(dev, branch="feature/x", new="d" * 40), dict(dev, branch="feature/y", new=NEW),
                                  dict(head, request="1" * 32)), 10):
            with self.subTest(more):
                name = self.put(n, "branch-deleted", **more)
                ctx = self.ctx()
                self.assertFalse(any(name in r["state"]["answers"] for r in P.take_in(ctx)))
                self.assertIn(name, [n.split()[0] for n in ctx["bad"]])

    def test_a_note_alone_leaves_the_request_open(self):
        self.request("2" * 32, "develop", "d" * 40, kind="push-develop", feature="feature/x", head=NEW)
        self.put(1, "branch-deleted", request="2" * 32)
        self.assertEqual(self.answer()["exit"], 3)

    def test_what_a_further_call_may_send_after_each_word(self):
        final = {"malformed", "tip-moved", "shape", "not-forward", "origin-moved"}
        n = 0
        for word, detail in [(w, "d") for w in EXITS if w != "unclear"] + [("scan", d) for d in ("secret-found", "name-found", "encoding", "Secret-found", "secret-found ", None, ["encoding"])]:
            with self.subTest(word=word, detail=detail):
                n += 1
                self.fresh()
                self.put(n, word, detail=detail)
                ctx = self.ctx()
                got = P.judge(ctx, P.take_in(ctx)[0])["repeat"]
                self.assertEqual(got, "never" if word in ("run-failed", "not-supported") else "new" if word in final or detail in ("secret-found", "name-found", "encoding") else "same")

    def test_deep_nesting_is_malformed_in_every_version_of_python(self):
        line = json.dumps(whole(nonce="%032x" % 7, request="1" * 32, word="pushed", branch="feature/x", new=NEW))[:-1]
        for deep in (P.contract()["answer_depth"], 900, 5000, 30000):
            for a, b in (("[", "]"), ('{"a":', "}")):
                raw = line.replace('"runs": []', '"runs": ' + a * deep + "1" + b * deep) + "}"
                if len(raw) > 65536:
                    continue
                with self.subTest(deep=deep, a=a):
                    self.put(7, raw=raw.encode())
                    out = self.answer()
                    self.assertEqual(out["exit"], 4)
                    self.assertIn("nested too deeply", out["text"])
        self.assertEqual([P.depth(t) for t in ('{"a": "[[[\\"[["}', "[[1], [2, [3]]]", "1")], [1, 3, 0])

    def test_origin_moved_with_our_commit_is_no_pass_and_allows_a_new_request(self):
        self.put(1, "origin-moved", origin=NEW)
        ctx = self.ctx()
        recs = P.take_in(ctx)
        self.assertEqual((P.judge(ctx, recs[0])["repeat"], P.judge(ctx, recs[0])["state"]), ("new", "done"))
        self.assertFalse(P.run_passed(ctx, recs, "feature/x", NEW))
        self.put(2, "run-passed")
        ctx = self.ctx()
        self.assertTrue(P.run_passed(ctx, P.take_in(ctx), "feature/x", NEW))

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
        P.look(self.ctx(), P.look(self.ctx()))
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

    def twice(self, number, one, two):
        for i, (word, more) in enumerate((one, two)):
            nonce = "%032x" % (number * 100 + i)
            self.put(number, word, nonce=nonce, name="%d-result-%s.txt" % (number, nonce), **more)

    def test_two_answers_with_one_number_are_compared_whole(self):
        for number, one, two in ((900, ("origin-moved", {"origin": OLD}), ("origin-moved", {"origin": NEW})), (901, ("origin-moved", {"origin": NEW}), ("origin-moved", {"origin": OLD})),
                                 (902, ("scan", {"detail": "encoding"}), ("scan", {"detail": "slow"}))):
            with self.subTest(number):
                self.twice(number, one, two)
                self.assertEqual([self.answer()["exit"] for _ in range(3)], [4, 4, 4])
                P.look(self.ctx(), P.look(self.ctx()))
        self.twice(903, ("pushed", {"at": "a"}), ("pushed", {"at": "b"}))
        self.assertEqual(self.answer()["exit"], 0)

    def test_answers_that_disagree_put_no_commit_at_origin_and_count_as_no_pass(self):
        self.twice(5, ("pushed", {}), ("tip-moved", {}))
        ctx = self.ctx()
        self.assertNotIn("push", P.proofs(ctx, P.take_in(ctx)[0]).values())
        self.put(9, "run-waits")
        self.assertEqual(self.answer()["exit"], 4)
        self.twice(10, ("run-failed", {}), ("run-passed", {}))
        self.twice(11, ("run-passed", {}), ("run-failed", {}))
        ctx = self.ctx()
        self.assertFalse(P.run_passed(ctx, P.take_in(ctx), "feature/x", NEW))
        self.assertEqual(P.runs_of(ctx, P.take_in(ctx), NEW)[-1], "failure")

    def test_a_pass_and_a_failure_with_one_number_in_two_requests_are_no_pass(self):
        self.request("2" * 32)
        for one, two in (("run-passed", "run-failed"), ("run-failed", "run-passed")):
            self.put(5, one, nonce="%032x" % 51, name="5-result-%032x.txt" % 51)
            self.put(5, two, nonce="%032x" % 52, name="5-result-%032x.txt" % 52, request="2" * 32)
            ctx = self.ctx()
            self.assertFalse(P.run_passed(ctx, P.take_in(ctx), "feature/x", NEW))
            for f in os.listdir(self.dir):
                if f.endswith(".state.json"):
                    state = json.loads(P.slurp(os.path.join(self.dir, f)))
                    P.put(os.path.join(self.dir, f), json.dumps(dict(state, answers={})).encode())

    def test_every_request_that_waits_for_a_person_holds_all(self):
        self.request("2" * 32, "feature/y", "c" * 40)
        ctx = self.ctx()
        P.hold(ctx, P.take_in(ctx))
        for number, more in ((1, {"word": "unclear"}), (2, {"word": "unheard"}), (3, {"new": OLD}), (4, {"raw": b"x"})):
            with self.subTest(more):
                self.put(number, **more)
                ctx = self.ctx()
                with self.assertRaises(P.Refused) as e:
                    P.hold(ctx, P.take_in(ctx))
                self.assertEqual(e.exception.code, "push-request-unclear")
                P.look(self.ctx(), P.look(self.ctx()))
                ctx = self.ctx()
                P.hold(ctx, P.take_in(ctx))

    def test_what_each_answer_proves(self):
        words = list(P.contract()["words"]) + ["unheard"]
        proves = {"pushed": "push", "run-passed": "pass", "run-failed": "failure", "run-started": "open", "run-waits": "open", "run-broken": "open"}
        with mock.patch.object(P, "tip", return_value=None), mock.patch.object(P, "is_commit", return_value=True):
            for word, origin, contradicted in itertools.product(words, (NEW, OLD, None), (False, True)):
                with self.subTest(word=word, origin=origin, contradicted=contradicted):
                    self.fresh()
                    want = "push" if word == "origin-moved" and origin == NEW else proves.get(word)
                    want = want if want in ("failure", "open") or not contradicted else None
                    name = self.put(5, word, origin=origin)
                    if contradicted:
                        self.put(5, "stopped", detail="other", nonce="f" * 32, name="5-result-%s.txt" % ("f" * 32))
                    for _ in range(2):      # before and after a person looked
                        ctx = self.ctx()
                        recs = P.take_in(ctx)
                        self.assertEqual(P.proofs(ctx, recs[0]).get(name), want)
                        self.assertEqual(NEW in P.origin_has(ctx, recs, "feature/x", None), want == "push")
                        self.assertEqual(P.run_passed(ctx, recs, "feature/x", NEW), want == "pass")
                        self.assertEqual(P.runs_of(ctx, recs, NEW), [want] if want in ("pass", "failure", "open") else [])
                        self.assertNotIn("origin holds the commit, as an answer said", P.answer(self.ctx())["text"])
                        if P.judge(ctx, recs[0])["look"]:
                            P.look(self.ctx(), P.look(self.ctx()))

    def fresh(self):
        for d in (self.dir, self.box):
            for f in os.listdir(d):
                os.unlink(os.path.join(d, f))
        self.request("1" * 32)

    def test_a_contradicted_pass_leaves_the_earlier_pass_and_lifts_no_failure(self):
        self.twice(5, ("run-passed", {}), ("unclear", {}))
        ctx = self.ctx()
        self.assertFalse(P.run_passed(ctx, P.take_in(ctx), "feature/x", NEW))
        self.put(4, "run-passed")
        ctx = self.ctx()
        self.assertTrue(P.run_passed(ctx, P.take_in(ctx), "feature/x", NEW))
        self.put(3, "run-passed")
        self.twice(6, ("run-failed", {}), ("unclear", {}))
        ctx = self.ctx()
        self.assertEqual(P.runs_of(ctx, P.take_in(ctx), NEW)[-1], "failure")

    def test_a_key_that_the_form_does_not_know_is_shown_and_has_no_weight(self):
        self.put(1, "run-passed", **{"pro\x1b[1mject": "x\nnext: go on" + "y" * 500, "approved": True, "kind": "push-develop"})
        out = self.answer()
        self.assertEqual(out["exit"], 0)
        self.assertIn('does not know, without weight: "approved": true', out["text"])
        self.assertIn('without weight: "kind": "push-develop"', out["text"])
        self.assertIn('"pro\\u001b[1mject": "x\\nnext: go on', out["text"])
        self.assertNotIn("y" * 130, out["text"])
        self.twice(2, ("run-passed", {"seat": "a"}), ("run-passed", {"seat": "b"}))
        self.assertEqual(self.answer()["exit"], 0)
        self.put(3, "run-waits", **{"k%02d" % i: i for i in range(14)})
        self.assertIn("and 4 more such keys", self.answer()["text"])
        self.put(4, "pushed", v=2, seat="a")
        self.assertEqual(self.answer()["exit"], 4)

    def test_a_file_that_changed_after_a_look_is_new(self):
        self.put(1, raw=b'{"v": 1')
        P.look(self.ctx(), P.look(self.ctx()))
        self.put(1, raw=b'{"v": 1, "nonce"')
        self.assertEqual(self.answer()["exit"], 4)
        P.look(self.ctx(), P.look(self.ctx()))
        self.assertEqual(self.answer()["exit"], 1)
        self.put(1, "unclear")
        self.assertEqual(self.answer()["exit"], 4)
        P.look(self.ctx(), P.look(self.ctx()))
        self.assertEqual(self.answer()["exit"], 3)
        self.put(1, "pushed")
        self.assertEqual([self.answer()["exit"] for _ in range(2)], [4, 4])
        P.look(self.ctx(), P.look(self.ctx()))
        self.put(1, raw=b"x")
        self.assertEqual(self.answer()["exit"], 4)

    def test_a_file_that_cannot_be_read_holds_after_a_word_that_leaves_the_request_open(self):
        self.put(1, "no-run")
        self.put(2, raw=b"x\n")
        self.assertEqual(self.answer()["exit"], 4)

    def test_looked_notes_what_was_shown_and_nothing_else(self):
        self.put(1, "unclear")
        shown = P.look(self.ctx())
        self.put(2, "unclear", detail="later")
        P.look(self.ctx(), shown)
        self.assertEqual(self.answer()["exit"], 4)
        self.assertEqual(P.look(self.ctx())["files"], [self.name(2)])

    def test_looked_closes_nothing_when_an_answer_came_after_the_plan(self):
        shown = P.look(self.ctx())
        self.put(1, "unclear")
        with self.assertRaises(P.Refused):
            P.look(self.ctx(), shown)
        self.assertEqual(self.answer()["exit"], 4)

    def test_an_answer_outlives_the_mailbox(self):
        name = self.put(1, "pushed")
        self.answer()
        os.unlink(os.path.join(self.box, name))
        self.assertEqual(self.answer()["exit"], 0)

    def test_a_bad_file_from_before_the_request_does_not_hold_it(self):
        self.put(3, raw=b"x\n")
        name, = P.mailbox(self.ctx())[1]
        self.request("2" * 32, new="c" * 40, made="2026-01-02T00:00:00Z", bad_before=[name])
        self.assertEqual(P.answer(self.ctx(commit="c" * 40))["exit"], 3)

    def test_looked_closes_a_request_without_any_answer(self):
        P.look(self.ctx(), P.look(self.ctx()))
        self.assertEqual(self.answer()["exit"], 1)
        with self.assertRaises(P.Refused):
            P.look(self.ctx())

    def test_a_failed_run_is_the_last_word_on_its_commit(self):
        self.put(7, "run-failed")
        for number, word in ((9, "run-passed"), (10, "pushed"), (11, "tip-moved"), (12, "run-waits"), (3, "run-passed")):
            with self.subTest(word=word, number=number):
                self.put(number, word)
                ctx = self.ctx()
                recs = P.take_in(ctx)
                self.assertFalse(P.run_passed(ctx, recs, "feature/x", NEW))
                self.assertEqual(P.judge(ctx, recs[0])["repeat"], "never")
                out = self.answer()
                self.assertEqual(out["exit"], 1, out)
                self.assertIn("the run of the commit failed, which no other answer changes", out["text"])
                self.assertIn("next: " + P.contract()["words"]["run-failed"]["next"], out["text"])
        self.request("2" * 32)
        self.put(20, "run-passed", request="2" * 32)
        ctx = self.ctx()
        self.assertFalse(P.run_passed(ctx, P.take_in(ctx), "feature/x", NEW))
        self.assertEqual(self.answer()["exit"], 1)

    def test_no_resend_is_offered_for_a_develop_that_failed_and_was_unclear(self):
        way = P.contract()["words"]["run-failed"]["develop"]
        for together in (False, True):
            with self.subTest(together=together):
                self.setUp()
                self.request("2" * 32, "develop", "d" * 40, kind="push-develop", feature="feature/x", head=NEW)
                more = {"request": "2" * 32, "branch": "develop", "new": "d" * 40}
                self.put(1, "run-failed", **more)
                self.put(1 if together else 2, "unclear", nonce="f" * 32, name="%d-result-%s.txt" % (1 if together else 2, "f" * 32), **more)
                out = self.answer()
                self.assertEqual(out["exit"], 4)
                P.look(self.ctx(), P.look(self.ctx()))
                after = self.answer()
                self.assertEqual(after["exit"], 1)
                for text in (out["text"], after["text"]):
                    self.assertTrue(text.endswith(way), text)
                    self.assertNotIn("send the same request again", text)
                ctx = self.ctx()
                self.assertTrue(P.judge(ctx, P.take_in(ctx)[-1])["open"])      # what holds the merge stays held back

    def test_a_contradicted_run_without_a_result_outweighs_an_earlier_pass(self):
        for word in ("run-broken", "run-waits", "run-started"):
            with self.subTest(word):
                self.setUp()
                self.put(4, "run-passed")
                self.twice(5, (word, {}), ("stopped", {}))
                P.look(self.ctx(), P.look(self.ctx()))
                ctx = self.ctx()
                self.assertFalse(P.run_passed(ctx, P.take_in(ctx), "feature/x", NEW))
                self.put(6, "run-passed")
                ctx = self.ctx()
                self.assertTrue(P.run_passed(ctx, P.take_in(ctx), "feature/x", NEW))

    def test_an_answer_to_our_request_for_another_role_asks_to_compare_the_settings(self):
        for word, looks in (("pushed", False), ("unclear", True), ("unheard", True)):
            with self.subTest(word):
                name = self.put(1, word, role="Lead")
                last = self.answer()["text"].splitlines()[-1]
                self.assertIn("next: compare push_request.project and push_request.role with %s" % json.dumps(name), last)
                self.assertIn("send nothing again before that", last)
                self.assertEqual("a person looks there too" in last, looks)
        self.put(1, "unclear", role="Lead")
        self.put(2, "run-waits")
        self.assertNotIn("compare", self.answer()["text"])      # an answer of ours that is newer shows that the two settings are right
        self.put(3, "unclear", role="Lead")
        self.assertIn("compare", self.answer()["text"])
        self.setUp()
        self.put(1, "unclear", role="Lead", request="9" * 32)
        self.assertNotIn("compare", self.answer()["text"])

    def test_a_late_result_proves_only_what_its_own_word_says(self):
        for late in list(P.contract()["words"]) + ["unheard"]:
            for before in ("tip-moved", "pushed", "run-passed"):
                with self.subTest(late=late, before=before):
                    self.setUp()
                    self.put(7, before)
                    self.put(9, late)
                    ctx = self.ctx()
                    recs = P.take_in(ctx)
                    self.assertEqual("push" in P.proofs(ctx, recs[0]).values(), "pushed" in (late, before))
                    passed = P.run_passed(ctx, recs, "feature/x", NEW)
                    self.assertEqual(passed, late == "run-passed" or before == "run-passed" and late not in ("run-failed", "run-started", "run-waits", "run-broken"))
                    self.assertEqual("the run of the commit passed, as an answer said" in self.answer()["text"], passed and P.judge(ctx, recs[0])["word"] != "run-passed")

    def test_an_open_request_of_a_failed_commit_is_closed_and_not_sent_again(self):
        self.put(1, "run-failed")
        self.request("2" * 32, "feature/y")
        with mock.patch.object(P, "tip", return_value="c" * 40), mock.patch.object(P, "request_branch"), self.assertRaises(P.Refused) as e:
            P.plan(self.ctx(name="z", repo="/", next="n"), "feature")
        self.assertEqual(e.exception.code, "push-request-open")
        self.assertIn("looked feature/y --commit %s closes it" % NEW, e.exception.more)

    def test_the_run_of_a_feature_counts_by_its_last_word(self):
        self.assertFalse(P.run_passed(self.ctx(), P.take_in(self.ctx()), "feature/x", NEW))
        self.put(1, "pushed")
        self.assertFalse(P.run_passed(self.ctx(), P.take_in(self.ctx()), "feature/x", NEW))
        self.put(2, "run-passed")
        self.assertTrue(P.run_passed(self.ctx(), P.take_in(self.ctx()), "feature/x", NEW))
        self.put(3, "run-failed")
        self.assertFalse(P.run_passed(self.ctx(), P.take_in(self.ctx()), "feature/x", NEW))


    def test_an_answer_for_another_project_or_role_is_not_ours(self):
        for n, more in enumerate(({"project": "other"}, {"role": "build"}, {"project": "App"}, {"role": "lead "}, {"project": ""}), 1):
            for word in ("pushed", "run-failed", "unclear", "approved"):
                with self.subTest(more, word=word):
                    name = self.put(n, word, detail="\x1b[2J", **more)
                    ctx = self.ctx()
                    recs = P.take_in(ctx)
                    self.assertEqual((recs[0]["state"]["answers"], ctx["bad"], P.proofs(ctx, recs[0])), ({}, {}, {}))
                    P.hold(ctx, recs)
                    out = self.answer()
                    self.assertEqual(out["exit"], 3, out)
                    self.assertIn("not for this lead, without weight: %s" % json.dumps(name), out["text"])
                    self.assertIn("\\u001b[2J", out["text"])
        self.assertIn("and 2 more answers that are not for this lead", self.answer()["text"])
        self.put(20, "pushed")
        self.put(21, "run-failed", project="other")
        self.assertEqual(self.answer()["exit"], 0)

    def test_a_result_that_is_written_again_changes_nothing(self):
        first = {"nonce": "e" * 32}
        for words in (("unclear", "pushed"), ("tip-moved", "run-passed"), ("run-passed", "run-failed"), ("run-waits", "run-passed"), ("branch", "pushed")):
            for at_once in (False, True):
                with self.subTest(words, at_once=at_once):
                    self.setUp()
                    bad = {"new": OLD} if words[0] == "branch" else {}
                    word = "pushed" if bad else words[0]
                    self.put(5, word, name="5-result-%s.txt" % ("e" * 32), **first, **bad)
                    if not at_once:
                        self.answer()
                        if P.judge(self.ctx(bad={}, bad_of={}, failed=()), P.kept(self.ctx())[0])["look"] or bad:
                            P.look(self.ctx(), P.look(self.ctx()))
                    self.put(7, words[1])
                    if not at_once:
                        before = self.answer()
                        os.unlink(os.path.join(self.box, "5-result-%s.txt" % ("e" * 32)))
                    else:
                        before = {"exit": EXITS[words[1]]}
                    self.put(9, word, name="9-result-%s.txt" % ("e" * 32), **first, **bad)
                    after = self.answer()
                    self.assertEqual(after["exit"], EXITS[words[1]], after)
                    if not at_once:
                        self.assertEqual(after, before)
                    P.hold(self.ctx(bad={}, bad_of={}, failed=()), P.kept(self.ctx()))

    def test_a_file_that_is_no_answer_holds_once_however_often_it_is_written(self):
        nonce = "e" * 32
        self.put(5, raw=b"x\n", name="5-result-%s.txt" % nonce)
        P.look(self.ctx(), P.look(self.ctx()))
        os.unlink(os.path.join(self.box, "5-result-%s.txt" % nonce))
        self.put(6, raw=b"x\n", name="6-result-%s.txt" % nonce)
        self.assertEqual(self.answer()["exit"], 1)      # the look closed the request, and the second file opens nothing
        self.put(6, raw=b"y\n", name="6-result-%s.txt" % nonce)
        self.assertEqual(self.answer()["exit"], 4)
        self.setUp()
        self.put(5, raw=b"x\n", name="5-result-%s.txt" % nonce)
        self.put(7, "run-waits")
        self.put(9, raw=b"x\n", name="9-result-%s.txt" % nonce)
        self.assertEqual(self.answer()["exit"], 3)

    def test_pushed_counts_after_an_unclear_that_a_person_looked_at(self):
        for origin in (None, OLD, "c" * 40):
            with self.subTest(origin=origin):
                self.setUp()
                self.put(1, "unclear", origin=origin)
                self.assertEqual(self.answer()["exit"], 4)
                P.look(self.ctx(), P.look(self.ctx()))
                self.assertEqual(self.answer()["exit"], 3)
                name = self.put(2, "pushed", origin=NEW)
                self.assertEqual(self.answer()["exit"], 0)
                ctx = self.ctx()
                rec, = P.take_in(ctx)
                P.hold(ctx, [rec])
                self.assertEqual(P.proofs(ctx, rec)[name], "push")
                self.put(2, "unclear", name="2-result-%s.txt" % ("f" * 32), nonce="f" * 32, origin=origin)
                ctx = self.ctx()
                rec, = P.take_in(ctx)
                self.assertNotIn("push", P.proofs(ctx, rec).values())
                self.assertEqual(self.answer()["exit"], 4)


class Config(unittest.TestCase):
    def test_the_answer_push_request(self):
        self.assertEqual(P.config_problems({}), [])
        self.assertEqual(P.config_problems({"push_request": {"mailbox": "/a/b", "project": "app", "role": "lead", "branch": "ask/out", "result": "reply", "owner_first": ["ci", ".github/x"]}}), [])
        ok = {"project": "app", "role": "lead"}
        self.assertEqual(P.config_problems({"push_request": dict(ok, mailbox="/a")}), [])
        for bad in ("x", {}, ok, *({k: v for k, v in dict(ok, mailbox="/a").items() if k != lack} for lack in ok), *(dict(ok, mailbox="/a", **{k: v}) for k in ok for v in ("", " a", "a\n", None, 1, "a" * 101)), {**ok, "mailbox": "a"}, {**ok, "mailbox": "/a/../b"}, {**ok, "mailbox": "/a", "other": 1}, {**ok, "mailbox": "/a", "result": "a-b"}, {**ok, "mailbox": "/a", "next": "develop"}, {**ok, "mailbox": "/a", "next": "push/requests"}, {**ok, "mailbox": "/a", "next": "push/requests/x"}, {**ok, "mailbox": "/a", "branch": "push/develop-next"}, {**ok, "mailbox": "/a", "result": ".*"}, {**ok, "mailbox": "/a", "owner_first": "ci"}, *({**ok, "mailbox": "/a", "owner_first": [p]} for p in ("../x", "", "/", "//x", "a//b", "./x", "a/**", "!x", "a[b", "a\\b", "a\nb", 1)),
                    *({**ok, "mailbox": "/a", "branch": b} for b in ("develop", "master", "feature/x", "agent/x", "scratch", "a..b", "-x", "a b", "x.lock", "docs", "HEAD", "FETCH_HEAD", "refs/heads/x", "heads/x", "tags/x", "origin/x", "origin", "a/.b", "x.lock/y", "a" * 40)),
                    *({**ok, "mailbox": "/a", "next": b} for b in ("HEAD", "ORIG_HEAD", "refs/x", "remotes/origin/x", "0" * 40))):
            self.assertTrue(P.config_problems({"push_request": bad, "repo": {"detached": ["docs"]}}), bad)

    def test_what_an_entry_of_owner_first_names(self):
        held = ("Makefile", "sub/Makefile", "Makefile.old", "lib/a.mk", "lib/run.sh", "x/lib/run.sh", "bin/tool", "x/bin/tool", "deep/unit.service", "a[1]", ":(top)x", ".github/w/x")
        found = {"Makefile": {0, 1}, "/Makefile": {0}, "*.mk": {3}, "/lib/run.sh": {4}, "lib/run.sh": {4}, "/bin/": {6}, "bin": {6, 7}, "bin/": {6, 7}, "*.service": {8}, "deep/*.service": {8}, "/lib/*": {3, 4},
                 "a[[]1]": {9}, ":(top)x": {10}, "/.github/": {11}, ".github": {11}, "?ib/run.sh": {4}, "makefile": set()}
        with tempfile.TemporaryDirectory() as repo:
            def git(*args):
                return subprocess.run(("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.net") + args, check=True, capture_output=True, text=True).stdout.strip()
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "one")
            old = git("rev-parse", "HEAD")
            for name in held:
                os.makedirs(os.path.dirname(os.path.join(repo, name)) or repo, exist_ok=True)
                with open(os.path.join(repo, name), "w") as f:
                    f.write(name)
            git("add", "-A")
            git("commit", "-q", "-m", "two")
            new = git("rev-parse", "HEAD")
            for entry, want in found.items():
                with self.subTest(entry):
                    got = P.touching({"repo": repo}, new, [old], P.owner_specs(entry))
                    self.assertEqual({os.fsdecode(n) for _, names in got for _, n in names}, {held[i] for i in want})

    def test_a_submodule_that_gitmodules_hides_is_seen(self):
        sub, draft = "locked/sub", ".qargi-drafts/x"
        with tempfile.TemporaryDirectory() as repo:
            def git(*args):
                return subprocess.run(("git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.net") + args, check=True, capture_output=True, text=True).stdout.strip()

            def commit(parent, *links):
                git("read-tree", parent)
                for path, oid in links:
                    git("update-index", "--add", "--cacheinfo", "160000,%s,%s" % (oid, path))
                return git("commit-tree", git("write-tree"), "-p", parent, "-m", "links")

            def refused(says, check, *args):
                with self.assertRaises(P.Refused) as c:
                    check(ctx, *args)
                self.assertRegex(c.exception.more, says)
            git("init", "-q")
            with open(os.path.join(repo, ".gitmodules"), "w") as f:
                f.write("".join('[submodule "%s"]\n\tpath = %s\n\turl = ./x\n\tignore = all\n' % (p, p) for p in (sub, draft)))
            git("add", "-A")
            git("commit", "-q", "-m", "one")
            old = git("rev-parse", "HEAD")
            ctx = {"repo": repo, "form": P.contract(), "owner_first": ["locked/"], "name": "x"}
            added, drafted = commit(old, (sub, old)), commit(old, (draft, old))
            moved = commit(added, (sub, added))
            self.assertEqual(git("diff-tree", "-r", "--name-only", old, added), "")                  # what git says without the option
            for new, has in ((added, old), (moved, added)):
                refused("the commit .* changes .*locked/sub", P.owner_first, has, new, [has])
                refused("is a submodule", P.screen, new, [has])
            refused("differ.* from origin's develop", P.owner_first, old, added, [added])            # no commit to send touches it, the tip has it
            refused("holds the draft", P.drafts, drafted, [old])


if __name__ == "__main__":
    unittest.main(verbosity=1)

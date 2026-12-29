#!/usr/bin/env python3
"""qargi report approvals and the lines `rules` and `no words` of qargi lead status (lib/approvals_report.py), over a made-up audit log: every count against one worked out by
hand, no word of the owner in any output, damaged lines, two projects, an empty log, a finish begun and not completed, a log that is a link, rotated, huge or no file.
Offline. Run: python3 tests/test_approvals_report.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, os.path.join(ROOT, "lib"))
import approvals_report as R  # noqa: E402
import jsonkind as K  # noqa: E402

NOW = int(time.time())
DAY = 86400
MARK = "ZEBRA"                                   # in all words of the owner: it may be in no output
RULE = "by qargi's rule"


def line(ago, verb, detail, approved="", asked="", **more):
    return json.dumps(dict({"ts": R.utc(NOW - ago), "verb": verb, "detail": detail, "asked": asked, "approved": approved, "nested": False}, **more))


def auto(project, name, merge, run):
    return "%s %s merge %s head h1 tree t1 develop-before d1 suite-run %s review 00aa, %s" % (project, name, merge, run, RULE)


def asked(name, merge, unmet, review="none"):
    return auto("alpha", name, merge, "unknown").replace("00aa, " + RULE, "%s, with the owner's words, unmet %s" % (review, unmet))


def suite(ago, project, name, eid, result="pass"):
    return json.dumps({"schema": 1, "kind": "qargi-history-entry", "entry_kind": "suite", "id": eid, "project": project, "time": R.utc(NOW - ago), "verb": "feature verify",
                       "name": name, "branch": "feature/" + name, "result": result})


def NOT_SAID(n):
    return {"unmet": [], "all_met": 0, "no_sign_off": 0, "without_review": 0, "sign_off_unknown": 0, "not_said": n}


GO = MARK + " go ahead"
LOG = [
    line(90 * DAY, "release:push", "alpha 1.0", GO),                                          # before the period, but its words count as used before
    line(20 * DAY, "project:set", "alpha gates (was: x)", MARK + " set the gates"),
    line(20 * DAY - 1, "project:checks-changed", "alpha gates (y)", MARK + " set the gates"),  # the same call: no repeat
    line(9 * DAY, "feature:finish", "alpha one", GO),                                         # repeat 1
    '{"ts":"2026-01-01T00:00:00Z","verb":"feature:fin',                                       # line 5: torn
    line(8 * DAY, "feature:finish", "alpha two", MARK + "  go   ahead"),                      # repeat 2: blanks aside
    line(7 * DAY, "feature:finish", "beta one", GO),                                          # repeat 3
    line(6 * DAY + 60, "feature:finish-begin", auto("alpha", "three", "m3", "00000000000000a3")),
    line(6 * DAY, "feature:finish", auto("alpha", "three", "m3", "00000000000000a3")),
    line(6 * DAY - 5, "feature:finish", auto("alpha", "three", "m3", "00000000000000a3")),    # written again by a finish that was cut off: once
    line(5 * DAY, "feature:finish-begin", auto("alpha", "four", "m4", "00000000000000a4")),   # never completed
    line(4 * DAY, "branch:prune", "alpha 2 local 0 remote"),
    line(3 * DAY - 90, "backlog:done", "beta x moved to y", GO),                                   # repeat, of a verb that needs no words
    line(3 * DAY - 90, "budget", "alpha-build 500", asked=MARK + " raise it"),                     # words of --asked, no project named
    line(2 * DAY, "upgrade", "tag 2 aaa -> bbb, without words: its conditions held; back: git x"),
    line(2 * DAY - 9, "upgrade", "tag 2: git did not move the checkout, it is at main aaa"),
    line(1 * DAY, "upgrade", "tag 3 aaa -> ccc, without words: its conditions held; back: git x"),
    line(1 * DAY, "feature:finish", "x") + line(1 * DAY, "feature:finish", "y"),              # line 18: two in one
    "[1, 2]",                                                                                 # line 19: no object
    '{"ts":"yesterday","verb":"feature:finish","detail":"alpha z"}',                          # line 20: no time
    json.dumps({"ts": R.utc(NOW - 5), "verb": MARK + " words", "detail": "alpha z"}),         # line 21: no verb
]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = tmp.name
        self.state, self.conf = os.path.join(tmp.name, "s"), os.path.join(tmp.name, "c")
        for d in (os.path.join(self.state, "history"), os.path.join(self.conf, "projects")):
            os.makedirs(d)
        self.log = os.path.join(self.state, "audit.log")
        for p in ("alpha", "beta"):
            with open(os.path.join(self.conf, "projects", p + ".json"), "w") as f:
                json.dump({"schema": 1, "project": p, "repo": {"url": "https://example.net/x/" + p, "path": "", "long_lived": ["main"]}}, f)
        self.write([suite(9 * DAY + 7200, "alpha", "one", "00000000000000a1"), suite(9 * DAY + 60, "alpha", "one", "00000000000000b1", "fail"), suite(8 * DAY - 60, "alpha", "two", "00000000000000a2"),
                    suite(6 * DAY + 1800, "alpha", "three", "00000000000000a3"), suite(6 * DAY + 600, "alpha", "three", "00000000000000a5")], "history", "alpha.jsonl")

    def write(self, lines, *where):
        with open(os.path.join(self.state, *(where or ("audit.log",))), "w") as f:
            f.write("".join(x + "\n" for x in lines))

    def qargi(self, *argv, rc=0):
        env = dict(os.environ, QARGI_CONF=self.conf, QARGI_STATE=self.state)
        p = subprocess.run([BIN, *argv], env=env, cwd=self.top, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, rc, p.stdout + p.stderr)
        self.assertNotIn(MARK, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def doc(self, *argv):
        out = self.qargi("report", "approvals", *argv, "--json")
        self.assertEqual(K.validate(K.registry_path(R.KIND), out), [])
        return json.loads(out)


class Report(Case):
    def test_every_count_is_the_one_worked_out_by_hand(self):
        self.write(LOG)
        d = self.doc()
        rows = {(r["verb"], r["project"]): (r["lines"], r["with_words"], r["repeated"], r["without_words"]) for r in d["rows"]}
        self.assertEqual(rows, {
            ("backlog:done", "beta"): (1, 1, 1, 0), ("branch:prune", "alpha"): (1, 0, 0, 1), ("budget", None): (1, 1, 0, 0),
            ("feature:finish", "alpha"): (3, 2, 2, 1), ("feature:finish", "beta"): (1, 1, 1, 0),
            ("project:checks-changed", "alpha"): (1, 1, 0, 0), ("project:set", "alpha"): (1, 1, 0, 0), ("upgrade", None): (2, 0, 0, 2)})
        self.assertEqual((d["days"], d["project"], d["no_project"], d["second_lines"], d["candidates"]), (30, None, 3, 1, []))
        self.assertEqual(d["log"], {"link": False, "lines": 21, "damaged": 5, "damaged_at": [5, 18, 19, 20, 21], "starts": R.utc(NOW - 90 * DAY), "not_read": []})
        # one: 2 h (the later run failed); two: its only pass came after the finish; three: 30 min, from the run its line names and not from the newer one
        self.assertEqual(d["finishes"], [
            {"project": "alpha", "with_words": 2, "without_words": 1, "not_completed": 1, "timed": 2, "median_seconds": 1800, "longest_seconds": 7200, "no_suite_run": 1, "asked": NOT_SAID(2)},
            {"project": "beta", "with_words": 1, "without_words": 0, "not_completed": 0, "timed": 0, "median_seconds": None, "longest_seconds": None, "no_suite_run": 1, "asked": NOT_SAID(1)}])

    def test_why_a_finish_was_asked(self):
        self.write([line(9 * DAY, "feature:finish", "alpha old", GO), line(8 * DAY, "feature:finish", asked("a", "m1", "review,deploy"), GO), line(7 * DAY, "feature:finish", asked("b", "m2", "deploy", "00aa"), GO),
                    line(6 * DAY, "feature:finish", asked("c", "m3", "none", "00aa"), GO), line(6 * DAY - 9, "feature:finish", asked("c", "m3", "none", "00aa"), GO),
                    line(5 * DAY, "feature:finish", asked("d", "m4", "rule"), "")])                    # the end of a line with words and no words: no fact is taken from it
        got = self.doc()["finishes"][0]
        self.assertEqual((got["with_words"], got["without_words"], got["asked"]), (4, 1, {
            "unmet": [{"condition": "deploy", "finishes": 2}, {"condition": "review", "finishes": 1}], "all_met": 1, "no_sign_off": 1, "without_review": 0, "sign_off_unknown": 0, "not_said": 1}))
        out = self.qargi("report", "approvals")
        self.assertIn("\n  asked for: deploy 2, review 1, nothing, every condition held 1; 1 without a sign-off\n  the line of 1 finish with words does not say what it was asked for\n", out)

    def test_a_sign_off_that_is_not_known_is_no_missing_one(self):
        self.write([line(DAY, "feature:finish", asked("a", "m1", "unchecked", "unknown"), GO), line(DAY - 9, "feature:finish", asked("b", "m2", "rule"), GO)])
        got = self.doc()["finishes"][0]["asked"]
        self.assertEqual((got["no_sign_off"], got["sign_off_unknown"], got["not_said"]), (1, 1, 0))
        self.assertIn("; 1 without a sign-off; 1 where the line does not say whether there was one\n", self.qargi("report", "approvals"))

    def test_words_for_a_finish_without_a_review_are_counted_apart(self):
        end = asked("b", "m2", "review").replace("the owner's words,", "the owner's words for a finish without a review,")
        self.write([line(DAY, "feature:finish", asked("a", "m1", "review"), GO), line(DAY - 9, "feature:finish", end, GO), line(DAY - 99, "feature:finish", end.replace("m2", "m3").replace(", with", ", begun with"), "")])
        got = self.doc()["finishes"][0]
        self.assertEqual((got["with_words"], got["asked"]["no_sign_off"], got["asked"]["without_review"], got["asked"]["not_said"]), (3, 3, 2, 0))
        self.assertIn("; 3 without a sign-off (2 on words for exactly that)\n", self.qargi("report", "approvals"))

    def test_a_line_whose_end_and_words_disagree_gives_no_fact(self):
        begun = asked("a", "m1", "rule", "00aa").replace("with the owner's", "begun with the owner's")
        for detail, words, takes in ((auto("alpha", "a", "m1", "r1"), "", True), (auto("alpha", "a", "m1", "r1"), GO, False), (asked("a", "m1", "rule", "00aa"), GO, True),
                                     (asked("a", "m1", "rule", "00aa"), "", False), (begun, "", True), (begun, GO, False)):
            self.assertEqual(R.fact({"detail": detail, "approved": words}, "merge"), "m1" if takes else None, (detail, bool(words)))

    def test_a_finish_has_two_lines_and_counts_once(self):
        other = MARK + " finish it"
        begun = asked("a", "m1", "deploy", "00aa").replace("with the owner's", "begun with the owner's")
        self.write([line(9 * DAY, "feature:finish-begin", asked("a", "m1", "deploy", "00aa"), GO), line(8 * DAY, "feature:finish", begun),            # completed by the plan token alone, a day later
                    line(7 * DAY + 300, "feature:finish-begin", asked("b", "m2", "rule", "00aa"), other), line(7 * DAY, "feature:finish", asked("b", "m2", "rule", "00aa"), other),   # a push of 5 min
                    line(6 * DAY, "feature:finish-begin", asked("c", "m3", "rule", "00aa"), GO), line(5 * DAY, "feature:finish-begin", auto("alpha", "d", "m4", "x"))])
        d = self.doc()
        got = d["finishes"][0]
        self.assertEqual([(r["verb"], r["lines"], r["with_words"], r["repeated"], r["without_words"]) for r in d["rows"]], [("feature:finish", 2, 2, 0, 0)])
        self.assertEqual((got["with_words"], got["without_words"], got["not_completed"]), (2, 0, 2))
        self.assertEqual(got["asked"]["unmet"], [{"condition": "deploy", "finishes": 1}, {"condition": "rule", "finishes": 1}])
        said = self.qargi("lead", "status", "alpha")
        self.assertRegex(said, r"\n  no words .*: 0 finishes; .*; 1 finish begun and not completed \(d\)\n")

    def test_a_dropped_finish_is_no_open_one(self):
        self.write([line(6 * DAY, "feature:finish-begin", asked("c", "m3", "rule", "00aa"), GO), line(5 * DAY, "feature:finish-dropped", "alpha c merge m3 head h1 (origin lacks it)"),
                    line(4 * DAY, "feature:finish-begin", auto("alpha", "d", "m4", "x")), line(3 * DAY, "feature:finish-dropped", "alpha d merge m4 head h1 (given up)")])
        d = self.doc()
        self.assertEqual([r["verb"] for r in d["rows"]], [])
        self.assertEqual([f["not_completed"] for f in d["finishes"]], [0] * len(d["finishes"]))
        self.assertNotIn("begun and not completed", self.qargi("lead", "status", "alpha"))

    def test_the_text_says_the_same(self):
        self.write(LOG)
        out = self.qargi("report", "approvals")
        for want in ("feature finish of alpha: 1 without words, 2 with words; 1 begun and not completed",
                     "at most this long waiting (reviews are in it): median 30 min, longest 2 h 00 min, over 2 finishes",
                     "feature finish of beta: 0 without words, 1 with words", "5 damaged lines of 21 cannot be read and are in no count: line 5, 18, 19, 20, 21.",
                     "1 second line of an upgrade that did not go through: not counted.", "Not measured: how often a question was put"):
            self.assertIn(want, out)
        self.assertRegex(out, r"(?m)^feature:finish +alpha +3 +2 +2 +1$")

    def test_one_project_and_fewer_days(self):
        self.write(LOG)
        d = self.doc("--project", "beta")
        self.assertEqual([(r["verb"], r["project"]) for r in d["rows"]], [("backlog:done", "beta"), ("feature:finish", "beta")])
        self.assertEqual(([f["project"] for f in d["finishes"]], d["no_project"]), (["beta"], 3))
        self.assertIn("3 lines name no project and are not in the table.", self.qargi("report", "approvals", "--project", "beta"))
        self.assertEqual({r["verb"]: r["lines"] for r in self.doc("--days", "3")["rows"]}, {"backlog:done": 1, "budget": 1, "upgrade": 2})

    def test_many_repeated_words_name_a_candidate_and_change_nothing(self):
        same = [line((20 - i) * DAY, "feature:finish", "alpha f%d" % i, GO) for i in range(6)]
        self.write(same[:5])
        self.assertEqual(self.doc()["candidates"], [])                                       # four repeats
        self.write(same + [line((9 - i) * DAY, "backlog:done", "alpha i%d" % i, GO) for i in range(6)] + [line((2 * DAY) - i * 100, "release:push", "alpha %d" % i, GO) for i in range(6)])
        before = open(self.log, "rb").read()
        self.assertEqual(self.doc()["candidates"], [
            {"verb": "feature:finish", "with_words": 6, "repeated": 5, "class": "ask", "always": False},
            {"verb": "release:push", "with_words": 6, "repeated": 6, "class": "ask", "always": True}])      # backlog done needs no words already
        self.assertIn("feature:finish: 5 of 6 repeated; class ask\n", self.qargi("report", "approvals"))
        self.assertEqual(open(self.log, "rb").read(), before)
        self.assertEqual(sorted(os.listdir(self.state)), ["audit.log", "history"])

    def test_an_empty_log_and_none(self):
        for make in (lambda: None, lambda: self.write([])):
            make()
            d = self.doc()
            self.assertEqual((d["rows"], d["finishes"], d["candidates"], d["log"]["lines"], d["log"]["starts"]), ([], [], [], 0, None))
            self.assertIn("no line of a verb in this time", self.qargi("report", "approvals"))

    def test_a_link_rotated_logs_and_a_last_line_without_its_end(self):
        real = os.path.join(self.top, "elsewhere")
        with open(real, "w") as f:
            f.write(LOG[3] + "\n" + LOG[5])
        os.symlink(real, self.log)
        for n in ("audit.log.1", "audit.log-20261201.gz", "audit.log.lock"):
            open(os.path.join(self.state, n), "w").close()
        d = self.doc()
        self.assertEqual((d["log"]["link"], d["log"]["lines"], d["log"]["damaged"], d["log"]["not_read"]), (True, 2, 0, ["audit.log-20261201.gz", "audit.log.1"]))
        out = self.qargi("report", "approvals")
        for want in ("it is a link; the file it names was read", "not read, beside it: audit.log-20261201.gz, audit.log.1", "its first line is of %s: what came before" % R.utc(NOW - 9 * DAY)):
            self.assertIn(want, out)

    def test_what_is_no_log_is_said_and_never_waited_for(self):
        for make in (os.mkdir, os.mkfifo, lambda p: os.symlink(os.path.join(self.top, "gone"), p)):
            make(self.log)
            self.assertIn("the audit log %s could not be read" % self.log, self.qargi("report", "approvals", rc=1))
            os.rmdir(self.log) if os.path.isdir(self.log) else os.unlink(self.log)

    def test_wrong_options_are_a_usage_error(self):
        for argv in (("--days", "0"), ("--days", "x"), ("--project", "No"), ("--since", "2026-01-01")):
            self.qargi("report", "approvals", *argv, rc=2)
        self.assertIn("approvals", self.qargi("report", "approvals", "--help"))


class LeadStatus(Case):
    def journal(self, ago, verb, project="alpha", **more):
        return json.dumps(dict({"at": R.utc(NOW - ago), "verb": verb, "project": project, "ref": "refs/heads/x", "old": "0", "new": "1", "remote": "origin"}, **more))

    def said(self):
        out = self.qargi("lead", "status", "alpha")
        return out, next(l for l in out.splitlines() if l.startswith("  no words "))

    def test_what_was_done_without_words_since_the_last_start(self):
        self.write(LOG)
        local = json.loads(self.journal(30, "feature:start"))
        del local["remote"]
        self.write([self.journal(6 * DAY, "feature:push"), self.journal(9 * DAY, "feature:push"), self.journal(6 * DAY, "feature:push", "beta"), self.journal(6 * DAY, "feature:finish"),
                    self.journal(5 * DAY, "branch:prune", why="made with git"), self.journal(5 * DAY, "branch:prune"), json.dumps(local), "{torn"], "ref-journal.jsonl")
        os.mkdir(os.path.join(self.state, "rules-delivered"))
        with open(os.path.join(self.state, "rules-delivered", "alpha.json"), "w") as f:
            json.dump({"at": R.utc(NOW - 8 * DAY + 30), "digest": "x"}, f)
        out, line = self.said()
        self.assertEqual(line, "  no words  since %s, the last recorded start, resume or compaction of a session of alpha: 1 finish (three); 2 pushes by verbs that need no words "
                               "(1 branch prune, 1 feature push); 1 upgrade; 1 finish begun and not completed (four)" % R.utc(NOW - 8 * DAY + 30))
        self.assertIn("\n            6 damaged lines not counted (qargi report approvals reads the whole audit log)\n", out)
        self.assertRegex(out, r"\n  rules     normal operations: act; finishing a feature: auto; upgrading qargi: auto \(qargi prefs show --project alpha\)\n")

    def test_no_recorded_start_is_said(self):
        self.assertIn(", the last 7 days, as no start of a session is recorded: 0 finishes; 0 pushes; 0 upgrades", self.said()[1])

    def test_more_than_five_names_are_counted(self):
        self.write([line(100 - i, "feature:finish", auto("alpha", "f%d" % i, "m%d" % i, "x")) for i in range(8)])
        self.assertIn(": 8 finishes (f7, f6, f5, f4, f3, +3 more); 0 pushes", self.said()[1])

    def test_a_huge_log_is_read_from_its_end(self):
        fill = line(300, "backlog:add", "alpha " + "x" * 4000) + "\n"
        with open(self.log, "w") as f:
            f.write(line(400, "feature:finish", auto("alpha", "early", "m0", "x")) + "\n" + fill * (12 * R.TAIL // len(fill)) + line(200, "feature:finish", auto("alpha", "late", "m1", "x")) + "\n")
        read, lines = [0], R.lines_of

        def counted(path, tail=None):
            for n, raw in lines(path, tail):
                read[0] += len(raw) if n else 0
                yield n, raw
        R.lines_of = counted
        try:
            said = dict(R.status("alpha", self.state))
        finally:
            R.lines_of = lines
        self.assertIn("1 finish (late)", said["no words"])
        self.assertIn("only the last 4 MiB of the audit log read", said[""])
        self.assertTrue(R.TAIL - len(fill) < read[0] <= R.TAIL, read)
        self.assertIn("1 finish (late)", self.said()[1])

    def test_the_tail_takes_a_line_that_starts_where_it_starts(self):
        lines = [line(100 - i, "backlog:add", "alpha %02d" % i) + "\n" for i in range(9)]
        with open(self.log, "w") as f:
            f.writelines(lines)
        size = len(lines[0])
        for tail, want, cut in ((9 * size, 9, False), (3 * size, 3, True), (3 * size - 1, 2, True), (3 * size + 1, 3, True), (size // 2, 0, True)):
            got = list(R.lines_of(self.log, tail))
            self.assertEqual((got[0], [r.decode() for _, r in got[1:]]), ((0, cut), lines[9 - want:]), tail)

    def test_a_log_that_cannot_be_read_does_not_stop_the_status(self):
        os.mkdir(self.log)
        self.assertIn("finishes and upgrades unknown, the audit log could not be read (it is no regular file)", self.said()[1])


if __name__ == "__main__":
    unittest.main(verbosity=1)

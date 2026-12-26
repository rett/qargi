#!/usr/bin/env python3
"""The attribution rule (review.trailer_policy reject) is weakened only with a plan token and the owner's words (lib/gated_answers.py TRAILER_ANSWERS).

  changed    trailer_changed: what is a weakening of each of the four answers the rule is read from, what is none, and that nothing is one while the
             rule is off; the effective values are the ones lib/gitflow.sh trailer_load reads
  readers    trailer_policy and trailer_load (lib/gitflow.sh) read odd answer files alike: the rule on or off, and the branches left out
  command    trailer-changed prints four lines PATH<TAB>OLD<TAB>NEW<TAB>KIND (a missing or empty stored file: nothing stored); a file that cannot be
             read exits 2
  set        qargi project set and unset: every weakening is refused with the plan of the four rows and the token as the last line of standard output
             (trailer-rule-unapproved, nothing stored, no audit line); it applies with that token and the owner's words, and both audit lines hold the
             words; a wrong token, another value, a stored value changed meanwhile and missing words are refused; switching the rule on, a stricter
             rule, every change while it is off and every other answer print the lines they printed before; a member run is refused both ways
  whole      project init --force, new and attach --force store no file that weakens the stored rule, and store one that keeps it or has none to weaken
Offline; the verbs run on a scratch configuration and state. Run: python3 tests/test_trailer_rule.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, json, os, re, subprocess, sys, tempfile, unicodedata, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, HERE)
import gated_answers as G  # noqa: E402
import test_push_answers as P  # noqa: E402  the scratch configuration and the copy of the tool whose detection a test adds answers to

PATHS = ["review.trailer_policy", "review.reject_trailers", "repo.long_lived", "upstream.into"]
WORDS = "yes, switch the attribution check off for this project"
ON = {"review": {"trailer_policy": "reject"}}
ROUTE = "to switch the attribution rule off together with its keys, under one plan and one approval: qargi project set demo review "
KEYS = {"review": {"trailer_policy": "reject", "reject_trailers": ["Signed-off-by", "X-Request-Id"]}}


def kinds(new, old):
    return {p: k for p, _, _, k in G.trailer_changed(new, old) if k != "unchanged"}


def review(**answers):
    return {"review": dict({"trailer_policy": "reject"}, **answers)}


class Changed(unittest.TestCase):
    def test_every_value_but_reject_switches_the_rule_off(self):
        for off in ({}, None, {"review": {}}, {"review": None}, {"review": "reject"}, {"review": ["reject"]}, review(trailer_policy=None), review(trailer_policy=False),
                    review(trailer_policy="none"), review(trailer_policy="Reject"), review(trailer_policy="warn"), review(trailer_policy=["reject"]), review(trailer_policy=1)):
            self.assertFalse(G.trailer_on(off), off)
            self.assertEqual(kinds(off, ON), {"review.trailer_policy": "weakened"}, off)
            self.assertEqual(kinds(ON, off), {"review.trailer_policy": "changed"}, off)
        self.assertTrue(G.trailer_on(ON))
        self.assertEqual(kinds({}, KEYS), {"review.trailer_policy": "weakened", "review.reject_trailers": "weakened"})

    def test_a_refused_key_that_no_key_left_covers_is_a_weakening(self):
        had = KEYS["review"]["reject_trailers"]
        for keys in ([], None, ["Signed-off-by"], ["X-Request-Id"], ["Signed-off", "X-Request-Id"], ["X-*"], ["Signed-off-by", "X-Request"],
                     "Signed-off-by", {"Signed-off-by": 1}, had + [5]):
            self.assertEqual(kinds(review(reject_trailers=keys), KEYS), {"review.reject_trailers": "weakened"}, keys)
        self.assertEqual(kinds(ON, KEYS), {"review.reject_trailers": "weakened"})
        for keys in (had[::-1], had + ["Change-Id"], ["signed-off-BY", "x-request-id"], ["Signed-*", "X-*"], ["*-*"]):
            self.assertEqual(kinds(review(reject_trailers=keys), KEYS), {"review.reject_trailers": "changed"}, keys)
        self.assertEqual(kinds(KEYS, ON), {"review.reject_trailers": "changed"})
        for wide, key, want in (("X-*", "X-*", True), ("X*", "X-*", True), ("X-*", "X*", False), ("X-A", "X-*", False), ("X-*-Id", "X-A-Id", True), ("X-*-Id", "X-A", False)):
            self.assertEqual(kinds(review(reject_trailers=[wide]), review(reject_trailers=[key])).get("review.reject_trailers") != "weakened", want, (wide, key))
        self.assertEqual(kinds(ON, review(reject_trailers="no list")), {"review.reject_trailers": "weakened"})      # a stored value that cannot be compared

    def test_a_branch_the_rule_read_until_now_is_a_weakening(self):
        def d(long_lived=None, upstream=None, **more):
            out = json.loads(json.dumps(dict(ON, **more)))
            if long_lived is not None:
                out["repo"] = {"long_lived": long_lived}
            if upstream is not None:
                out["upstream"] = upstream
            return out
        self.assertEqual(kinds(d(["master", "develop", "feature/x"]), d(["master", "develop"])), {"repo.long_lived": "weakened"})
        self.assertEqual(kinds(d(["trunk"]), d()), {"repo.long_lived": "weakened"})              # absent is master and develop
        self.assertEqual(kinds(d(), d(["trunk"])), {"repo.long_lived": "weakened"})
        self.assertEqual(kinds(d(["develop", "master"]), d()), {"repo.long_lived": "changed"})
        self.assertEqual(kinds(d(["master"]), d()), {"repo.long_lived": "changed"})              # one branch fewer: its commits are read
        self.assertEqual(kinds(d(upstream={"remote": "u"}), d()), {"upstream.into": "weakened"})      # upstream when the object names none
        self.assertEqual(kinds(d(upstream={"remote": "u", "into": "master"}), d()), {"upstream.into": "changed"})
        self.assertEqual(kinds(d(upstream={"into": "vendor"}), d(upstream={"into": "upstream"})), {"upstream.into": "weakened"})
        self.assertEqual(kinds(d(), d(upstream={"into": "vendor"})), {"upstream.into": "changed"})
        self.assertEqual(kinds(d(upstream={}), d()), {})
        self.assertEqual(kinds(d(["master", "develop", "upstream"]), d(upstream={"remote": "u"})), {"repo.long_lived": "changed", "upstream.into": "changed"})   # moved from one to the other

    def test_nothing_is_a_weakening_while_the_rule_is_off(self):
        for old in (None, {}, {"review": {"trailer_policy": "none"}}, {"review": {"reject_trailers": ["Change-Id"]}}):
            for new in ({}, ON, KEYS, {"review": {"trailer_policy": "warn"}}, {"repo": {"long_lived": ["a", "b"]}, "upstream": {"into": "c"}}):
                self.assertNotIn("weakened", kinds(new, old).values(), (new, old))


class Readers(unittest.TestCase):
    """The rule has two readers: trailer_load (jq, lib/gitflow.sh), by which a finish reads commits, and trailer_policy here, by which a weakening is judged."""
    LOAD = """. "$1/lib/lib.sh"; . "$1/lib/gitflow.sh"; PROJ=demo; shift
for af in "$@"; do ( trailer_load; printf '%s\\0' "on=$TRAILER_ON" ${TRAILER_NOT[@]+"${TRAILER_NOT[@]}"} ) || printf 'unread\\0'; printf 'end\\0'; done"""

    def docs(self):
        yield from ({}, [], ["reject"], "reject", None, 5)
        for v in ("reject", "none", "Reject", "reject ", "reject\n", "", None, False, True, 0, 1, ["reject"], {"reject": True}):
            yield {"review": {"trailer_policy": v}}
        for v in (None, "reject", [], ["reject"], False, 3):
            yield {"review": v}
        for v in ([], ["Signed-off-by"], None, "Signed-off-by", {"a": 1}, [1, None], False):
            yield {"review": {"trailer_policy": "reject", "reject_trailers": v}}
        names = ["trunk", "develop", "release/1.x", "-x", "_", "", " ", "a b", "a*", "a?", "a[b", "a]b", "a\\b", "a:b", "a^", "a~1", "a\tb", "a\nb", "a\u0085b", "a\u007f", "\u00e9t\u00e9", "\u4e3b", "@", "9"]
        for v in (names, names[:1], [], None, False, True, 0, "trunk", {"a": "trunk"}, [None, 5, ["x"], {"b": 1}, True, "ok"]):
            yield dict(ON, repo={"long_lived": v})
        for v in (None, False):
            yield dict(ON, repo=v)
        for v in ({}, None, [], ["into"], "x", False, 1, {"into": None}, {"into": False}, {"into": ""}, {"into": 5}, {"into": ["v"]}, {"into": "a b"}, {"into": "vendor"}, {"remote": "u"}):
            yield dict(ON, upstream=v)
            yield {"review": {"trailer_policy": "none"}, "upstream": v, "repo": {"long_lived": ["trunk", "vendor"]}}

    @staticmethod
    def a_branch(name):
        """Can a branch have the name, as trailer_load asks it before it makes an argument of one? Another name excludes nothing."""
        return bool(re.search("[A-Za-z0-9]", name)) and not any(unicodedata.category(c) == "Cc" or c in " ~^:?*[\\" for c in name)

    def test_both_readers_agree_on_the_rule_and_on_the_branches_left_out(self):
        # a repo that is no object (project validate refuses it, so only a hand edit makes one): the finish leaves no long-lived branch out, so it reads more, and the
        # other reader counts the default two as left out. The one known difference: a change of either shows here
        differ = [dict(ON, repo=v) for v in ([], "x", 0)]
        docs = list(self.docs()) + differ
        with tempfile.TemporaryDirectory() as t:
            files = []
            for n, doc in enumerate(docs):
                files.append(os.path.join(t, "%03d.json" % n))
                with open(files[-1], "w") as f:
                    json.dump(doc, f)
            env = dict(os.environ, HOME=t, QARGI_CONF=t, QARGI_STATE=t)
            r = subprocess.run(["bash", "-c", self.LOAD, "load", ROOT] + files, capture_output=True, text=True, env=env)
        got = r.stdout.split("end\0")
        self.assertEqual((r.returncode, len(got), got[-1]), (0, len(docs) + 1, ""), r.stderr)
        for doc, out in zip(docs, got):
            with self.subTest(doc=doc):
                fields = out.split("\0")[:-1]
                self.assertIn(fields[0], ("on=", "on=1"), r.stderr)
                self.assertEqual(fields[0] == "on=1", G.trailer_on(doc))
                left_out = {re.sub(r"\[(.)\]", r"\1", a[len("--glob=refs/heads/"):], count=1) for a in fields[1:]}
                unread = {b for b in G._trailer_unread(G.trailer_policy(doc)) if self.a_branch(b)}
                self.assertEqual((left_out, unread), (set(), {"master", "develop"}) if any(doc is d for d in differ) else (unread, unread))      # by identity: 0 == False


class Command(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
    put, run_verb = P.Command.put, P.Command.run_verb

    def test_trailer_changed_prints_four_rows(self):
        new, old = self.put("n.json", {"review": {"trailer_policy": "none"}, "upstream": {"into": "v"}}), self.put("o.json", KEYS)
        rc, out, err = self.run_verb("trailer-changed", new, old)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out, 'review.trailer_policy\t"reject"\t"none"\tweakened\n'
                              'review.reject_trailers\t["Signed-off-by","X-Request-Id"]\t[]\tweakened\n'
                              'repo.long_lived\t["master","develop"]\t["master","develop"]\tunchanged\n'
                              'upstream.into\tnull\t"v"\tweakened\n')
        for stored in ([], ["/dev/null"], [os.path.join(self.d, "missing")], [self.put("e.json", "")]):
            rc, out, err = self.run_verb("trailer-changed", old, *stored)
            self.assertEqual((rc, err, out.splitlines()[0]), (0, "", 'review.trailer_policy\t"none"\t"reject"\tchanged'), stored)

    def test_a_file_that_cannot_be_read_and_a_wrong_use_exit_2(self):
        good, bad = self.put("g.json", {}), self.put("b.json", "{no")
        for args in ((bad,), (good, bad), (os.path.join(self.d, "missing"),)):
            rc, out, err = self.run_verb("trailer-changed", *args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertTrue(err.startswith("qargi: the answers of the attribution rule cannot be read: "), err)
        for args in ((), (good, good, good)):
            rc, out, err = self.run_verb("trailer-changed", *args)
            self.assertEqual((rc, out, err), (2, "", "usage: gated_answers.py trailer-changed NEWFILE [STOREDFILE]\n"), args)


class Verbs(unittest.TestCase):
    """qargi project set, unset, init, new and attach on the scratch configuration of tests/test_push_answers.py."""
    setUp, q, write, stored, raw, put, audit, token = (P.Verbs.setUp, P.Verbs.q, staticmethod(P.Verbs.write), P.Verbs.stored, P.Verbs.raw, P.Verbs.put, P.Verbs.audit,
                                                       P.Verbs.token)
    tool, repo = P.Verbs.tool, P.Verbs.repo

    def refused(self, verb, path, *args):
        """The weakening is refused with the plan of the four rows, the code and a token as the last line of standard output; nothing is stored and no
        audit line written. Returns the result."""
        before, lines = self.raw(), len(self.audit())
        r = self.q("project", verb, "demo", path, *args)
        self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
        self.assertTrue(r.stderr.startswith("qargi: trailer-rule-unapproved: %s would weaken the attribution rule of demo (" % path), r.stderr)
        out = r.stdout.splitlines()
        self.assertEqual(out[0], "plan: project %s demo %s weakens the attribution rule of demo (which commits a finish refuses for an attribution line):" % (verb, path))
        self.assertEqual([line.split(":")[0] for line in out[1:5]], ["  " + p for p in PATHS])
        self.assertEqual(len(out), 6, r.stdout)
        self.assertTrue(P.TOKEN_RE.match(out[5]), r.stdout)
        self.assertEqual((self.raw(), len(self.audit())), (before, lines))
        return r

    def test_switching_the_rule_off_takes_the_token_and_the_words(self):
        self.put(**ON)
        r = self.refused("set", "review.trailer_policy", "none")
        t = self.token(r)
        self.assertEqual(r.stdout.splitlines()[1:], [
            '  review.trailer_policy: "reject" -> "none" (weakened)', "  review.reject_trailers: [] (unchanged)", '  repo.long_lived: ["master","develop"] (unchanged)',
            "  upstream.into: null (unchanged)",
            "plan token: %s   (apply with: qargi project set demo review.trailer_policy VALUE --plan %s --approved \"<the owner's words>\")" % (t, t)])
        self.assertEqual(r.stderr, "qargi: trailer-rule-unapproved: review.trailer_policy would weaken the attribution rule of demo (review.trailer_policy); a weakening "
                                   "takes a plan token and the owner's words; nothing changed\n")
        rows = "".join("%s\t%s\t%s\n" % (p, G._json(old), G._json(new)) for p, old, new, _ in G.trailer_changed(P.doc_with("review.trailer_policy", "none", self.stored()), self.stored()))
        self.assertEqual(t, hashlib.sha256(("demo\nreview.trailer_policy\n" + rows).encode()).hexdigest()[:12])
        for more in (("--plan", t), ("--approved", WORDS), ("--plan", "0" * 12, "--approved", WORDS), ("--plan", t, "--approved", "")):
            r = self.q("project", "set", "demo", "review.trailer_policy", "none", *more)
            self.assertNotEqual(r.returncode, 0, more)
            self.assertTrue(G.trailer_on(self.stored()), more)

    def test_the_applied_switch_is_audited_with_the_words(self):
        self.put(**ON)
        t = self.token(self.refused("set", "review.trailer_policy", "none"))
        r = self.q("project", "set", "demo", "review.trailer_policy", "none", "--plan", t, "--approved", WORDS)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), ["demo: review.trailer_policy = \"none\"", 'was: "reject"',
                                                 'attribution rule of demo: weakened with the owner\'s words (review.trailer_policy "reject" -> "none"); audit line project:trailer-rule-weakened'])
        a, b = self.audit()[-2:]
        self.assertEqual((a["verb"], a["approved"], b["verb"], b["approved"], b["detail"]),
                         ("project:set", WORDS, "project:trailer-rule-weakened", WORDS, 'demo review.trailer_policy (review.trailer_policy "reject" -> "none")'))
        self.assertFalse(G.trailer_on(self.stored()))
        r = self.q("project", "set", "demo", "review.trailer_policy", "none", "--plan", t, "--approved", WORDS)     # off already: plain, no second line of the rule
        self.assertEqual((r.returncode, len(r.stdout.splitlines())), (0, 2), r.stderr)

    def test_a_token_is_for_the_rows_shown(self):
        self.put(**KEYS)
        t = self.token(self.refused("set", "review.reject_trailers", '["Signed-off-by"]'))
        r = self.refused("set", "review.reject_trailers", '["X-Request-Id"]', "--plan", t, "--approved", WORDS)
        self.assertIn(P.COVER, r.stderr)
        self.put(repo=dict(self.stored()["repo"], long_lived=["master"]))                      # another answer of the rule changed meanwhile
        r = self.refused("set", "review.reject_trailers", '["Signed-off-by"]', "--plan", t, "--approved", WORDS)
        self.assertIn(P.COVER, r.stderr)

    def test_every_way_to_weaken_the_rule_with_set_and_unset_is_refused(self):
        base = dict(KEYS, upstream={"remote": "up", "branch": "main", "into": "vendor"})
        self.put(**base)
        long_lived = self.stored()["repo"]["long_lived"]
        for args in (("set", "review", "{}"), ("set", "review", '{"trailer_policy": "none"}'), ("set", "review", '{"trailer_policy": "reject"}'),
                     ("set", "review.reject_trailers", "null"), ("set", "review.reject_trailers", '["Signed-off-by"]'), ("unset", "review"), ("unset", "review.reject_trailers"),
                     ("set", "repo.long_lived", json.dumps(long_lived + ["feature/x"])), ("set", "repo", json.dumps(dict(self.stored()["repo"], long_lived=long_lived + ["next"]))),
                     ("set", "upstream.into", "imported"), ("set", "upstream", '{"remote": "up", "branch": "main", "into": "imported"}')):
            with self.subTest(args=args):
                self.refused(*args)
        for args in (("set", "demo", "review.trailer_policy", "none"), ("set", "demo", "review.trailer_policy", "null"), ("unset", "demo", "review.trailer_policy")):
            r = self.q("project", *args)                                                       # validate refuses it while the list is there, as before, and the route follows
            self.assertEqual((r.returncode, "plan token" in r.stdout), (1, False), r.stderr)
            self.assertEqual(self.stored()["review"], KEYS["review"])
            lines = r.stderr.splitlines()
            self.assertEqual(len(lines), 3, r.stderr)
            self.assertTrue(lines[0].startswith("review.reject_trailers: it adds to the built-in two under review.trailer_policy reject, which is not set"), r.stderr)
            self.assertEqual(lines[1], ROUTE + "'{\"trailer_policy\":\"none\"}'")
            self.assertTrue(lines[2].startswith("qargi: that would make the project invalid"), r.stderr)
        self.put(**dict(base, review=ON["review"]))
        self.refused("unset", "review.trailer_policy")
        self.refused("set", "review.trailer_policy", "null")
        t = self.token(self.refused("unset", "review"))
        r = self.q("project", "unset", "demo", "review", "--plan", t, "--approved", WORDS)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.splitlines()[-1].startswith("attribution rule of demo: weakened with the owner's words ("), r.stdout)
        self.assertNotIn("review", self.stored())

    def test_the_printed_way_off_with_its_keys_is_one_plan_and_keeps_the_rest_of_review(self):
        # words a shell would act on, and characters a terminal would: the command is what a shell reads of the printed line
        scrub = ["scripts/scrub", "it's $HOME `x` \\u0041 \\", "a\u202eb\u2028c\u009bd\u00e9\U0001f512"]
        self.put(review=dict(KEYS["review"], scrub=scrub, keep_author=True))
        line = self.q("project", "set", "demo", "review.trailer_policy", "none").stderr.splitlines()[1]
        self.assertTrue(line.startswith(ROUTE), line)
        self.assertTrue(line.isascii() and line.isprintable(), ascii(line))
        r = subprocess.run(["bash", "-c", "qargi() { printf '%s\\0' qargi \"$@\"; }; " + line.split(": ", 1)[1]], capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        words = r.stdout.split("\0")[:-1]
        self.assertEqual(words[:5], ["qargi", "project", "set", "demo", "review"])
        self.assertEqual((len(words), json.loads(words[5])), (6, {"scrub": scrub, "keep_author": True, "trailer_policy": "none"}))
        t = self.token(self.refused("set", "review", words[5]))
        r = self.q(*words[1:], "--plan", t, "--approved", WORDS)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.stored()["review"], {"scrub": scrub, "keep_author": True, "trailer_policy": "none"})
        self.assertEqual([a["verb"] for a in self.audit()].count("project:trailer-rule-weakened"), 1)

    def test_no_way_off_is_printed_for_another_cause(self):
        self.put(**KEYS)
        for args in (("set", "demo", "review.trailer_policy", "Reject"), ("set", "demo", "review.reject_trailers", "[]"), ("set", "demo", "review", '{"reject_trailers": ["X-A"]}')):
            r = self.q("project", *args)
            self.assertEqual((r.returncode, "to switch the attribution rule off" in r.stderr), (1, False), r.stderr)
        self.put(review={"trailer_policy": "none", "reject_trailers": ["X-A"]})                 # written by hand: the rule is off already
        r = self.q("project", "set", "demo", "review.trailer_policy", "none")
        self.assertEqual((r.returncode, "to switch the attribution rule off" in r.stderr), (1, False), r.stderr)

    def test_switching_on_a_stricter_rule_and_other_answers_are_plain(self):
        def plain(*args):
            r = self.q("project", *args)
            self.assertEqual((r.returncode, r.stderr), (0, ""), args)
            out = r.stdout.splitlines()
            self.assertEqual(len(out), 2, (args, out))                                         # the two lines of before
            self.assertTrue(out[1].startswith("was: "), out)
        plain("set", "demo", "review.trailer_policy", "none")
        plain("set", "demo", "repo.long_lived", '["master", "develop", "next"]')                # the rule is off: nothing to weaken
        plain("set", "demo", "review.trailer_policy", "reject")
        plain("set", "demo", "review.reject_trailers", '["Signed-off-by"]')
        plain("set", "demo", "review.reject_trailers", '["Signed-*", "Change-Id"]')
        plain("set", "demo", "review.scrub", "scripts/scrub")
        plain("set", "demo", "review", '{"trailer_policy": "reject", "reject_trailers": ["Change-Id", "signed-*"]}')
        plain("set", "demo", "repo.long_lived", '["master", "develop"]')
        plain("set", "demo", "repo.credential_file", '""')
        plain("set", "demo", "test_command", "make check")
        plain("unset", "demo", "test_command")
        self.assertNotIn("project:trailer-rule-weakened", [a["verb"] for a in self.audit()])
        r = self.q("project", "set", "demo", "budget_cents", "600", "--plan", "0" * 12, "--approved", "x")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_switching_on_in_a_plain_project_says_what_is_read_there(self):
        note = ("note: demo follows the methodology plain, which has no feature or release finish: qargi checks the series members return (qargi review check), not the "
                "lead's own commits")
        self.put(methodology="plain", repo={"url": "https://github.com/example/demo", "path": "", "credential_file": "", "long_lived": ["master"]})
        for path, value in (("review.trailer_policy", "reject"), ("review", json.dumps(ON["review"]))):
            r = self.q("project", "set", "demo", path, value)
            self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, note), r.stderr)
        for path, value in (("review.reject_trailers", '["Change-Id"]'), ("budget_cents", "600")):
            r = self.q("project", "set", "demo", path, value)
            self.assertEqual((r.returncode, len(r.stdout.splitlines())), (0, 2), (r.stdout, r.stderr))
        self.put(methodology="gitflow")
        r = self.q("project", "set", "demo", "review.trailer_policy", "reject")
        self.assertEqual((r.returncode, len(r.stdout.splitlines())), (0, 2), (r.stdout, r.stderr))

    def test_a_member_run_changes_the_rule_in_neither_direction(self):
        for stored, sets in (({"review": {"trailer_policy": "none"}}, (("review.trailer_policy", "reject"), ("review", json.dumps(ON["review"])))),
                             (KEYS, (("review.trailer_policy", "none"), ("review", "{}"), ("review.reject_trailers", '["Signed-off-by"]'),
                                     ("review.reject_trailers", '["Signed-off-by", "X-*"]'), ("repo.long_lived", '["master", "develop", "x"]'),
                                     ("upstream", '{"remote": "up", "branch": "main"}')))):
            self.put(**stored)
            before = self.raw()
            for path, value in sets:
                for more in ((), ("--plan", "0" * 12, "--approved", WORDS)):
                    r = self.q("project", "set", "demo", path, value, *more, env=self.member)
                    self.assertEqual(r.returncode, 2, (path, value, r.stdout, r.stderr))
                    self.assertIn("qargi: project set of %s is not available in a member run: it changes which commits a finish refuses for an attribution line; propose "
                                  "the value in your report\n" % path, r.stderr)
                    self.assertIn("[member-lead-verb]", r.stderr)
                    self.assertNotIn("plan token:", r.stdout)
            r = self.q("project", "unset", "demo", "review", env=self.member)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertEqual(self.raw(), before)

    def test_init_stores_no_file_that_weakens_the_stored_rule(self):
        self.put(**KEYS)
        f, doc, before = os.path.join(self.t, "w.json"), self.stored(), self.raw()
        for weaker, keys in (({}, "review.trailer_policy, review.reject_trailers"), (ON, "review.reject_trailers"),
                             (dict(KEYS, repo=dict(doc["repo"], long_lived=["master", "develop", "x"])), "repo.long_lived")):
            new = {k: v for k, v in dict(doc, **weaker).items() if k != "review" or "review" in weaker}
            self.write(f, new)
            r = self.q("project", "init", "demo", "--answers", f, "--force")
            self.assertEqual(r.returncode, 1, (weaker, r.stderr))
            self.assertIn("qargi: trailer-rule-unapproved: the answers would weaken the attribution rule of demo (%s), which no whole answers file does: hold these answers as "
                          "they are stored or stricter, and change them after with qargi project set demo PATH VALUE, which takes a plan token and the owner's words; nothing "
                          "stored\n" % keys, r.stderr)
            self.assertEqual(self.raw(), before)
        self.write(f, dict(doc, review=dict(KEYS["review"], reject_trailers=["Signed-*", "X-*"])))
        r = self.q("project", "init", "demo", "--answers", f, "--force", env=self.member)       # stricter, but a member run changes the rule in neither direction
        self.assertEqual((r.returncode, self.raw()), (2, before), r.stderr)
        self.assertIn("qargi: project init of demo is not available in a member run: it changes which commits", r.stderr)
        r = self.q("project", "init", "demo", "--answers", f, "--force")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.write(f, dict(doc, review={}))
        self.put(review={"trailer_policy": "none"})                                            # the rule is off: a file without it is taken
        r = self.q("project", "init", "demo", "--answers", f, "--force")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_new_and_attach(self):
        qt, repo = self.tool(), self.repo("repo")
        afp = os.path.join(self.t, "c", "projects", "afp.json")

        def go(args, extra, env=None):
            e = dict(env or self.env, PUSH_TEST_EXTRA=json.dumps(extra))
            r = self.q(*args, env=e, tool=qt)
            self.assertEqual(r.returncode, 0, r.stderr)
            return self.q(*args, "--plan", self.token(r), "--approved", "go", env=e, tool=qt)
        new = ("project", "new", "fresh", "--dir", os.path.join(self.t, "fresh"), "--url", "https://github.com/example/fresh")
        r = go(new, ON)                                                                       # a new project may start with the rule on
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(G.trailer_on(self.stored(os.path.join(self.t, "c", "projects", "fresh.json"))))
        r = go(("project", "new", "memb", "--dir", os.path.join(self.t, "memb"), "--url", "https://github.com/example/memb"), ON, env=self.member)
        self.assertEqual((r.returncode, os.path.exists(os.path.join(self.t, "c", "projects", "memb.json"))), (2, False), r.stderr)
        attach = ("project", "attach", repo, "--name", "afp", "--url", "https://github.com/example/afp")
        self.assertEqual(go(attach, ON).returncode, 0)
        r = go(attach + ("--force",), {})                                                     # keeps the stored rule
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(G.trailer_on(self.stored(afp)))
        doc = self.stored(afp)
        doc["repo"]["long_lived"] = ["trunk"]
        self.write(afp, doc)
        r = go(attach + ("--force",), {})                                                     # detection finds main, whose commits the rule read until now
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("qargi: trailer-rule-unapproved: the answers would weaken the attribution rule of afp (repo.long_lived)", r.stderr)
        self.assertEqual(self.stored(afp), doc)

    def test_the_catalogue_names_the_code_and_the_verbs(self):
        import refusal
        e = refusal.load(ROOT)["codes"]["trailer-rule-unapproved"]
        self.assertEqual((e["class"], e["exit"], e["status"], e["fields"]), ("project-rule", 1, "live", {}))
        self.assertEqual({v for site in e["sites"] for v in site["verbs"]}, {"project set", "project unset", "project init", "project new", "project attach"})


if __name__ == "__main__":
    unittest.main()

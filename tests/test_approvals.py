#!/usr/bin/env python3
"""The class table of the verbs that ask the owner (lib/approvals.json, lib/approvals.py) against the code: every verb of the command
description is in exactly one place of the table (a row, reads or unclassed), so a new verb fails here until somebody classes it; the ask rows are the verbs that take the owner's words; the verbs only a terminal runs have a row of class terminal; a shell script that checks a plan token, and every plan that is
kept, belong to a verb with a row; what the table says runs by itself is a verb that takes no words or applies with its token alone, or names the form; a missing row, an unknown class and an
unreadable table mean ask; the help topic names every verb of the table. Offline. Run: python3 tests/test_approvals.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, re, shutil, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
import approvals as A  # noqa: E402
import commands as C  # noqa: E402
import finish_auto  # noqa: E402
import rolecard as RC  # noqa: E402

DOC = A.load()
AT_A_TERMINAL = {"prefs set", "prefs unset"}     # at the terminal only for a change that asks less, and not on the lead's card


def described():
    """{verb: the options the command description gives it}, with the action of a verb that reads which writes (C.ACTOR_WORDS) as a verb of its own"""
    out = {}
    for area, spec in C.COMMANDS.items():
        verbs = spec.get("verbs")
        for name, v in (verbs.items() if isinstance(verbs, dict) else [("", spec)]):
            out[(area + " " + name).strip()] = {o["flag"] for o in v.get("opts", ())}
    for (area, name), words in C.ACTOR_WORDS.items():
        for w in words:
            out[" ".join(filter(None, (area, name, w)))] = set()
    return out


def of_class(cls):
    return {v for v, r in DOC["verbs"].items() if r["class"] == cls}


def with_token():
    return {v for v, r in DOC["verbs"].items() if r.get("token")}


class Table(unittest.TestCase):
    def test_the_form(self):
        self.assertIsNotNone(DOC)
        for verb, r in DOC["verbs"].items():
            self.assertIn(r["class"], A.CLASSES, verb)
            self.assertLessEqual(set(r), {"class", "group", "why", "undo", "say", "go", "lead", "tty_in", "token", "checks", "part"}, verb)
            self.assertTrue(r["why"] and r["undo"], verb)
            if r["class"] == "go" or r["class"] == "ask" and not r["group"]:
                self.assertTrue(r.get("say"), "%s: the start of a session has no words for it" % verb)
            if r["class"] != "ask":
                self.assertNotIn("go", r, verb)
            if r["class"] == "lead" or "lead" in r:
                self.assertTrue(r["lead"] and r["group"], "%s: what the lead asks is on the list" % verb)

    def test_every_verb_is_in_exactly_one_place(self):
        places = list(DOC["verbs"]) + DOC["reads"] + DOC["unclassed"]
        self.assertEqual(sorted(places), sorted(described()), "class the verb in lib/approvals.json: a row, reads (it only prints or checks) or unclassed (not declared free)")

    def test_what_spends_signs_trusts_or_grants_is_not_declared_free(self):
        for v in ("release sign-tag", "render launch", "render retransmit", "skill link", "skill unlink", "skill remove", "tool link", "tool remove", "cloud set", "cloud unset", "start", "send",
                  "instances budget", "project init", "gate merge", "import", "lead grant", "lead revoke", "release sign", "cloud login", "discover install", "prefs note"):
            self.assertIn(A.class_of(DOC, v), ("ask", "terminal", "lead"), v)
            self.assertTrue(DOC["verbs"][v]["group"], v)
        for v in DOC["unclassed"] + ["no such"]:
            self.assertEqual(A.class_of(DOC, v), "ask", v)

    def test_the_forms_the_verb_lets_through_are_the_leads_to_ask(self):
        text = "; ".join(A.lead_asks(DOC))
        for need in ("budget_cents", "project init", "gate merge", "render", "cloud account", "skill"):
            self.assertIn(need, text)
        for gone in ("test_command", "local clean"):            # the verb asks for these itself now: a change of the checks, and a discard that cannot be archived
            self.assertNotIn(gone, text)
        self.assertIn("test_command", DOC["verbs"]["project set"]["why"])
        self.assertIn("once archived", DOC["verbs"]["local clean"]["go"])
        self.assertIn("runs-archive", DOC["verbs"]["local clean"]["undo"])

    def test_the_verbs_that_read_their_answer_from_a_file_are_marked(self):
        found = set()
        for f, verbs in (("transfer.py", {"import"}), ("discover.py", {"discover install"}), ("lead.sh", {"lead grant", "lead revoke"})):
            with open(os.path.join(LIB, f), encoding="utf-8") as h:
                if "QARGI_TTY_IN" in h.read():
                    found |= verbs
        self.assertEqual({v for v, r in DOC["verbs"].items() if r.get("tty_in")}, found)

    def test_the_ask_rows_are_the_verbs_that_take_the_owners_words(self):
        self.assertEqual(of_class("ask") | with_token(), {v for v, flags in described().items() if flags & {"--approved", "--asked"}})

    def test_a_row_with_a_token_is_a_verb_whose_token_is_enough(self):
        found = set()
        for f in sorted(os.listdir(LIB)):
            if f.endswith(".sh"):
                with open(os.path.join(LIB, f), encoding="utf-8") as h:
                    found |= set(re.findall(r'(?m)^[^#\n]*\bneed_go_plan "\$\w+" "([a-z -]+)"', h.read()))
        self.assertEqual({v for v in found if A.class_of(DOC, v) == "go"}, with_token())
        self.assertEqual({v for v in found if A.class_of(DOC, v) != "go"}, {"local clean"})     # one form of it still takes the words
        self.assertLessEqual(with_token(), of_class("go"))
        for v in with_token():
            helps = {o["flag"]: o["help"] for o in C.COMMANDS[v.split()[0]]["verbs"][v.split()[1]]["opts"]}
            self.assertIn("the token is enough", helps["--plan"], v)
            self.assertIn("not needed", helps["--approved"], v)

    def test_a_go_row_is_a_verb_that_takes_no_words(self):
        have = described()
        for v in of_class("go"):
            self.assertIn(v, have)
            if v not in with_token():
                self.assertFalse(have[v] & {"--approved", "--asked"}, v)

    def test_the_terminal_rows_are_the_verbs_only_a_terminal_runs(self):
        self.assertEqual(of_class("terminal"), set(RC.TERMINAL) | AT_A_TERMINAL)

    def test_every_script_that_checks_a_plan_token_and_every_plan_that_is_kept_has_a_row(self):
        areas = {}
        for area, spec in C.COMMANDS.items():
            for s in spec.get("scripts", []):
                areas.setdefault(s, set()).add(area)
        with_row = {v.split()[0] for v in of_class("ask") | with_token()}
        names = set()
        for f in sorted(os.listdir(LIB)):
            if not f.endswith(".sh") or f == "lib.sh":
                continue
            with open(os.path.join(LIB, f), encoding="utf-8") as h:
                code = "\n".join(l for l in h.read().splitlines() if not l.lstrip().startswith("#"))
            if re.search(r"\bneed_(?:plan|plan_nested|go_plan|token) \"", code):
                self.assertTrue(areas.get(f, set()) & with_row, "%s checks a plan token and no verb of it has a row" % f)
            names |= set(re.findall(r"--verb \"?([a-z-]+(?: [a-z-]+)?)\"?(?= --target)", code))
        self.assertIn("feature finish", names)
        self.assertEqual({n for n in names if n not in of_class("ask") | with_token()}, set())

    def test_what_the_owner_is_always_asked_leaves_out_ci_definitions(self):
        text = " ".join(A.always(DOC))
        for need in ("release", "forced push", "secrets", "weaker check", "who may do what", "money", "outside", "not kept", "by hand with git", "lead.push grant"):
            self.assertIn(need, text)
        self.assertNotIn("CI", text)


class Reading(unittest.TestCase):
    def test_today_the_finish_and_the_upgrade_ask_when_a_condition_fails_and_the_go_steps_do_not(self):
        for verb in ("feature finish", "upgrade"):
            self.assertEqual(A.class_of(DOC, verb), "ask")
        for verb in ("branch prune", "upstream sync", "backlog done", "feature merge"):
            self.assertEqual(A.class_of(DOC, verb), "go")
            self.assertFalse([x for x in A.still_asked(DOC) if verb in x])
        for what in ("a finish", "an upgrade"):
            self.assertIn(what + " whose conditions all hold", A.runs(DOC))
            self.assertTrue([s for s in A.still_asked(DOC) if s.startswith(what + " when a condition fails")], what)
        self.assertEqual(tuple(DOC["verbs"]["feature finish"]["checks"]), finish_auto.CHECKS)

    def test_what_a_table_asks_less_than_another(self):
        """One change each way: what asks less is named, what asks the same or more is not."""
        def less(change):
            new = json.loads(json.dumps(DOC))
            change(new, new["verbs"])
            return A.looser(DOC, new)
        self.assertEqual(less(lambda d, v: None), [])
        for change, want in (
                (lambda d, v: v["import"].update({"class": "ask"}), "import asks less"), (lambda d, v: v["track"].update({"class": "lead", "lead": "x"}), "track asks less"),
                (lambda d, v: v["cloud set"].update({"class": "go"}), "cloud set asks less"), (lambda d, v: v["track"].update(go="a small one"), "track differs in go"),
                (lambda d, v: (v.pop("track"), d["reads"].append("track")), "track asks less"), (lambda d, v: d["unclassed"].remove("mark") or d["reads"].append("mark"), "mark asks less"),
                (lambda d, v: v.pop("track"), "track left the table"), (lambda d, v: (v.pop("track"), d["unclassed"].append("track")), "track left the table"),
                (lambda d, v: d["reads"].remove("doctor"), "doctor left the table"), (lambda d, v: v["track"].update(group=None), "track differs in group"),
                (lambda d, v: v["upgrade"]["checks"].remove("suite"), "upgrade differs in checks"), (lambda d, v: v["feature finish"]["checks"].remove("review"), "feature finish differs in checks"), (lambda d, v: v["upgrade"].pop("checks"), "upgrade differs in checks"),
                (lambda d, v: v["feature verify"].update(go="any"), "feature verify differs in go"), (lambda d, v: v["tool unlink"].pop("lead"), "tool unlink differs in lead"),
                (lambda d, v: v["feature finish"].update({"class": "lead"}), "feature finish asks less"), (lambda d, v: v["branch prune"].pop("token"), "branch prune differs in token"), (lambda d, v: v["feature verify"].update({"class": "lead"}), "feature verify asks less"),
                (lambda d, v: v["upgrade"].update({"class": "lead"}), "upgrade asks less"), (lambda d, v: v["release publish"].update(lead="x"), "release publish differs in lead"),
                (lambda d, v: v["prefs set"].update(tty_in=True), "prefs set differs in tty_in"), (lambda d, v: v["agent refresh"].update(say="anything"), "agent refresh differs in say"),
                (lambda d, v: v["feature finish"].pop("say"), "feature finish differs in say"), (lambda d, v: v["feature verify"].pop("go"), "feature verify differs in go"),
                (lambda d, v: d["unclassed"].remove("mark") or v.update(mark={"class": "ask", "go": "some"}), "mark asks less"),
                (lambda d, v: d["always"].pop(0), "the entry release of what is always asked is gone"), (lambda d, v: d["always"][0].update(say="x"), "the entry release of what is always asked is worded otherwise"),
                (lambda d, v: v["track"].update({"class": "sometimes"}), "does not know"), (lambda d, v: v["track"].update(unless="x"), "does not know"), (lambda d, v: d.update(more=[]), "does not know")):
            with self.subTest(want):
                got = less(change)
                self.assertEqual(len(got), 1, got)
                self.assertIn(want, got[0])
        for change in (lambda d, v: v["agent refresh"].update({"class": "ask"}), lambda d, v: v["track"].update({"class": "terminal"}),
                       lambda d, v: v["upgrade"]["checks"].append("one more"), lambda d, v: v["backlog done"].update(why="y", undo="z"), lambda d, v: v.update({"new verb": {"class": "go"}}),
                       lambda d, v: d["always"].append({"id": "more", "say": "x", "why": "y"}), lambda d, v: (d["reads"].remove("mark") if "mark" in d["reads"] else None)):
            self.assertEqual(less(change), [])
        new = json.loads(json.dumps(DOC))
        new["verbs"].update({"new verb": {"class": "go", "say": "a release"}, "other": {"class": "ask"}, "third": {"class": "ask", "go": "a small one"}})
        new["reads"].append("look")
        self.assertEqual((A.added(DOC, new), A.added(DOC, DOC)), (["new verb (a release)", "third (a small one)", "look (reading and checking)"], []))

    def test_no_row_an_unknown_class_and_no_table_mean_ask(self):
        self.assertEqual(A.class_of(DOC, "no such"), "ask")
        self.assertEqual(A.class_of({"verbs": {"x": {"class": "sometimes"}}}, "x"), "ask")
        self.assertEqual(A.class_of(None, "agent refresh"), "ask")
        self.assertEqual(A.runs(None) + A.lead_asks(None) + A.at_terminal(None), [])

    def test_a_table_that_cannot_be_read_is_none(self):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t)
        self.assertIsNone(A.load(t))
        for text in ("{", "[]", '{"schema": 2, "always": [], "verbs": {}}', '{"schema": 1, "always": [], "verbs": {"x": {"class": "go", "group": "none-such"}}}', '{"schema": 1, "always": [], "verbs": {}}'):
            with open(os.path.join(t, "approvals.json"), "w", encoding="utf-8") as f:
                f.write(text)
            self.assertIsNone(A.load(t), text)
        self.assertIn("could not be read", A.topic(None)[0])

    def test_the_help_topic_names_every_verb_and_every_entry_of_the_list(self):
        text = "\n".join(C.TOPICS["approvals"][1])
        for v in [v for v in DOC["verbs"] if A.class_of(DOC, v) in ("ask", "terminal")] + DOC["unclassed"]:
            self.assertRegex(text, r"\b%s\b" % re.escape(v))
        self.assertIn("not declared free", text)
        self.assertNotIn("needs no words.", text)
        self.assertRegex(text, r"\bproject set \(only some answers: it refuses those without words and stores the others\)")
        for say in A.always(DOC) + A.runs(DOC) + A.lead_asks(DOC):
            self.assertIn(say[1:], text)


if __name__ == "__main__":
    unittest.main()

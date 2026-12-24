#!/usr/bin/env python3
"""The push answers (lib/gated_answers.py PUSH_ANSWERS): lead.push.local, lead.push.cloud, lead.push.branch_pattern, lead.push.merge,
lead.push.release, branches.push_features and branches.push_develop.

  table      the seven paths in their order, each with its default and the order of its values from the narrowest to the widest
  policy     the effective value is compared: an absent answer counts as its default, so does an answer under a holder that is not an
             object, and the holder is kept under its own name; credential_file, vault_id and every other answer are not among them
  changed    every step of every order is widened one way and narrowed the other; the branch pattern: equal is unchanged, a change away
             from agent/* is narrowed, any other change widened; a value outside its order is widened, from it and to it
  command    push-policy prints one line of canonical JSON, push-changed seven lines PATH<TAB>OLD<TAB>NEW<TAB>KIND in the table's order
             (a missing or empty stored file: nothing stored); a file that cannot be read exits 2
Offline; no configuration is read. Run: python3 tests/test_push_answers.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
import gated_answers as G  # noqa: E402

PATHS = ["lead.push.local", "lead.push.cloud", "lead.push.branch_pattern", "lead.push.merge", "lead.push.release",
         "branches.push_features", "branches.push_develop"]
DEFAULTS = {"lead.push.local": False, "lead.push.cloud": "none", "lead.push.branch_pattern": "agent/*", "lead.push.merge": "ask",
            "lead.push.release": "ask", "branches.push_features": "never", "branches.push_develop": True}
ORDERS = {"lead.push.local": [False, True], "lead.push.cloud": ["none", "branches"], "lead.push.merge": ["never", "ask"],
          "lead.push.release": ["never", "ask"], "branches.push_features": ["never", "when-shared", "always"],
          "branches.push_develop": [False, True]}


def doc_with(path, value, base=None):
    """The answers BASE (none: empty) with VALUE at the dotted PATH."""
    doc = json.loads(json.dumps(base or {}))
    node = doc
    keys = path.split(".")
    for k in keys[:-1]:
        node = node.setdefault(k, {})
    node[keys[-1]] = value
    return doc


def kinds(new, old):
    """{path: kind} of push_changed, for the paths whose kind is not unchanged."""
    return {p: k for p, _, _, k in G.push_changed(new, old) if k != "unchanged"}


class Table(unittest.TestCase):
    def test_the_seven_paths_their_defaults_and_orders(self):
        self.assertEqual(list(G.PUSH_ANSWERS), PATHS)
        for p in PATHS:
            default, order = G.PUSH_ANSWERS[p]
            self.assertEqual(json.dumps(default), json.dumps(DEFAULTS[p]), p)
            if p == "lead.push.branch_pattern":
                self.assertIsNone(order)
            else:
                self.assertEqual(json.dumps(list(order)), json.dumps(ORDERS[p]), p)
                self.assertIn(default, order, p)

    def test_the_answers_that_grant_nothing_are_not_in_the_table(self):
        for p in ("lead.push.credential_file", "lead.push.vault_id", "branches.delete_merged", "lead.model", "lead.effort", "lead.context_window"):
            self.assertNotIn(p, G.PUSH_ANSWERS)


class Policy(unittest.TestCase):
    def test_an_absent_answer_counts_as_its_default(self):
        self.assertEqual(G.push_policy({}), DEFAULTS)
        self.assertEqual(G.push_policy(None), DEFAULTS)
        self.assertEqual(G.push_policy({"lead": {}, "branches": {}}), DEFAULTS)
        self.assertEqual(G.push_policy({"lead": {"push": {}}}), DEFAULTS)
        explicit = {}
        for p, v in DEFAULTS.items():
            explicit = doc_with(p, v, explicit)
        self.assertEqual(G.push_policy(explicit), DEFAULTS)
        self.assertEqual(kinds(explicit, {}), {})
        self.assertEqual(kinds({}, explicit), {})
        self.assertEqual(kinds({}, None), {})
        self.assertEqual([r[3] for r in G.push_changed({}, None)], ["unchanged"] * 7)

    def test_a_holder_that_is_not_an_object_counts_as_absent_and_is_kept_under_its_name(self):
        for doc, holder in (({"lead": "x"}, "lead"), ({"lead": []}, "lead"), ({"lead": {"push": "x"}}, "lead.push"),
                            ({"lead": {"push": False}}, "lead.push"), ({"lead": {"push": None}}, "lead.push"),
                            ({"branches": 3}, "branches")):
            pol = G.push_policy(doc)
            self.assertEqual(pol[holder], doc[holder] if holder in doc else doc["lead"]["push"], doc)
            self.assertEqual({p: pol[p] for p in PATHS}, DEFAULTS, doc)
            self.assertNotEqual(pol, G.push_policy({}), doc)
            self.assertEqual(kinds(doc, None), {}, doc)
        self.assertEqual(kinds({"lead": {"push": "x"}}, {"lead": {"push": {"local": True}}}), {"lead.push.local": "narrowed"})
        self.assertEqual(kinds({"lead": {"push": {"local": True}}}, {"lead": {"push": "x"}}), {"lead.push.local": "widened"})
        self.assertEqual(kinds({"branches": {"push_features": "always"}}, {"branches": []}), {"branches.push_features": "widened"})

    def test_credential_file_vault_id_and_other_answers_are_ignored(self):
        stored = {"lead": {"push": {"cloud": "branches", "credential_file": "/x/a", "vault_id": "vlt_a"}, "model": "a"},
                  "branches": {"delete_merged": "local"}}
        new = {"lead": {"push": {"cloud": "branches", "credential_file": "/y/b", "vault_id": "vlt_b"}, "model": "b", "effort": "high",
                        "context_window": 200000},
               "branches": {"delete_merged": "local+remote"}, "test_command": "make check"}
        self.assertEqual(kinds(new, stored), {})
        self.assertEqual(G.push_policy(new), G.push_policy(stored))
        self.assertNotIn("lead.push.vault_id", G.push_policy(new))


class Changed(unittest.TestCase):
    def test_every_order_step_is_widened_one_way_and_narrowed_the_other(self):
        for p, order in ORDERS.items():
            for i, lo in enumerate(order):
                for hi in order[i + 1:]:
                    self.assertEqual(kinds(doc_with(p, hi), doc_with(p, lo)), {p: "widened"}, (p, lo, hi))
                    self.assertEqual(kinds(doc_with(p, lo), doc_with(p, hi)), {p: "narrowed"}, (p, hi, lo))
                self.assertEqual(kinds(doc_with(p, lo), doc_with(p, lo)), {}, (p, lo))

    def test_a_change_against_nothing_stored_is_judged_against_the_defaults(self):
        self.assertEqual(kinds(doc_with("lead.push.local", True), None), {"lead.push.local": "widened"})
        self.assertEqual(kinds(doc_with("lead.push.cloud", "branches"), {}), {"lead.push.cloud": "widened"})
        self.assertEqual(kinds(doc_with("branches.push_features", "when-shared"), None), {"branches.push_features": "widened"})
        self.assertEqual(kinds(doc_with("branches.push_develop", False), None), {"branches.push_develop": "narrowed"})
        self.assertEqual(kinds(doc_with("lead.push.merge", "never"), None), {"lead.push.merge": "narrowed"})
        self.assertEqual(kinds(doc_with("lead.push.release", "never"), None), {"lead.push.release": "narrowed"})
        self.assertEqual(kinds({}, doc_with("branches.push_develop", False)), {"branches.push_develop": "widened"})   # an unset of false
        self.assertEqual(kinds({}, doc_with("lead.push.local", True)), {"lead.push.local": "narrowed"})              # an unset of true

    def test_a_whole_object_is_judged_key_by_key(self):
        stored = {"lead": {"push": {"local": True, "cloud": "branches", "merge": "never"}}, "branches": {"push_features": "when-shared"}}
        new = {"lead": {"push": {"local": False, "merge": "ask"}}, "branches": {"push_features": "always", "push_develop": False}}
        self.assertEqual(kinds(new, stored), {"lead.push.local": "narrowed", "lead.push.cloud": "narrowed", "lead.push.merge": "widened",
                                              "branches.push_features": "widened", "branches.push_develop": "narrowed"})
        self.assertEqual(kinds({"lead": {"model": "x"}}, stored), {"lead.push.local": "narrowed", "lead.push.cloud": "narrowed",
                                                                  "lead.push.merge": "widened", "branches.push_features": "narrowed"})

    def test_the_branch_pattern(self):
        p = "lead.push.branch_pattern"
        self.assertEqual(kinds(doc_with(p, "agent/*"), None), {})
        self.assertEqual(kinds(doc_with(p, "agent/x-*"), doc_with(p, "agent/x-*")), {})
        for narrower in ("agent/x-*", "agent/build", "agent/"):
            self.assertEqual(kinds(doc_with(p, narrower), None), {p: "narrowed"}, narrower)
            self.assertEqual(kinds(doc_with(p, narrower), doc_with(p, "agent/*")), {p: "narrowed"}, narrower)
            self.assertEqual(kinds({}, doc_with(p, narrower)), {p: "widened"}, narrower)
            self.assertEqual(kinds(doc_with(p, "agent/*"), doc_with(p, narrower)), {p: "widened"}, narrower)
        self.assertEqual(kinds(doc_with(p, "agent/b-*"), doc_with(p, "agent/a-*")), {p: "widened"})     # two others cannot be compared
        self.assertEqual(kinds(doc_with(p, "agent/a"), doc_with(p, "agent/a-*")), {p: "widened"})
        for outside in ("*", "feature/*", "", 5, None, ["agent/*"]):
            self.assertEqual(kinds(doc_with(p, outside), None), {p: "widened"}, outside)

    def test_a_value_outside_its_order_is_widened_both_ways(self):
        for p, order in ORDERS.items():
            for outside in (1, 0, "true", None, [], {}, "sometimes", 1.0):
                if any(json.dumps(v) == json.dumps(outside) for v in order):
                    continue
                for inside in order:
                    self.assertEqual(kinds(doc_with(p, outside), doc_with(p, inside)), {p: "widened"}, (p, inside, outside))
                    self.assertEqual(kinds(doc_with(p, inside), doc_with(p, outside)), {p: "widened"}, (p, outside, inside))
                self.assertEqual(kinds(doc_with(p, outside), doc_with(p, outside)), {}, (p, outside))
        self.assertEqual(kinds(doc_with("lead.push.local", 1), doc_with("lead.push.local", True)), {"lead.push.local": "widened"})
        self.assertEqual(kinds(doc_with("lead.push.local", 0), None), {"lead.push.local": "widened"})

    def test_the_rows_carry_both_values(self):
        rows = G.push_changed(doc_with("lead.push.local", True), None)
        self.assertEqual([r[0] for r in rows], PATHS)
        self.assertEqual(rows[0], ("lead.push.local", False, True, "widened"))
        self.assertEqual(rows[6], ("branches.push_develop", True, True, "unchanged"))


class Command(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def put(self, name, content):
        path = os.path.join(self.d, name)
        with open(path, "w") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))
        return path

    def run_verb(self, *args):
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "gated_answers.py")] + list(args), capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr

    def test_push_policy_prints_one_line_of_canonical_json(self):
        f = self.put("a.json", {"lead": {"push": {"local": True, "vault_id": "vlt_a"}}, "branches": {"push_develop": False}})
        rc, out, err = self.run_verb("push-policy", f)
        self.assertEqual((rc, err), (0, ""))
        want = dict(DEFAULTS, **{"lead.push.local": True, "branches.push_develop": False})
        self.assertEqual(out, json.dumps(want, sort_keys=True, separators=(",", ":")) + "\n")
        rc, out, _ = self.run_verb("push-policy", self.put("h.json", {"lead": {"push": "x"}}))
        self.assertEqual(json.loads(out)["lead.push"], "x")

    def test_push_changed_prints_seven_rows_in_the_table_order(self):
        new = self.put("n.json", {"lead": {"push": {"local": True, "branch_pattern": "agent/x-*"}}, "branches": {"push_develop": False}})
        rc, out, err = self.run_verb("push-changed", new)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out, "lead.push.local\tfalse\ttrue\twidened\n"
                              "lead.push.cloud\t\"none\"\t\"none\"\tunchanged\n"
                              "lead.push.branch_pattern\t\"agent/*\"\t\"agent/x-*\"\tnarrowed\n"
                              "lead.push.merge\t\"ask\"\t\"ask\"\tunchanged\n"
                              "lead.push.release\t\"ask\"\t\"ask\"\tunchanged\n"
                              "branches.push_features\t\"never\"\t\"never\"\tunchanged\n"
                              "branches.push_develop\ttrue\tfalse\tnarrowed\n")
        stored = self.put("s.json", {"lead": {"push": {"local": True}}})
        rc, out, _ = self.run_verb("push-changed", new, stored)
        self.assertEqual(out.splitlines()[0], "lead.push.local\ttrue\ttrue\tunchanged")
        for line in out.splitlines():
            self.assertEqual(len(line.split("\t")), 4, line)

    def test_a_value_with_a_tab_or_a_newline_stays_on_its_row(self):
        new = self.put("n.json", {"lead": {"push": {"branch_pattern": "agent/\t\n\u2028x"}}})
        rc, out, _ = self.run_verb("push-changed", new)
        self.assertEqual(rc, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 7, out)
        self.assertEqual(lines[2], "lead.push.branch_pattern\t\"agent/*\"\t\"agent/\\t\\n\\u2028x\"\twidened")

    def test_a_missing_or_empty_stored_file_is_nothing_stored(self):
        new = self.put("n.json", {"lead": {"push": {"cloud": "branches"}}})
        empty = self.put("e.json", "")
        for stored in ([os.path.join(self.d, "missing.json")], ["/dev/null"], [empty], []):
            rc, out, err = self.run_verb("push-changed", new, *stored)
            self.assertEqual((rc, err), (0, ""), stored)
            self.assertEqual(out.splitlines()[1], "lead.push.cloud\t\"none\"\t\"branches\"\twidened", stored)

    def test_a_file_that_cannot_be_read_exits_2(self):
        good = self.put("g.json", {})
        bad = self.put("b.json", "{not json")
        binary = os.path.join(self.d, "x.json")
        with open(binary, "wb") as f:
            f.write(b"\xff\xfe{")
        missing = os.path.join(self.d, "missing.json")
        for args in (("push-policy", missing), ("push-policy", bad), ("push-policy", binary), ("push-policy", self.d),
                     ("push-changed", missing), ("push-changed", bad), ("push-changed", binary), ("push-changed", self.d),
                     ("push-changed", good, bad), ("push-changed", good, binary), ("push-changed", good, self.d),
                     ("push-policy", ""), ("push-changed", "")):
            rc, out, err = self.run_verb(*args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertTrue(err.startswith("qargi: the push answers cannot be read: "), (args, err))

    def test_a_wrong_use_exits_2_with_the_usage(self):
        good = self.put("g.json", {})
        for args in (("push-policy",), ("push-policy", good, good), ("push-changed",), ("push-changed", good, good, good)):
            rc, out, err = self.run_verb(*args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertIn("usage: gated_answers.py push-policy FILE | push-changed NEWFILE [STOREDFILE]", err, args)

    def test_the_owner_verbs_are_as_they_were(self):
        new = self.put("n.json", {"release": {"tag_sign": True}, "lead": {"push": {"local": True}}})
        rc, out, _ = self.run_verb("owner-changed", new)
        self.assertEqual((rc, out), (0, "release.tag_sign\n"))
        rc, out, err = self.run_verb("owner-policy")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("usage: gated_answers.py owner-policy FILE | owner-changed NEWFILE [STOREDFILE]", err)


if __name__ == "__main__":
    unittest.main()

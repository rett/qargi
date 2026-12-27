#!/usr/bin/env python3
"""The push answers (lib/gated_answers.py PUSH_ANSWERS): lead.push.local, lead.push.cloud, lead.push.branch_pattern, lead.push.merge,
lead.push.release, branches.push_features, branches.push_develop and branches.develop_deploys.

  table      the eight paths in their order, each with its default and the order of its values from the narrowest to the widest
  policy     the effective value is compared: an absent answer counts as its default, so does an answer under a holder that is not an
             object, and the holder is kept under its own name; credential_file, vault_id and every other answer are not among them
  changed    every step of every order is widened one way and narrowed the other; the branch pattern: equal is unchanged, a change away
             from agent/* is narrowed, any other change widened; a value outside its order is widened, from it and to it
  command    push-policy prints one line of canonical JSON, push-changed eight lines PATH<TAB>OLD<TAB>NEW<TAB>KIND in the table's order
             (a missing or empty stored file: nothing stored); a file that cannot be read exits 2
             push-text prints the lines a plan shows for these rows, under a changed one what its new value grants; push-flow what the flow pushes
  set        qargi project set and unset of a push answer: a widening is refused with the plan of the eight rows and the token as the last line
             of standard output (push-answer-unapproved, nothing stored); it applies with that token and the owner's words, and the audit lines
             project:set and project:push-grant both hold the words; a wrong token, another value, a stored value changed meanwhile, a plan with
             another narrowing and missing words are refused; a narrowing and a change of nothing are plain; whole lead and branches objects
             are judged key by key; a member run is refused both ways (member-lead-verb, exit 2)
  whole      project init, new and attach store no file that widens the push answers (none stored: the defaults), store a narrower one with
             a note, and refuse any change of them in a member run; attach --force keeps a stored grant
Offline; the verbs run on a scratch configuration and state. Run: python3 tests/test_push_answers.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
import gated_answers as G  # noqa: E402

PATHS = ["lead.push.local", "lead.push.cloud", "lead.push.branch_pattern", "lead.push.merge", "lead.push.release",
         "branches.push_features", "branches.push_develop", "branches.develop_deploys"]
DEFAULTS = {"lead.push.local": False, "lead.push.cloud": "none", "lead.push.branch_pattern": "agent/*", "lead.push.merge": "ask",
            "lead.push.release": "ask", "branches.push_features": "never", "branches.push_develop": True, "branches.develop_deploys": None}
ORDERS = {"lead.push.local": [False, True], "lead.push.cloud": ["none", "branches"], "lead.push.merge": ["never", "ask"],
          "lead.push.release": ["never", "ask"], "branches.push_features": ["never", "when-shared", "always"],
          "branches.push_develop": [False, True],
          "branches.develop_deploys": [True, None, False]}                  # narrowest first: yes asks, no answer asks, no lets the finish push without asking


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
    def test_the_eight_paths_their_defaults_and_orders(self):
        self.assertEqual(list(G.PUSH_ANSWERS), PATHS)
        for p in PATHS:
            default, order, about, grants = G.PUSH_ANSWERS[p]
            self.assertTrue(about)
            self.assertEqual(json.dumps(default), json.dumps(DEFAULTS[p]), p)
            if p == "lead.push.branch_pattern":
                self.assertIsNone(order)
                self.assertIsInstance(grants, str)
            else:
                self.assertEqual(json.dumps(list(order)), json.dumps(ORDERS[p]), p)
                self.assertIn(default, order, p)
                self.assertEqual(len(grants), len(order), p)                                  # one meaning for each value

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
        self.assertEqual([r[3] for r in G.push_changed({}, None)], ["unchanged"] * 8)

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

    def test_push_changed_prints_eight_rows_in_the_table_order(self):
        new = self.put("n.json", {"lead": {"push": {"local": True, "branch_pattern": "agent/x-*"}}, "branches": {"push_develop": False}})
        rc, out, err = self.run_verb("push-changed", new)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out, "lead.push.local\tfalse\ttrue\twidened\n"
                              "lead.push.cloud\t\"none\"\t\"none\"\tunchanged\n"
                              "lead.push.branch_pattern\t\"agent/*\"\t\"agent/x-*\"\tnarrowed\n"
                              "lead.push.merge\t\"ask\"\t\"ask\"\tunchanged\n"
                              "lead.push.release\t\"ask\"\t\"ask\"\tunchanged\n"
                              "branches.push_features\t\"never\"\t\"never\"\tunchanged\n"
                              "branches.push_develop\ttrue\tfalse\tnarrowed\nbranches.develop_deploys\tnull\tnull\tunchanged\n")
        stored = self.put("s.json", {"lead": {"push": {"local": True}}})
        rc, out, _ = self.run_verb("push-changed", new, stored)
        self.assertEqual(out.splitlines()[0], "lead.push.local\ttrue\ttrue\tunchanged")
        for line in out.splitlines():
            self.assertEqual(len(line.split("\t")), 4, line)

    def test_push_text_shows_the_rows_with_what_a_changed_answer_grants(self):
        def text(rows):
            r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "gated_answers.py"), "push-text"], input=rows, capture_output=True, text=True)
            return r.returncode, r.stdout
        _, rows, _ = self.run_verb("push-changed", self.put("n.json", {"lead": {"push": {"cloud": 7, "branch_pattern": "agent/x-*", "merge": "never"}}, "branches": {"push_features": "always"}}))
        self.assertEqual(text(rows), (0, """  lead.push.local: false (unchanged)
  lead.push.cloud: "none" -> 7 (widened)
      the cloud lead: a value qargi does not know
  lead.push.branch_pattern: "agent/*" -> "agent/x-*" (narrowed)
      the branches a lead with a grant is told to push: the ones this pattern matches (an instruction: only branch protection on origin enforces it)
  lead.push.merge: "ask" -> "never" (narrowed)
      the cloud lead's merge tool: not given to it
  lead.push.release: "ask" (unchanged)
  branches.push_features: "never" -> "always" (widened)
      feature branches: pushed by start, merge and sync
  branches.push_develop: true (unchanged)
  branches.develop_deploys: null (unchanged)
"""))
        for bad in ("", rows.split("\n", 1)[1], rows.replace("widened", "other", 1), rows.replace("\t7", "\t{", 1)):
            self.assertEqual(text(bad), (2, ""), bad)

    def test_push_flow_reads_the_two_answers_as_the_flow_does(self):
        no, yes = "develop: pushed by feature finish, under its plan and your rules for a finish (qargi help approvals)", "feature branches: pushed by start, merge and sync"
        for doc, want in (({}, "feature branches: not pushed by start, merge and sync (branches.push_features never); " + no),
                          ({"branches": "x"}, "feature branches: not pushed by start, merge and sync (branches.push_features never); " + no),
                          ({"branches": {"push_features": None, "push_develop": None}}, "feature branches: not pushed by start, merge and sync (branches.push_features never); " + no),
                          ({"branches": {"push_features": "sometimes", "push_develop": 0}}, "feature branches: not pushed by start, merge and sync (branches.push_features sometimes); " + no),
                          ({"branches": {"push_features": "always"}}, yes + " (branches.push_features always); " + no),
                          ({"branches": {"push_features": "when-shared", "push_develop": False}}, yes + " when origin already has the branch (branches.push_features when-shared); "
                           "develop: not pushed by feature finish (branches.push_develop false)")):
            self.assertEqual(self.run_verb("push-flow", self.put("f.json", doc)), (0, want + "\n", ""), doc)

    def test_a_value_with_a_tab_or_a_newline_stays_on_its_row(self):
        new = self.put("n.json", {"lead": {"push": {"branch_pattern": "agent/\t\n\u2028x"}}})
        rc, out, _ = self.run_verb("push-changed", new)
        self.assertEqual(rc, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), 8, out)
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


QARGI = os.path.join(ROOT, "bin", "qargi")
TOKEN_RE = re.compile(r"^plan token: ([0-9a-f]{12})", re.M)
WORDS = "yes, let the lead push agent branches"
COVER = ("qargi: the plan token or the approval given does not cover this change (both --plan and --approved are needed, and the token is for "
         "these values)")
GIT_ID = {"GIT_AUTHOR_NAME": "Example Author", "GIT_AUTHOR_EMAIL": "author@example.com", "GIT_COMMITTER_NAME": "Example Author",
          "GIT_COMMITTER_EMAIL": "author@example.com"}
# the detection of attach and new with the answers of PUSH_TEST_EXTRA (JSON) merged in: what detection finds holds no push answer, so this is
# the way a test brings one into the file those verbs store
WRAPPER = """import json, os, subprocess, sys
r = subprocess.run([sys.executable, "-I", %r] + sys.argv[1:], stdout=subprocess.PIPE, universal_newlines=True)
out = r.stdout
extra = os.environ.get("PUSH_TEST_EXTRA")
if r.returncode == 0 and sys.argv[1:2] == ["detect"] and extra:
    d = json.loads(out)
    def merge(a, b):
        for k, v in b.items():
            if isinstance(v, dict) and isinstance(a.get(k), dict):
                merge(a[k], v)
            else:
                a[k] = v
    merge(d["answers"], json.loads(extra))
    out = json.dumps(d)
sys.stdout.write(out)
sys.exit(r.returncode)
"""


class Verbs(unittest.TestCase):
    """qargi project set, unset, init, new and attach on a scratch configuration, run from a directory outside any run (the member check reads it)."""

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.env = dict(os.environ, QARGI_CONF=os.path.join(self.t, "c"), QARGI_STATE=os.path.join(self.t, "s"), HOME=os.path.join(self.t, "h"), **GIT_ID)
        os.makedirs(self.env["HOME"])
        self.member = dict(self.env, QARGI_MEMBER_RUN="1")
        tpl = self.q("project", "template", "demo")
        self.assertEqual(tpl.returncode, 0, tpl.stderr)
        self.template = json.loads(tpl.stdout)
        self.template["repo"]["url"] = "https://github.com/example/demo"
        self.write(os.path.join(self.t, "a.json"), self.template)
        r = self.q("project", "init", "demo", "--answers", os.path.join(self.t, "a.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.stored_path = os.path.join(self.t, "c", "projects", "demo.json")

    def q(self, *args, env=None, tool=QARGI):
        return subprocess.run([tool] + list(args), cwd=self.t, env=env or self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)

    @staticmethod
    def write(path, doc):
        with open(path, "w") as f:
            json.dump(doc, f, indent=2)

    def stored(self, path=None):
        with open(path or self.stored_path) as f:
            return json.load(f)

    def raw(self):
        with open(self.stored_path, "rb") as f:
            return f.read()

    def put(self, **answers):
        """Store ANSWERS (top-level keys) directly, as the owner's earlier approved sets would have."""
        doc = self.stored()
        doc.update(answers)
        self.write(self.stored_path, doc)

    def audit(self):
        try:
            with open(os.path.join(self.t, "s", "audit.log")) as f:
                return [json.loads(line) for line in f.read().split("\n") if line]      # not splitlines: a value may hold U+2028
        except FileNotFoundError:
            return []

    def token(self, r):
        return TOKEN_RE.search(r.stdout).group(1)

    def refused(self, verb, path, *args):
        """The widening is refused with the plan of the eight rows, the code and a token as the last line of standard output; nothing is stored
        and no audit line written. Returns the result."""
        before, lines = self.raw(), len(self.audit())
        r = self.q("project", verb, "demo", path, *args)
        self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
        self.assertTrue(r.stderr.startswith("qargi: push-answer-unapproved: %s would widen the push answers of demo (" % path), r.stderr)
        self.assertIn("); a widening takes a plan token and the owner's words; nothing changed\n", r.stderr)
        out = r.stdout.splitlines()
        self.assertEqual(out[0], "plan: project %s demo %s changes the push answers of demo (what is pushed to origin without the owner being asked "
                                 "each time):" % (verb, path))
        rows = [line for line in out[1:-1] if not line.startswith("      ")]
        self.assertEqual([line.split(":")[0] for line in rows], ["  " + p for p in PATHS])
        self.assertEqual(len(out), 10 + sum(" -> " in line for line in rows), r.stdout)
        for n, line in enumerate(out[1:-1], 1):                                               # under each changed row, and nowhere else, what its new value grants
            if line in rows:
                m = re.match(r"  (\S+): .* -> (.*) \((?:widened|narrowed)\)$", line)
                self.assertEqual(out[n + 1] if out[n + 1].startswith("      ") else None, "      " + G.push_meaning(m[1], json.loads(m[2])) if m else None, r.stdout)
        self.assertTrue(TOKEN_RE.match(out[-1]), r.stdout)
        self.assertEqual(self.raw(), before)
        self.assertEqual(len(self.audit()), lines)
        return r

    def test_a_widening_is_refused_with_the_eight_rows_and_applies_with_the_token_and_the_words(self):
        r = self.refused("set", "lead.push.local", "true")
        self.assertEqual(r.stdout.splitlines()[1:10], [
            "  lead.push.local: false -> true (widened)",
            "      the session leading: may push the branches of lead.push.branch_pattern and open pull requests without asking; each merge and each release still needs the "
            "owner's word (the pattern is an instruction: only branch protection on origin enforces it)", '  lead.push.cloud: "none" (unchanged)',
            '  lead.push.branch_pattern: "agent/*" (unchanged)', '  lead.push.merge: "ask" (unchanged)', '  lead.push.release: "ask" (unchanged)',
            '  branches.push_features: "never" (unchanged)', "  branches.push_develop: true (unchanged)", "  branches.develop_deploys: null (unchanged)"])
        t = self.token(r)
        self.assertEqual(r.stdout.splitlines()[10], "plan token: %s   (apply with: qargi project set demo lead.push.local VALUE --plan %s --approved "
                                                   "\"<the owner's words>\")" % (t, t))
        self.assertEqual(r.stderr, "qargi: push-answer-unapproved: lead.push.local would widen the push answers of demo (lead.push.local); a widening "
                                   "takes a plan token and the owner's words; nothing changed\n")
        # the token is of the project, the path and the eight rows shown (answer, old and new value), and the plan record keeps those lines
        rows = "".join("%s\t%s\t%s\n" % (p, G._json(old), G._json(new)) for p, old, new, _ in G.push_changed(doc_with("lead.push.local", True), self.stored()))
        self.assertEqual(t, hashlib.sha256(("demo\nlead.push.local\n" + rows).encode()).hexdigest()[:12])
        with open(os.path.join(self.t, "s", "plans", t + ".json")) as f:
            rec = json.load(f)
        self.assertEqual((rec["verb"], rec["target"]), ("project set", {"project": "demo", "object": "lead.push.local"}))
        self.assertEqual([(b["label"], len(b["lines"])) for b in rec["basis"]], [("project", 1), ("path", 1), ("push-answers", 8)])
        r = self.q("project", "set", "demo", "lead.push.local", "true", "--plan", t, "--approved", WORDS)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = r.stdout.splitlines()
        self.assertTrue(out[0].startswith("demo: lead.push.local = true"), r.stdout)
        self.assertEqual(out[1:], ["was: (not set)", "push answers of demo: widened with the owner's words (lead.push.local false -> true); "
                                                     "audit line project:push-grant"])
        self.assertIs(self.stored()["lead"]["push"]["local"], True)
        sha = hashlib.sha256(json.dumps(G.push_policy(self.stored()), sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]
        a, b = self.audit()[-2:]
        self.assertEqual((a["verb"], a["approved"]), ("project:set", WORDS))
        self.assertEqual((b["verb"], b["approved"], b["detail"]),
                         ("project:push-grant", WORDS, "demo lead.push.local (policy %s: lead.push.local false -> true)" % sha))

    def test_the_token_covers_the_rows_and_needs_the_words(self):
        self.put(lead={"push": {"merge": "never"}})
        same = '{"local": true, "merge": "never"}'
        t = self.token(self.refused("set", "lead.push", same))
        for value, more in ((same, ("--plan", t)),                                           # no words
                            (same, ("--approved", WORDS)),                                   # no token
                            (same, ("--plan", t, "--approved", "")),                         # empty words
                            (same, ("--plan", "000000000000", "--approved", WORDS)),         # a wrong token
                            ('{"local": true, "merge": "never", "release": "never"}', ("--plan", t, "--approved", WORDS)),   # another narrowing moved in
                            ('{"local": true, "merge": "ask"}', ("--plan", t, "--approved", WORDS))):                        # another value
            r = self.refused("set", "lead.push", value, *more)
            self.assertIn(COVER, r.stderr, (value, more))
            if value == same:
                self.assertEqual(self.token(r), t, more)
            else:
                self.assertNotEqual(self.token(r), t, value)
        self.put(lead={"push": {"merge": "never", "release": "never"}})      # a stored value changed meanwhile: other rows, another token
        r = self.refused("set", "lead.push", same, "--plan", t, "--approved", WORDS)
        self.assertIn('  lead.push.release: "never" -> "ask" (widened)\n      releases by a lead: nothing reads this answer yet: no lead gets a release tool, and each release '
                      "takes its own approval\n", r.stdout)
        self.assertNotEqual(self.token(r), t)
        r = self.q("project", "set", "demo", "lead.push", same, "--plan", self.token(r), "--approved", WORDS)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("push answers of demo: widened with the owner's words (lead.push.local false -> true, lead.push.release \"never\" -> \"ask\"); "
                      "audit line project:push-grant", r.stdout.splitlines())

    def test_a_narrowing_and_a_change_of_nothing_are_plain(self):
        self.put(lead={"push": {"local": True, "cloud": "none"}}, branches={"push_features": "always"})
        r = self.q("project", "set", "demo", "lead.push.local", "false")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("plan token:", r.stdout)
        self.assertEqual(r.stdout.splitlines()[1:], ["was: true", "push answers of demo: narrower (lead.push.local true -> false); a narrowing takes no plan token"])
        last = self.audit()[-1]
        self.assertEqual((last["verb"], last["approved"]), ("project:set", ""))
        for path, value in (("branches.push_features", "when-shared"), ("branches.push_develop", "false"), ("lead.push.merge", "never"),
                            ("lead.push.branch_pattern", "agent/x-*")):
            r = self.q("project", "set", "demo", path, value)
            self.assertEqual(r.returncode, 0, (path, r.stderr))
            self.assertRegex(r.stdout.splitlines()[-1], r"^push answers of demo: narrower \(%s .* -> .*\); a narrowing takes no plan token$" % re.escape(path))
        r = self.q("project", "set", "demo", "lead.push.release", "ask", "--plan", "000000000000", "--approved", "x")   # the options are no usage error here
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[1:], ["was: (not set)"])                                             # nothing of the push answers changed
        self.assertEqual([a["verb"] for a in self.audit()].count("project:push-grant"), 0)
        r = self.refused("unset", "lead.push")        # it would put merge and the branch pattern back to their wider defaults
        self.assertIn('  lead.push.merge: "never" -> "ask" (widened)', r.stdout.splitlines())
        self.put(lead={"push": {"local": True, "cloud": "none"}})
        r = self.q("project", "unset", "demo", "lead.push")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "push answers of demo: narrower (lead.push.local true -> false); a narrowing takes no plan token")
        r = self.q("project", "set", "demo", "budget_cents", "600")
        self.assertEqual((r.returncode, len(r.stdout.splitlines())), (0, 2), (r.stdout, r.stderr))    # another answer: the two lines of before

    def test_unset_of_push_develop_false_is_a_widening(self):
        self.put(branches={"push_develop": False})
        r = self.refused("unset", "branches.push_develop")
        self.assertIn("  branches.push_develop: false -> true (widened)", r.stdout.splitlines())
        t = self.token(r)
        self.assertEqual(r.stdout.splitlines()[-1], "plan token: %s   (apply with: qargi project unset demo branches.push_develop --plan %s --approved "
                                                    "\"<the owner's words>\")" % (t, t))
        r = self.q("project", "unset", "demo", "branches.push_develop", "--plan", t, "--approved", WORDS)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("push_develop", self.stored().get("branches", {}))
        a, b = self.audit()[-2:]
        self.assertEqual((a["verb"], a["approved"], b["verb"], b["approved"]), ("project:unset", WORDS, "project:push-grant", WORDS))
        self.assertTrue(b["detail"].startswith("demo branches.push_develop (policy "), b["detail"])

    def test_the_set_up_answer_yes_is_plain_and_every_way_from_yes_or_to_no_takes_the_words(self):
        """branches.develop_deploys: true asks more, so it is plain; false, and the unset of true, let a finish push without asking."""
        p = "branches.develop_deploys"
        r = self.refused("set", p, "false")
        self.assertIn("  branches.develop_deploys: null -> false (widened)\n      a push of develop: deploys and publishes nothing, so feature finish pushes develop "
                      "without asking you while its other conditions hold\n", r.stdout)
        no = self.token(r)
        r = self.q("project", "set", "demo", p, "true")
        self.assertEqual((r.returncode, self.stored()["branches"]), (0, {"develop_deploys": True}), r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "push answers of demo: narrower (branches.develop_deploys null -> true); a narrowing takes no plan token")
        self.refused("set", p, "false", "--plan", no, "--approved", WORDS)                       # the plan from no answer to no is not the one from yes to no
        self.refused("set", "branches", "{}")
        r = self.refused("unset", p)
        self.assertIn("  branches.develop_deploys: true -> null (widened)", r.stdout.splitlines())
        r = self.q("project", "set", "demo", p, "false", "--plan", self.token(self.refused("set", p, "false")), "--approved", WORDS)
        self.assertEqual((r.returncode, self.stored()["branches"]), (0, {"develop_deploys": False}), r.stderr)
        self.assertEqual((self.audit()[-1]["verb"], self.audit()[-1]["approved"]), ("project:push-grant", WORDS))
        r = self.q("project", "unset", "demo", p)
        self.assertEqual((r.returncode, self.stored().get("branches", {})), (0, {}), r.stderr)
        for value in ('"no"', "null", "0"):
            r = self.q("project", "set", "demo", p, value)
            self.assertNotEqual(r.returncode, 0, value)
            self.assertIn("branches.develop_deploys: true (a push of develop deploys", r.stdout + r.stderr, value)
        for verb in (("set", "demo", p, "true"), ("set", "demo", p, "false"), ("unset", "demo", p)):
            r = self.q("project", *verb, env=self.member)
            self.assertEqual(r.returncode, 2, (verb, r.stdout, r.stderr))
        self.assertEqual(self.stored().get("branches", {}), {})

    def test_whole_lead_and_branches_objects_are_judged_key_by_key(self):
        self.refused("set", "lead", '{"push": {"local": true}, "context_window": null}')
        self.refused("set", "branches", '{"push_features": "always"}')
        self.put(lead={"push": {"local": True}, "context_window": None}, branches={"push_features": "when-shared", "delete_merged": "local"})
        r = self.q("project", "set", "demo", "lead", '{"context_window": null}')       # leaves the stored grant out: narrows it
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "push answers of demo: narrower (lead.push.local true -> false); a narrowing takes no plan token")
        r = self.refused("set", "branches", '{"push_features": "always", "delete_merged": "local"}')
        self.assertIn('  branches.push_features: "when-shared" -> "always" (widened)', r.stdout.splitlines())
        r = self.q("project", "set", "demo", "branches", '{"delete_merged": "local+remote"}')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], 'push answers of demo: narrower (branches.push_features "when-shared" -> "never"); a narrowing takes no plan token')

    def test_a_member_run_changes_no_push_answer_either_way(self):
        self.put(lead={"push": {"local": True}})
        before = self.raw()
        for path, value in (("lead.push.local", "false"), ("lead.push.local", "true"), ("lead", '{"push": {"local": true}}'),
                            ("branches.push_develop", "false"), ("branches", "{}"), ("lead.push.credential_file", '""')):
            r = self.q("project", "set", "demo", path, value, env=self.member)
            self.assertEqual(r.returncode, 2, (path, r.stdout, r.stderr))
            self.assertIn("qargi: project set of %s is not available in a member run: it changes what is pushed to origin without the owner being "
                          "asked; propose the value in your report\n" % path, r.stderr)
            self.assertIn("qargi: refused [member-lead-verb] a member may not run this verb", r.stderr)
            self.assertIn('"code":"member-lead-verb","exit":2,"verb":"project set","project":"demo"', r.stderr)
            self.assertNotIn("plan token:", r.stdout)
        r = self.q("project", "unset", "demo", "lead.push.local", env=self.member)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(self.raw(), before)
        r = self.q("project", "set", "demo", "lead.context_window", "null", env=self.member)   # not a push answer: as before
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_init_stores_no_wider_file_and_a_narrower_one_with_a_note(self):
        f = os.path.join(self.t, "w.json")
        doc = self.stored()
        for wider in ({"lead": {"push": {"local": True}}}, {"branches": {"push_features": "when-shared"}},
                      {"lead": {"push": {"branch_pattern": "agent/*", "cloud": "none", "merge": "ask", "release": "ask", "local": True}}}):
            self.write(f, dict(doc, **wider))
            before = self.raw()
            r = self.q("project", "init", "demo", "--answers", f, "--force")
            self.assertEqual(r.returncode, 1, (wider, r.stdout, r.stderr))
            self.assertIn("qargi: push-answer-unapproved: the answers would widen ", r.stderr)
            self.assertIn("which no whole answers file stores: hold the push answers as they are stored or narrower (out of the file when none is stored), "
                          "and widen them after with qargi project set demo PATH VALUE, which takes a plan token and the owner's words; nothing stored", r.stderr)
            self.assertEqual(self.raw(), before)
        self.write(f, dict(self.template, project="fresh", lead={"push": {"local": True}}))
        r = self.q("project", "init", "fresh", "--answers", f)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("qargi: push-answer-unapproved: the answers would widen lead.push.local of fresh (what is pushed to origin", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.t, "c", "projects", "fresh.json")))
        self.put(lead={"push": {"local": True}, "context_window": None})
        self.write(f, dict(doc, lead={"push": {"local": False}, "context_window": None}))
        before = self.raw()
        r = self.q("project", "init", "demo", "--answers", f, "--force", env=self.member)       # a member: any change, either way
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("qargi: project init of demo is not available in a member run: it changes what is pushed to origin without the owner being asked "
                      "(lead.push.local true -> false)", r.stderr)
        self.assertIn("[member-lead-verb]", r.stderr)
        self.assertEqual(self.raw(), before)
        r = self.q("project", "init", "demo", "--answers", f, "--force")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("note: the answers narrow the push answers of demo (lead.push.local true -> false)", r.stdout.splitlines())
        self.assertIs(self.stored()["lead"]["push"]["local"], False)
        self.write(f, self.stored())                                                              # as stored: no note, and a member may
        r = self.q("project", "init", "demo", "--answers", f, "--force", env=self.member)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("push answers", r.stdout)

    def tool(self):
        """A scratch copy of the tool whose attach.py adds the answers of PUSH_TEST_EXTRA to what detect finds."""
        tool = os.path.join(self.t, "tool")
        os.makedirs(os.path.join(tool, "lib"))
        for name in os.listdir(ROOT):
            if name not in ("bin", "lib", ".git"):
                os.symlink(os.path.join(ROOT, name), os.path.join(tool, name))
        shutil.copytree(os.path.join(ROOT, "bin"), os.path.join(tool, "bin"), symlinks=True)
        for name in os.listdir(LIB):
            if name != "attach.py":
                os.symlink(os.path.join(LIB, name), os.path.join(tool, "lib", name))
        with open(os.path.join(tool, "lib", "attach.py"), "w") as f:
            f.write(WRAPPER % os.path.join(LIB, "attach.py"))
        return os.path.join(tool, "bin", "qargi")

    def repo(self, name):
        path = os.path.join(self.t, name)
        subprocess.run(["git", "init", "-q", "-b", "main", path], check=True, env=self.env)
        with open(os.path.join(path, "README"), "w") as f:
            f.write("x\n")
        subprocess.run(["git", "-C", path, "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", path, "commit", "-q", "-m", "one"], check=True, env=self.env)
        return path

    def test_attach_stores_no_wider_file_and_keeps_a_stored_grant(self):
        qt, repo = self.tool(), self.repo("repo")
        afp = os.path.join(self.t, "c", "projects", "afp.json")

        def attach(extra, *more, env=None):
            e = dict(env or self.env, PUSH_TEST_EXTRA=json.dumps(extra))
            args = ("project", "attach", repo, "--name", "afp", "--url", "https://github.com/example/afp") + more
            r = self.q(*args, env=e, tool=qt)
            self.assertEqual(r.returncode, 0, r.stderr)
            return self.q(*args, "--plan", self.token(r), "--approved", "go", env=e, tool=qt)
        r = attach({"lead": {"push": {"local": True}}})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("qargi: push-answer-unapproved: the answers would widen lead.push.local of afp", r.stderr)
        self.assertFalse(os.path.exists(afp))
        r = attach({"branches": {"push_develop": False}}, env=self.member)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("[member-lead-verb]", r.stderr)
        self.assertFalse(os.path.exists(afp))
        r = attach({"branches": {"push_develop": False}})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("note: the answers narrow the push answers of afp (branches.push_develop true -> false)", r.stdout.splitlines())
        doc = self.stored(afp)
        doc["lead"] = {"push": {"local": True}}
        doc["branches"] = {"push_features": "always"}
        self.write(afp, doc)
        r = attach({}, "--force")                                   # --force keeps the stored grant, which is no widening
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(G.push_policy(self.stored(afp)), G.push_policy(doc))
        self.assertNotIn("push answers", r.stdout)
        r = attach({}, "--force", env=self.member)                  # nothing of them changes: a member is not refused for them
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_no_way_to_store_a_project_turns_develop_deploys_loose_and_the_question_comes_once(self):
        """branches.develop_deploys: init, init --force, attach, attach --force, and init after a removal store no `no` without the owner's words, keep a stored
        answer or ask more; each ends with the set-up question once while there is no answer, and without it when there is one."""
        f, qt, repo = os.path.join(self.t, "w.json"), self.tool(), self.repo("repo")
        subprocess.run(["git", "-C", repo, "branch", "develop"], check=True, env=self.env)
        ask = "deploy or publish anything"

        def init(value, *more):
            self.write(f, dict(self.template, **({} if value is None else {"branches": {"develop_deploys": value}})))
            return self.q("project", "init", "demo", "--answers", f, *more)

        def attach(value, *more):
            e = dict(self.env, PUSH_TEST_EXTRA=json.dumps({} if value is None else {"branches": {"develop_deploys": value}}))
            args = ("project", "attach", repo, "--name", "afp", "--url", "https://github.com/example/afp") + more
            r = self.q(*args, env=e, tool=qt)
            self.assertEqual(r.returncode, 0, r.stderr)
            return self.q(*args, "--plan", self.token(r), "--approved", "go", env=e, tool=qt), r
        for value in (None, True, False):
            self.put(branches={} if value is None else {"develop_deploys": value})
            for new in (None, True, False):
                before, looser = self.raw(), {True: 0, None: 1, False: 2}[new] > {True: 0, None: 1, False: 2}[value]
                r = init(new, "--force")
                self.assertEqual(r.returncode, 1 if looser else 0, (value, new, r.stdout, r.stderr))
                self.assertEqual(r.stdout.count(ask), 1 if new is None and not looser else 0, (value, new, r.stdout))
                if looser:
                    self.assertIn("push-answer-unapproved", r.stderr)
                    self.assertEqual(self.raw(), before)
                self.put(branches={} if value is None else {"develop_deploys": value})
        afp = os.path.join(self.t, "c", "projects", "afp.json")
        self.assertEqual(attach(False)[0].returncode, 1)
        self.assertFalse(os.path.exists(afp))
        done, plan = attach(None)
        self.assertEqual((done.returncode, done.stdout.count(ask), plan.stdout.count(ask)), (0, 1, 1), done.stdout)
        for value in (True, False):
            doc = self.stored(afp)
            doc["branches"] = {"develop_deploys": value}
            self.write(afp, doc)
            done, plan = attach(None, "--force")
            self.assertEqual((done.returncode, done.stdout.count(ask), plan.stdout.count(ask), self.stored(afp)["branches"]["develop_deploys"]), (0, 0, 0, value), done.stdout + done.stderr)
        self.put(branches={"develop_deploys": True})                       # removed and stored again
        r = self.q("project", "remove", "demo")
        r = self.q("project", "remove", "demo", "--plan", self.token(r), "--approved", "go")
        self.assertEqual((r.returncode, os.path.exists(self.stored_path)), (0, False), r.stdout + r.stderr)
        r = init(False)
        self.assertEqual((r.returncode, os.path.exists(self.stored_path)), (1, False), r.stdout + r.stderr)
        r = init(None)
        self.assertEqual((r.returncode, r.stdout.count(ask), self.stored().get("branches", {})), (0, 1, {}), r.stdout + r.stderr)

    def test_new_stores_no_wider_file(self):
        qt = self.tool()

        def new(name, extra, env=None):
            e = dict(env or self.env, PUSH_TEST_EXTRA=json.dumps(extra))
            args = ("project", "new", name, "--dir", os.path.join(self.t, name), "--url", "https://github.com/example/" + name)
            r = self.q(*args, env=e, tool=qt)
            self.assertEqual(r.returncode, 0, r.stderr)
            return self.q(*args, "--plan", self.token(r), "--approved", "go", env=e, tool=qt)
        r = new("wide", {"branches": {"push_features": "always"}})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("qargi: push-answer-unapproved: the answers would widen branches.push_features of wide", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.t, "c", "projects", "wide.json")))
        r = new("memb", {"lead": {"push": {"merge": "never"}}}, env=self.member)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("[member-lead-verb]", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.t, "c", "projects", "memb.json")))
        r = new("narrow", {"lead": {"push": {"merge": "never"}}})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('note: the answers narrow the push answers of narrow (lead.push.merge "ask" -> "never")', r.stdout.splitlines())
        self.assertEqual(self.stored(os.path.join(self.t, "c", "projects", "narrow.json"))["lead"]["push"]["merge"], "never")

    def test_the_catalogue_names_the_code_and_the_verbs_print_it(self):
        import refusal
        e = refusal.load(ROOT)["codes"]["push-answer-unapproved"]
        self.assertEqual((e["class"], e["exit"], e["status"], e["fields"]), ("project-rule", 1, "live", {}))
        self.assertEqual({v for site in e["sites"] for v in site["verbs"]}, {"project set", "project unset", "project init", "project new", "project attach"})
        with open(os.path.join(LIB, "project.sh")) as f:
            self.assertIn("qargi: push-answer-unapproved:", f.read())


if __name__ == "__main__":
    unittest.main()

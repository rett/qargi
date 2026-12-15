#!/usr/bin/env python3
"""The contract of the lead seat (docs/reference/lead-seat.md) and the skeleton of its tests.

The seat is not built. `Seat` holds one test per rule of the contract, named after the rule (test_R7_...), with a docstring that
states the rule and the observable the test will check, and skipped with the reason "seat not built: R7": the builder of a slice
removes the skip of the rules the slice satisfies and writes the body.

`Contract` runs today and keeps the two in step: the rules are numbered from 1 without a gap and each once (a rule added in a
later revision takes the next number and stands in the section of its subject, so the numbers are not in page order; a rule that
is dropped keeps its number, marked withdrawn, and its test), each has exactly one test and every test names a rule, each rule
states its refusal, every reference to a rule or a point names one that exists, every point marked OPEN is listed at the end with
what is proposed and an alternative, every point that was decided is listed with the rule that states the decision and is open
nowhere, the contract names no path outside its roots except the fixed owner trust file (OWNER_SIGNERS), and what the design's
first wave has not produced is listed, each thing with a wave, until it exists (NOT_PRODUCED).
It also holds the page to what it says it guarantees: the outside proof of `qargi host` states what it shows and against whom (a
guard rail, with the limits that make it one) and its one test switch is named and honoured only under a home of its own, and
what a sandbox never holds, and what it can write, are conditions of the supervising layer, each with the checks that the
layer's qualification of a sandbox makes from inside. The page's other statements that can be read from its text are held too:
the projection has every field the gate compares, a spool envelope names its transfer and S2 and S6 match it, every kind of
envelope has a size limit and the store a file for it or the statement that intake keeps no copy, the archive of open runs
opens regular files only and has a limit for a transfer, what the broker may read below a role's state root is the registry
of its open runs and the run folders, only while no unit of the role exists, and the claim that nothing that authorizes is
carried is about what qargi writes, lead-stated text never being read as an approval. Since the owner's ruling on R101 it also
holds the page to that ruling: a key is in a sandbox only when nothing outside acts on its signature alone (the grantee key
allowed, the marshal key, the relay's key, any key of a trust set and any hosting token barred), and a managed lead pushes by a
request that the relay checks outside every sandbox, with the request, the result, the exits of a verb that waits and the relay's
checks written out. O19 covers qargi.remote-checks/1 and qargi.remote-owner-signers/1 (R104), including missing required
checks and invalid records. R105 to R108 cover qargi.push-request/1, qargi.push-ack/1 and qargi.push-result/1, retention,
retry after a lost result, the broker's seat record and the mirror scan. The relay codes and check ids in R106 are
checked against the push-refused entry of lib/refusals.json and the intake codes of R32 and R105 against R70.
Offline. Run: python3 tests/test_seat_contract.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT = os.path.join(ROOT, "docs", "reference", "lead-seat.md")
NOT_BUILT = "seat not built: R%d"
WITHDRAWN = "withdrawn: R%d"

# A path the contract names starts at one of its three roots: the state root, the config root and the authority root. The authority
# store is a third root, outside the other two, for good: the lead decided the point that asked where it lives (O1 of the contract).
ROOTS = ("$STATE", "$CONF", "$AUTH")
# R104 names the existing trust root to distinguish it from the published copy of OWNER_SIGNERS.
OWNER_SIGNERS = "/etc/qargi/owner_signers"
# The two directories whose location the seat marker (below the config root) records: named by their field, not by a path.
RECORDED = ("<assignment_dir>", "<projection_dir>")
# The locations the assignment declares, named by their field too. A sandbox can write the first two, and the contract refuses every
# recorded path that overlaps them (R89): so the assignment has to name the state root of the role beside its clone.
DECLARED = ("<clone>", "<state_root>", "<mirror>")
# The one path the contract names below a declared location: the file in which the supervising layer records its placeholders (R99).
BELOW_DECLARED = ("<clone>/.git/info/exclude",)
# What the design's first wave was to produce and what does not exist yet. The contract names these files in one section only, the
# one that lists them as not yet produced and proposes the wave for each; a file that is produced leaves this list and that table.
RECONCILIATION = "## Reconciliation with the design's wave 0 (task F)"
NOT_PRODUCED = ("docs/reference/lead-seat-records.md", "docs/reference/lead-seat-projection.md", "docs/reference/lead-refusals.md",
                "docs/reference/handoff-note.md", "docs/reference/lead-readback.md", "docs/reference/lead-render-manifest.md",
                "lib/seat-records.json")
# What exists from other work: the file exists, the section still names it, says it is not task F's, and says which of its codes are still to come.
PRODUCED_IN_PART = ("lib/refusals.json",)
# The three things the design asks of that wave that are no file of their own.
NOT_PRODUCED_PARTS = ("the render manifest (3.9)", "the module interfaces (3.11)", "the full transition table (3.2)")

RULE = re.compile(r"^\*\*R(\d+)\*\*", re.M)
SCHEMA_ID = re.compile(r"^qargi[.-][a-z-]+/\d+$")
# Names with a slash that are no location on a host, so no root applies to them: a ref of the repository (refs/heads/develop,
# refs/qargi/*), the record format and ssh namespace check-record/1, and the trust file .check-record/allowed_signers, which git
# reads from a commit of the repository and nobody opens by a path. The rules of a push request (R104 to R108) name all three.
NOT_A_PATH = re.compile(r"^(refs/[\w./*-]+|check-record/\d+|\.check-record/allowed_signers)$")
REPO_FILE = re.compile(r"^(lib|bin|tests|docs)/[\w./-]+$")
FENCE = re.compile(r"^```.*?^```[ \t]*$", re.M | re.S)
OPEN_HEADING = "## Open points"
DECIDED_HEADING = "## Decided points"


def contract():
    with open(CONTRACT, encoding="utf-8") as f:
        return f.read()


def rule_numbers(text):
    """The numbers of the rules, in the order they are defined (a rule is a paragraph that starts with **Rn**)."""
    return [int(n) for n in RULE.findall(text)]


def withdrawn_numbers(text):
    """The numbers of the rules that a later revision dropped: such a rule keeps its number in a paragraph that starts
    **Rn** (withdrawn), so no number is ever used for two rules."""
    return {int(n) for n in re.findall(r"^\*\*R(\d+)\*\* \(withdrawn\)", text, re.M)}


def rule_blocks(text):
    """{number: the text of the rule}: from its **Rn** to the next rule or the next heading."""
    starts = [(m.start(), int(m.group(1))) for m in RULE.finditer(text)]
    out = {}
    for i, (at, n) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(text)
        head = re.search(r"^#{1,6} ", text[at:end], re.M)
        out[n] = text[at:at + head.start()] if head else text[at:end]
    return out


def open_marks(text):
    """The open points marked in the body: [OPEN On] anywhere before the list at the end."""
    return set(re.findall(r"\[OPEN (O\d+)\]", text.partition(OPEN_HEADING)[0]))


def open_items(text):
    """{On: the text of its item} of the list under the heading at the end."""
    tail = text.partition(OPEN_HEADING)[2]
    parts = re.split(r"^- \*\*(O\d+)\*\*", tail, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def section(text, heading):
    """The text under a `## ` heading, up to the next one; empty when the page has no such heading."""
    _, found, tail = text.partition("\n" + heading + "\n")
    return tail.split("\n## ", 1)[0] if found else ""


def subsection(text, heading):
    """The text under a `### ` heading, up to the next heading of any level; empty when the page has no such heading."""
    _, found, tail = text.partition("\n" + heading + "\n")
    return re.split(r"\n#{1,6} ", tail, maxsplit=1)[0] if found else ""


def squash(text):
    """The text on one line with single spaces: a phrase of the page may run over a line break."""
    return " ".join(text.split())


def fenced_json(block):
    """The first fenced json example of a rule, parsed; None when the rule has none."""
    m = re.search(r"^```json\n(.*?)\n```", block, re.M | re.S)
    return json.loads(m.group(1)) if m else None


def decided_items(text):
    """{On: the text of its item} of the list of the points that were open in an earlier revision and are decided."""
    parts = re.split(r"^- \*\*(O\d+)\*\*", section(text, DECIDED_HEADING), flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts), 2)}


def named_paths(text):
    """Every word with a slash that the contract writes as code: the words of its code spans (a span may run over a line break) and
    the quoted strings of its fenced blocks."""
    fences = FENCE.findall(text)
    prose = FENCE.sub("", text)
    words = []
    for span in re.findall(r"`([^`]+)`", prose):
        words += span.split()
    for block in fences:
        words += re.findall(r'"([^"\n]*)"', block)
    return sorted({w.lstrip("\"'([{").rstrip("\"',;:)]}.") for w in words if "/" in w})


def outside_the_roots(word, not_produced=()):
    """Why a named path is outside the roots, or None when it is inside (or is no path: a schema id, a file of this repository).
    NOT_PRODUCED names the files of this repository that the text may name although they do not exist."""
    if SCHEMA_ID.match(word) or NOT_A_PATH.match(word):
        return None
    if REPO_FILE.match(word):
        return None if os.path.exists(os.path.join(ROOT, word)) or word in not_produced else "names a file this repository does not have"
    if word == OWNER_SIGNERS or word.startswith(tuple(r + "/" for r in ROOTS + RECORDED)) or word in BELOW_DECLARED:
        return None
    return "starts at no root of the contract"


def rule_tests():
    """{rule number: [names of the tests of Seat for it]} from the test names (test_R7_...)."""
    out = {}
    for name in dir(Seat):
        m = re.match(r"test_R(\d+)_\w+$", name)
        if m:
            out.setdefault(int(m.group(1)), []).append(name)
    return out


def seat_doc(n):
    """The docstring of the test of rule n in Seat on one line: what that test will check once the rule is built."""
    return squash(getattr(Seat, rule_tests()[n][0]).__doc__ or "")


class Contract(unittest.TestCase):
    """What must hold today, before any rule is built."""

    @classmethod
    def setUpClass(cls):
        cls.text = contract()
        cls.numbers = rule_numbers(cls.text)

    def test_the_rules_are_numbered_from_one_without_a_gap_and_each_once(self):
        self.assertGreater(len(self.numbers), 0, "the contract defines no rule")
        # not in page order: a rule added in a later revision stands in the section of its subject, with the next number
        self.assertEqual(sorted(self.numbers), list(range(1, len(self.numbers) + 1)))
        said = re.search(r"\*\*R1\*\* to \*\*R(\d+)\*\*", self.text)      # the page says how far its rules go
        self.assertEqual(int(said.group(1)), max(self.numbers), "the first section names the last rule")

    def test_every_rule_has_exactly_one_test_and_every_test_names_a_rule(self):
        tests = rule_tests()
        self.assertEqual(sorted(set(self.numbers) - set(tests)), [], "rules without a test")
        self.assertEqual(sorted(set(tests) - set(self.numbers)), [], "tests that name a rule the contract does not have")
        self.assertEqual({n: t for n, t in tests.items() if len(t) != 1}, {}, "rules with more than one test")
        stray = [n for n in dir(Seat) if n.startswith("test_") and not re.match(r"test_R\d+_\w+$", n)]
        self.assertEqual(stray, [], "a test of Seat is named after its rule: test_R7_...")

    def test_every_rule_test_is_skipped_for_its_rule_and_states_the_rule_and_the_observable(self):
        gone = withdrawn_numbers(self.text)
        for n, names in sorted(rule_tests().items()):
            fn = getattr(Seat, names[0])
            with self.subTest(rule=n):
                doc = " ".join((fn.__doc__ or "").split())
                self.assertTrue(doc.startswith("R%d: " % n), "the docstring starts with the rule: R%d: ..." % n)
                self.assertIn(" Observable: ", doc)
                why = getattr(fn, "__unittest_skip_why__", None) if getattr(fn, "__unittest_skip__", False) else None
                if n in gone:                # a withdrawn rule keeps its test, skipped for good
                    self.assertEqual(why, WITHDRAWN % n)
                elif why is not None:        # a built rule has no skip; an unbuilt one names its rule
                    self.assertEqual(why, NOT_BUILT % n)

    def test_every_rule_states_its_refusal(self):
        gone = withdrawn_numbers(self.text)      # a withdrawn rule refuses nothing: its paragraph says what replaced it
        missing = [n for n, block in sorted(rule_blocks(self.text).items()) if n not in gone and "Refusal:" not in block]
        self.assertEqual(missing, [], "rules that do not say what a violation is refused with")

    def test_every_reference_names_a_rule_or_a_point_that_exists(self):
        known = set(self.numbers)
        cited = {int(n) for n in re.findall(r"\bR(\d+)\b", self.text)}
        self.assertEqual(sorted(cited - known), [], "the contract cites rules it does not define")
        points = set(open_items(self.text)) | set(decided_items(self.text))      # a point is listed as open or as decided
        cited_points = set(re.findall(r"\bO(\d+)\b", self.text))
        self.assertEqual(sorted(p for p in cited_points if "O" + p not in points), [], "the contract cites points it does not list")

    def test_a_decided_point_names_the_rule_that_states_it_and_is_open_nowhere(self):
        self.assertEqual(self.text.count(DECIDED_HEADING), 1, "the contract lists the points that were decided, once")
        decided, still_open = decided_items(self.text), open_items(self.text)
        self.assertGreater(len(decided), 0, "no decided point is listed")
        self.assertEqual(sorted(set(decided) & set(still_open)), [], "a point is decided or open, not both")
        for point, body in sorted(decided.items()):
            with self.subTest(point=point):
                self.assertRegex(body, r"\A \(R\d+(, R\d+)*\)\. Decided", "a decided point names the rules that state the decision")
        # a decided point keeps its number: over both lists the points are numbered from one without a gap, each once
        # (that none is still marked in a rule is the other test: a mark needs an item in the list at the end)
        numbers = sorted(int(p[1:]) for p in list(decided) + list(still_open))
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)), "the points are numbered from one without a gap")

    def test_no_open_point_is_left_unlisted_at_the_end(self):
        self.assertEqual(self.text.count(OPEN_HEADING), 1)
        last_heading = re.findall(r"^## .*$", self.text, re.M)[-1]
        self.assertEqual(last_heading, OPEN_HEADING, "the list of open points is the last section")
        marks, items = open_marks(self.text), open_items(self.text)
        self.assertEqual(sorted(marks - set(items)), [], "marked OPEN in a rule, not listed at the end")
        self.assertEqual(sorted(set(items) - marks), [], "listed at the end, marked nowhere in the contract")
        for point, body in sorted(items.items()):
            with self.subTest(point=point):
                self.assertIn("Proposed:", body, "an open point says what the contract proposes")
                self.assertRegex(body, r"Alternative|A cost either way", "an open point names an alternative or its cost")
        # every word OPEN in the body is a mark with a number: no point is open without a place in the list
        body = self.text.partition(OPEN_HEADING)[0]
        self.assertEqual(len(re.findall(r"\bOPEN\b", body)), len(re.findall(r"\[OPEN O\d+\]", body)))

    def test_the_contract_names_no_path_outside_its_roots(self):
        # a file of this repository exists, but for the files the reconciliation lists as not yet produced, and only in that section
        planned = section(self.text, RECONCILIATION)
        elsewhere = self.text.replace(planned, "") if planned else self.text
        bad = {w: why for w in named_paths(elsewhere) for why in [outside_the_roots(w)] if why}
        bad.update({w: why for w in named_paths(planned) for why in [outside_the_roots(w, NOT_PRODUCED)] if why})
        self.assertEqual(bad, {}, "paths named outside the roots")
        # a root is one of the three the contract has, and the point that asked whether the third may be one is decided, not open
        used = set(re.findall(r"\$[A-Z][A-Z_]*", self.text))
        self.assertEqual(sorted(used - set(ROOTS)), [], "roots the contract may not name")
        self.assertIn("O1", decided_items(self.text), "the authority root is a root since the point about it was decided")
        for field in RECORDED:
            self.assertIn('"%s"' % field.strip("<>"), self.text, "the seat marker records %s" % field)
        for field in DECLARED:
            self.assertIn('"%s": "%s"' % (field.strip("<>"), field), self.text, "the assignment declares %s" % field)
        for path in BELOW_DECLARED:      # an entry that the contract no longer names goes from the list
            self.assertIn(path, named_paths(self.text), "the contract names %s" % path)
        # The only absolute path is the existing trust root, named once in R104.
        self.assertEqual(re.findall(r"(?<![\w$<>./-])/[A-Za-z0-9_.][^\s`\"]*", self.text), [OWNER_SIGNERS], "absolute paths")
        self.assertIn("The trust root stays `%s`" % OWNER_SIGNERS, squash(rule_blocks(self.text)[104]))
        self.assertNotIn("~", self.text, "home paths")

    def test_what_the_first_wave_has_not_produced_is_listed_with_a_wave_until_it_exists(self):
        self.assertEqual(self.text.count(RECONCILIATION), 1, "the contract has the reconciliation with the design's wave 0, once")
        planned = section(self.text, RECONCILIATION)
        named = set(named_paths(planned))
        for path in NOT_PRODUCED:
            with self.subTest(path=path):
                self.assertIn(path, named, "the section lists %s as not yet produced" % path)
                self.assertFalse(os.path.exists(os.path.join(ROOT, path)), "%s exists now: it leaves the section and NOT_PRODUCED" % path)
        for path in PRODUCED_IN_PART:
            with self.subTest(path=path):
                self.assertIn(path, named, "the section says that %s is produced in part" % path)
                self.assertTrue(os.path.exists(os.path.join(ROOT, path)), "%s is produced: it is no longer a plan" % path)
                self.assertNotIn("| `%s` |" % path, planned, "a file that exists has no row among those not yet produced")
                self.assertIn("`%s` exists from other work, not from task F" % path, " ".join(planned.split()), "the section does not credit task F with %s" % path)
        for part in NOT_PRODUCED_PARTS:
            self.assertIn("| %s |" % part, planned, "the section lists %s as not yet produced" % part)
        # one row for each, and every row proposes a wave
        rows = [line for line in planned.splitlines() if line.startswith("| ") and not line.startswith(("| ---", "| Not yet produced"))]
        self.assertEqual(len(rows), len(NOT_PRODUCED) + len(NOT_PRODUCED_PARTS), "one row for each thing that is not yet produced")
        for row in rows:
            with self.subTest(row=row.split("|")[1].strip()):
                self.assertRegex(row.split("|")[4], r"\bwave \d\b", "a row proposes the wave that produces it")
        # what the section proposes is the lead's to decide: it is an open point
        self.assertRegex(planned, r"\[OPEN O\d+\]")

    def test_the_projection_holds_every_field_that_the_gate_compares(self):
        blocks = rule_blocks(self.text)
        projection = fenced_json(blocks[21])
        self.assertIsNotNone(projection, "R21 writes the projection out")
        holder = projection["holder"]
        # R24 and R56 compare these with the assignment file; the projection has to have each of them to compare
        for field in ("project", "role_name", "unit", "runtime", "clone"):
            with self.subTest(field=field):
                self.assertTrue(field in holder or field in projection, "the projection of R21 has no %s to compare" % field)
                self.assertIn("`%s`" % field, blocks[24])
                self.assertIn("`%s`" % field, blocks[56])
        # the epoch is compared on its own (R57, R58), after R56: the holder does not repeat it, and no rule compares display ids
        self.assertIn("epoch", projection)
        self.assertIn("`epoch`", blocks[24])
        self.assertNotIn("epoch", holder)
        self.assertNotRegex(squash(blocks[56]) + squash(blocks[24]), r"compar\w* `?display_id")
        # the holder of the projection is the seat record's holder (R11) but for the epoch
        seat = re.search(r"\| `holder` \|[^|]*\| `\{([^}]*)\}`", blocks[11])
        self.assertIsNotNone(seat, "R11 lists the fields of the holder")
        self.assertEqual(set(holder), {f.strip() for f in seat.group(1).split(",")} - {"epoch"})

    def test_a_spool_envelope_names_its_transfer_and_the_steps_match_it(self):
        blocks = {n: squash(b) for n, b in rule_blocks(self.text).items()}
        envelope = re.search(r'\{"schema": "qargi\.spool/1"[^}]*\}', blocks[32])
        self.assertIsNotNone(envelope, "R32 writes the envelope out")
        self.assertEqual(re.findall(r'"(\w+)"', envelope.group(0)), ["schema", "project", "epoch", "tx", "kind", "sha256", "bytes"])
        self.assertIn("Every field is mandatory", blocks[32])
        # S2 and S6 take an envelope only when it names the open transfer: "the envelope of the open transfer only" is checkable
        for n in (35, 39, 96):
            with self.subTest(rule=n):
                self.assertRegex(blocks[n], r"`project`, `epoch` and `tx` are (those of|the seat record's)")
        # the one thing whose fields stay open is the content of a state envelope, and the form rule says so
        self.assertIn("content of a `state` envelope", blocks[18])
        self.assertIn("`tx`", squash(open_items(self.text)["O10"]))

    def test_the_ignore_line_of_the_dev_store_is_named_with_the_change_that_adds_it(self):
        r7 = squash(rule_blocks(self.text)[7])
        self.assertIn("`.gitignore` carries `.qargi-authority-dev`", r7)
        self.assertRegex(r7, r"This page adds no line to `\.gitignore`: the line comes with the change that makes `\$AUTH` resolve")

    def test_what_a_sandbox_can_write_is_a_condition_of_the_supervising_layer(self):
        blocks = rule_blocks(self.text)
        self.assertIn(102, blocks, "R102 states the condition that R89 rests on")
        self.assertIn("**R102**", section(self.text, "## Conditions of the supervising layer"))
        r102 = squash(blocks[102])
        for words in ("`clone`", "`state_root`", "temporary directory", "`TMPDIR`"):
            with self.subTest(words=words):
                self.assertIn(words, r102)
        # the rules that name the two declared places say that "no other" is the layer's condition, not a fact
        for n in (19, 89):
            with self.subTest(rule=n):
                self.assertIn("R102", blocks[n])
        self.assertNotIn("What a sandbox can write is what the assignment declares", squash(blocks[89]))
        self.assertIn("R102", squash(section(self.text, "## Limits of phase 1")))

    def test_the_archive_reads_regular_files_only_and_is_limited_for_a_transfer(self):
        blocks = {n: squash(b) for n, b in rule_blocks(self.text).items()}
        r91 = blocks[91]
        # what the broker opens and what it only records, in R91 and in the row of the walk in R88
        for words in ("no-follow and non-blocking flags", "regular file", "recorded by its path and its type"):
            with self.subTest(words=words):
                self.assertIn(words, r91)
        self.assertIn("non-blocking", blocks[88])
        # an unreadable file marks its run cut and kept: it no longer holds the step open
        self.assertIn("marks its run `cut`", r91)
        self.assertNotRegex(r91, r"cannot be read keeps the step open")
        # a limit for a transfer beside the one for a run: how many runs and how many bytes
        self.assertRegex(r91, r"\b\d+ runs\b")
        self.assertEqual(set(re.findall(r"(\d+) MiB", r91)), {"64", "256"})
        self.assertIn("`left_out`", r91)
        # the rules that follow the archive know what is left in place
        self.assertIn("left out", blocks[92])
        self.assertIn("cut", blocks[38])

    def test_the_outside_proof_says_what_it_shows_and_against_whom(self):
        blocks = {n: squash(b) for n, b in rule_blocks(self.text).items()}
        r33 = blocks[33]
        for name in ("QARGI_AUTH", "QARGI_CONF", "QARGI_HOME", "QARGI_STATE"):      # the first step refuses what moves a root
            self.assertIn(name, r33)
        self.assertIn("dev run", r33)
        # what it shows, and the cases in which it passes although the call is inside a sandbox
        self.assertIn("does not show that the call runs outside a sandbox", r33)
        for case in ("user namespace", "patched copy"):
            self.assertIn(case, r33)
        # signing: a private key file, never an agent
        self.assertIn("private key file", r33)
        self.assertIn("SSH_AUTH_SOCK", r33)
        # the payload has no nonce: the signature is made and checked in one call
        payload = re.search(r'\{"v":1,"ns":"qargi-host"[^}]*\}', r33)
        self.assertIsNotNone(payload, "the payload of the proof is written out")
        self.assertEqual(re.findall(r'"([\w-]+)"', payload.group(0)), ["v", "ns", "qargi-host", "project", "epoch", "tx", "rev"])
        # the rules that rest on the proof, and the gate, say that they are guard rails, and Limits says why
        for n in (33, 51, 76, 77):
            with self.subTest(rule=n):
                self.assertIn("guard rail", blocks[n])
        limits = squash(section(self.text, "## Limits of phase 1"))
        for words in ("user namespaces", "code of its own", "guard rails"):
            self.assertIn(words, limits)
        self.assertNotIn("which is what R33 proves", self.text, "the proof of R33 is no proof that the caller is outside")

    def test_what_a_sandbox_never_holds_is_a_condition_of_the_supervising_layer(self):
        blocks = rule_blocks(self.text)
        self.assertIn("**R101**", section(self.text, "## Conditions of the supervising layer"))
        r101 = squash(blocks[101])
        for words in ("`$AUTH`", "private key", "agent socket", "`--approved`", "credential"):
            with self.subTest(words=words):
                self.assertIn(words, r101)
        # the Roots table promotes "absent" to the rule
        row = [ln for ln in section(self.text, "## Roots").splitlines() if ln.startswith("| `$AUTH` |")]
        self.assertEqual(len(row), 1)
        self.assertIn("R101", row[0])

    def test_the_test_switch_of_qargi_host_is_named_and_honoured_only_under_a_home_of_its_own(self):
        blocks = {n: squash(b) for n, b in rule_blocks(self.text).items()}
        self.assertIn(103, blocks, "R103 names and limits the test switch of R33")
        self.assertIn("**R103**", section(self.text, "## The door and the broker"), "R103 stands in the section of its subject")
        r103, r33 = blocks[103], blocks[33]
        # step 1 of R33 no longer leaves the name to the build: it points at the rule that names the switch and limits it
        self.assertNotIn("the build names the switch", r33)
        self.assertIn("R103", r33)
        self.assertIn("`QARGI_TEST_HOST_ROOTS`", r103)
        # honoured only when HOME is not the home that the password database gives and every root a variable names is below HOME
        for words in ("`HOME` is set", "the password database", "the effective user", "resolved through its links", "below `HOME`",
                      "links resolved as far as the path exists"):
            with self.subTest(words=words):
                self.assertIn(words, r103)
        for name in ("QARGI_AUTH", "QARGI_CONF", "QARGI_HOME", "QARGI_STATE"):
            with self.subTest(variable=name):
                self.assertIn(name, r103)
        # it lifts the refusal of the four variables and no other step, and it is no part of what the proof shows
        for words in ("and nothing else", "a dev run is refused with the switch set as without it", "no part of what the proof shows"):
            with self.subTest(words=words):
                self.assertIn(words, r103)
        self.assertRegex(r103, r"Refusal: `host-in-sandbox`, exit 1 \(R33\)")
        # R70, Limits and the observables know the switch; the observables hold both cases of the review: the real HOME, and a
        # root outside HOME
        row = [ln for ln in self.text.splitlines() if ln.startswith("| `host-in-sandbox` |")]
        self.assertEqual(len(row), 1)
        self.assertIn("R103", row[0])
        self.assertIn("R103", squash(section(self.text, "## Limits of phase 1")))
        self.assertIn("R103", seat_doc(33))
        doc = seat_doc(103)
        for words in ("QARGI_TEST_HOST_ROOTS", "HOME the home that the password database gives", "a root outside HOME",
                      "exits 1 with host-in-sandbox"):
            with self.subTest(words=words):
                self.assertIn(words, doc)

    def test_the_qualification_of_a_sandbox_lists_the_checks_it_makes_from_inside(self):
        self.assertIn("- **Qualification**:", section(self.text, "## Terms"), "Terms says what the qualification is")
        blocks = {n: squash(b) for n, b in rule_blocks(self.text).items()}
        r101, r102 = blocks[101], blocks[102]
        for n, rule in ((101, r101), (102, r102)):
            with self.subTest(rule=n):
                self.assertIn("qualification", rule)
                self.assertIn("from inside", rule)
        # R101: three checks of what a sandbox never holds
        for words in ("a `stat` of `$AUTH`", "a `stat` of `$CONF/credentials/` both fail",
                      "no agent socket that the sandbox can reach offers a key that is in the signers line",
                      "no push credential, no token of a hosting service and no login of a cloud service can be read"):
            with self.subTest(rule=101, words=words):
                self.assertIn(words, r101)
        # R102: the check of what a sandbox can write
        for words in ("writes a file into the temporary directory of the sandbox", "every other place outside the clone and the state root",
                      "none of those files is visible at the authority side's paths"):
            with self.subTest(rule=102, words=words):
                self.assertIn(words, r102)
        # each says what its checks do not show
        self.assertIn("is found by none of them", r101)
        self.assertIn("is found by none", r102)
        # the observables of the two tests list the same checks, and Limits says where what the two rules ask shows
        doc101, doc102 = seat_doc(101), seat_doc(102)
        for words in ("a stat of $AUTH", "a stat of $CONF/credentials/", "no agent socket", "signers line", "no push credential"):
            with self.subTest(observable=101, words=words):
                self.assertIn(words, doc101)
        for words in ("writes into the sandbox's TMPDIR", "not visible at the authority side's paths"):
            with self.subTest(observable=102, words=words):
                self.assertIn(words, doc102)
        self.assertIn("qualification", squash(section(self.text, "## Limits of phase 1")))

    def test_the_broker_reads_the_registry_of_open_runs_only_while_no_unit_of_the_role_exists(self):
        blocks = {n: squash(b) for n, b in rule_blocks(self.text).items()}
        # R31 and R89 widen their one exception, the run folders, by the registry of the role's open runs: the same window, and
        # what the registry holds is lead-stated and only directs a walk that stays below the declared state root
        for n in (31, 89):
            with self.subTest(rule=n):
                for words in ("the registry of the role's open runs", "lead-stated", "follows no link", "R97", "declared `state_root`"):
                    self.assertIn(words, blocks[n])
        r31 = blocks[31]
        self.assertIn("It has two exceptions, both only while no unit of the role exists (R97), which is while the seat is `fenced`", r31)
        self.assertIn("`local-runs.jsonl`", r31)
        self.assertIn("at most 8 MiB", r31)
        self.assertIn("only to direct the walk of R91", r31)
        self.assertIn("Apart from these two exceptions, lead-written content reaches the broker only as a spool envelope", r31)
        self.assertIn("only directs a walk", blocks[89])
        # the rules that follow know the registry: the table of R88, the archive, the note, the window and R102
        rows = [ln for ln in self.text.splitlines() if ln.startswith("| the registry of the role's open runs and the run folders")]
        self.assertEqual(len(rows), 1, "the table of R88 has one row for the registry and the run folders")
        for words in ("no-follow", "non-blocking", "regular file"):
            self.assertIn(words, rows[0])
        self.assertIn("reads the registry of the role's open runs (R31)", blocks[91])
        self.assertIn("`registry`: `read` or `unreadable`", blocks[91])
        self.assertIn("leaves no trace", blocks[91])
        self.assertIn("has a line that does not name a run and its folder", blocks[91])   # a lead's garbage cannot hold the step open
        self.assertIn("it reads no registry", blocks[91])
        self.assertIn("the registry of open runs was unreadable", blocks[9])
        self.assertIn("Where the registry was `unreadable` (R91) the note says so", blocks[92])
        self.assertIn("(the registry and the run folders, R31, R91)", blocks[97])
        self.assertIn("the registry of the role's open runs and the run folders", blocks[102])
        # the observables of the tests say the same
        for n, words in ((31, ("local-runs.jsonl", "lead-stated", "registry")), (89, ("registry", "lead-stated")),
                         (91, ("registry: read or unreadable",)), (92, ("the registry was unreadable the note says so",)),
                         (97, ("the registry included",)), (102, ("registry",))):
            for w in words:
                with self.subTest(observable=n, words=w):
                    self.assertIn(w, seat_doc(n))

    def test_a_caretaker_request_has_a_size_limit_and_intake_keeps_no_copy_of_it(self):
        blocks = {n: squash(b) for n, b in rule_blocks(self.text).items()}
        # every kind of spool envelope that R32 lists has a size limit in R18: the review found none for the caretaker request
        kinds = re.search(r"with `kind` one of ((?:`[\w-]+`(?:, )?)+)\.", blocks[32])
        self.assertIsNotNone(kinds, "R32 lists the kinds of spool envelope")
        self.assertEqual(re.findall(r"`([\w-]+)`", kinds.group(1)),
                         ["state", "readback", "caretaker-request", "push-request", "push-ack"])
        limits = re.search(r"Size limits: (.*?)\. Refusal:", blocks[18])
        self.assertIsNotNone(limits, "R18 lists the size limits")
        for kind, words in (("state", "spool state 16 KiB"), ("readback", "read-back 64 KiB"),
                            ("caretaker-request", "caretaker request 8 KiB"), ("push-request", "push request 16 KiB"),
                            ("push-ack", "push acknowledgement 1 KiB")):
            with self.subTest(kind=kind):
                self.assertIn(words, limits.group(1))
        # intake keeps no copy of a push request or its acknowledgement (R9, R32)
        self.assertIn("Nor has it one for a `push-request` envelope or a `push-ack` envelope (R105)", blocks[9])
        self.assertIn("Intake does the same for a `push-request` or `push-ack`, keeps no copy of either", blocks[32])
        # the store has a file for the content of the two kinds that intake keeps, and R9 says outright that it has none for the
        # third; no file for it hides elsewhere on the page
        self.assertIn("/state.json", blocks[9])
        self.assertIn("readback-<k>.json", blocks[9])
        self.assertIn("The store has no file for a `caretaker-request` envelope: `broker intake` keeps no copy of it (R32)", blocks[9])
        self.assertNotIn("requests/", self.text)
        for n, words in ((32, ("keeps no copy of a `caretaker-request`", "appends its audit line (R15)")),
                         (75, ("at most 8 KiB (R18)", "keeps no copy of it (R9, R32)"))):
            for w in words:
                with self.subTest(rule=n, words=w):
                    self.assertIn(w, blocks[n])
        # the observables of the tests say the same
        for n, words in ((9, ("caretaker-request envelope", "no file")), (18, ("caretaker request", "8 KiB", "content-too-large")),
                         (32, ("keeps no copy of a caretaker-request", "accepted (exit 0)")), (75, ("8 KiB", "keeps no copy", "host audit"))):
            for w in words:
                with self.subTest(observable=n, words=w):
                    self.assertIn(w, seat_doc(n))

    def test_a_caretaker_request_content_names_its_fields_and_O7_says_where_run_folders_live(self):
        blocks = {n: squash(b) for n, b in rule_blocks(self.text).items()}
        # R75 names the two fields of the content, R18 and R32 point to them, so that R18's "no field this page does not name" holds
        self.assertRegex(blocks[75], r"fields and no other: `runtime`, mandatory, .*`note`, a string")
        self.assertIn("`content-invalid`", blocks[75])
        self.assertIn("`caretaker-request` envelope is a record of the two fields that R75 names", blocks[18])
        self.assertIn("The content of a `caretaker-request` is the record of R75", blocks[32])
        # O7 says that a run folder is usually outside the state root, what the proposal does with it and the alternative
        o7 = squash(open_items(self.text)["O7"])
        self.assertIn("`local prepare --scratch`", o7)
        self.assertIn("outside the `state_root`", o7)
        self.assertIn("manifest only", o7)
        self.assertIn("Alternative F: `local prepare` requires `--scratch` below the `state_root`", o7)

    def test_the_claim_of_R78_is_about_what_qargi_writes_and_lead_stated_text_is_never_an_approval(self):
        r78 = squash(rule_blocks(self.text)[78])
        # the claim covers what qargi writes: the old one covered the spool copies, which are a lead's text copied by S2 and S6
        self.assertNotIn("the spool copies and the results hold no approval text", r78)
        self.assertIn("Qargi writes no approval text, no plan token and no words of the owner into the note, the seat record, "
                      "the projection or the results", r78)
        self.assertIn("That is a claim about what qargi writes", r78)
        self.assertIn('the note carries `"authority": "none"`', r78)
        # what a lead wrote may hold any text and is never read as an approval; what is one, and what a lead that gives itself one
        # can do
        for words in ("What a lead wrote may hold any text", "the spool copies, and the lead-stated parts of the note (R46)",
                      "No gate, door or verb reads it as an approval", "only `--approved` on the command line of a `qargi host` "
                      "call that passed the proof is one (R76)", "no further than R101 lets it"):
            with self.subTest(words=words):
                self.assertIn(words, r78)
        # the observable holds both halves: nothing of the owner's in what qargi writes, and lead-stated places for what a lead wrote
        doc = seat_doc(78)
        for words in ("lead_stated", "spool copies", "never in a field that qargi writes", "authority none", "is never read as an approval"):
            with self.subTest(observable=words):
                self.assertIn(words, doc)

    def test_the_title_of_R89_says_what_its_body_says(self):
        m = re.search(r"^\*\*R89\*\* \(([^()]*)\)\.", self.text, re.M)
        self.assertIsNotNone(m, "R89 has a title")
        title = m.group(1)
        # the old title claimed that nothing a sandbox can write is trusted by path: more than the body says, since qargi knows only
        # the places that the assignment declares (R102 is the layer's condition for the rest), and it reads two things there (R31)
        for old in ("trusted by path", "nothing a sandbox can write"):
            self.assertNotIn(old, title)
        # the title uses the words of the body, the places the assignment declares and the authority side, and so does the test
        body = squash(rule_blocks(self.text)[89]).split(title, 1)[1]
        for word in ("declares", "authority side", "sandbox can write"):
            with self.subTest(word=word):
                self.assertIn(word, title)
                self.assertIn(word, body)
        self.assertIn("declares", rule_tests()[89][0], "the test of R89 is named after what its title says")

    def test_the_trace_has_a_row_for_each_change_that_the_review_of_revision_2_required(self):
        for heading in ("### The review of revision 1", "### The review of revision 2"):
            self.assertEqual(self.text.count("\n" + heading + "\n"), 1, "the trace has a part for each review: " + heading)
        rows = [ln for ln in subsection(self.text, "### The review of revision 2").splitlines() if re.match(r"\| \d+ \|", ln)]
        self.assertEqual([int(re.match(r"\| (\d+) \|", ln).group(1)) for ln in rows], list(range(1, 8)), "seven required changes")
        for row in rows:
            with self.subTest(row=row.split("|")[1].strip()):
                self.assertRegex(row, r"\bR\d+\b", "each row names the rules it changed")
        # the rules that revision 3 added are in the trace: each is named in a row
        traced = "".join(rows)
        for new_rule in ("R101", "R102"):
            self.assertIn(new_rule, traced)

    def test_the_trace_has_a_row_for_each_change_that_the_review_of_revision_3_required(self):
        head = squash(self.text.split("\n## Terms", 1)[0])
        self.assertIn("those that the review of revision 3 required", head)
        # the reading guide says that R101 and R102 come with the checks of the layer's qualification
        self.assertIn("the checks that the layer's qualification of a sandbox makes", head)
        self.assertEqual(self.text.count("\n### The review of revision 3\n"), 1, "the trace has a part for the review of revision 3")
        rows = [ln for ln in subsection(self.text, "### The review of revision 3").splitlines() if re.match(r"\| \d+ \|", ln)]
        self.assertEqual([int(re.match(r"\| (\d+) \|", ln).group(1)) for ln in rows], list(range(1, 7)), "six required changes")
        for row in rows:
            with self.subTest(row=row.split("|")[1].strip()):
                self.assertRegex(row, r"\bR\d+\b", "each row names the rules it changed")
        # the rule that revision 4 added is in the trace, and so is every rule the six changes name
        traced = "".join(rows)
        for rule in ("R103", "R101", "R102", "R31", "R89", "R9", "R18", "R78"):
            with self.subTest(rule=rule):
                self.assertRegex(traced, r"\b%s\b" % rule)

    def test_the_trace_has_a_row_for_each_change_that_the_owners_ruling_on_R101_required(self):
        head = squash(self.text.split("\n## Terms", 1)[0])
        self.assertIn("and the owner's ruling of 2026-12-13 on what a managed lead's sandbox holds and how it pushes", head)
        self.assertIn("R108 (the checks of the relay that pushes for a lead, outside every sandbox)", head)
        self.assertEqual(self.text.count("\n### The owner's ruling on R101\n"), 1, "the trace has a part for the owner's ruling")
        part = subsection(self.text, "### The owner's ruling on R101")
        # the owner's own words, as the owner gave them
        for words in ('"R101: relay pushes (Recommended)"', '"No token (Recommended)"'):
            self.assertIn(words, squash(part))
        rows = [ln for ln in part.splitlines() if re.match(r"\| \d+ \|", ln)]
        self.assertEqual([int(re.match(r"\| (\d+) \|", ln).group(1)) for ln in rows], list(range(1, 8)), "seven required changes")
        for row in rows:
            with self.subTest(row=row.split("|")[1].strip()):
                self.assertRegex(row, r"\bR\d+\b", "each row names the rules it changed")
        traced = "".join(rows)
        for rule in ("R101", "R104", "R105", "R106", "R107", "R108", "R10", "R33", "R76", "R77", "R89", "R102", "R32", "R96",
                     "R66", "R70", "O19", "F7"):
            with self.subTest(rule=rule):
                self.assertRegex(traced, r"\b%s\b" % rule)
        # the terms the new rules use
        terms = section(self.text, "## Terms")
        for term in ("- **Relay**:", "- **Push request**:"):
            self.assertIn(term, terms)

    def test_one_trace_covers_the_leads_agreement_for_revision_6(self):
        head = squash(self.text.split("\n## Terms", 1)[0])
        self.assertIn("This is revision 6 of the page", head)
        self.assertIn("the leads' design agreement", head)
        self.assertIn("takes in the fixes from the review of revision 6", head)
        self.assertIn("and its second round (R32, R104 and R106 to R108)", head)
        self.assertIn("follow-up on push result retention (R106)", head)
        self.assertIn("acknowledgements and retries after removal (R105, R106 and R108)", head)
        self.assertNotIn("The leads agreed on four changes", section(self.text, "## Trace to the design"))
        review = subsection(section(self.text, "## Trace to the review"), "### The leads' design agreement for revision 6")
        rows = [line for line in review.splitlines() if line.startswith("| ") and not line.startswith(("| ---", "| #"))]
        self.assertEqual([re.findall(r"\b[RO]\d+\b", row.split("|")[-2]) for row in rows],
                         [["R104", "R88", "O19"], ["R106"], ["R107"], ["R108"]])

    def test_a_key_is_in_a_sandbox_only_when_nothing_outside_acts_on_its_signature_alone(self):
        r101 = squash(rule_blocks(self.text)[101])
        # what is barred: the relay's key and every way to make it push but a request; every key that a trust set lists; any token
        for words in ("the key with which the relay pushes for a lead (R108)", "other than by a request of R105",
                      "every private key whose public half a trust set of the authority side lists", "the broker's signers file",
                      "the owner signers file", "`.check-record/allowed_signers` of the repository",
                      "A token of a hosting service is barred whatever it can do, one that can only read included"):
            with self.subTest(words=words):
                self.assertIn(words, r101)
        # the one test for every other key, and what it gives for the lead's own keys, the marshal key and the key of check-record/1
        for words in ("a key may be there only when nothing outside the sandbox acts on its signature alone",
                      "The lead's grantee key is allowed", "lives below the state root and is new at every epoch",
                      "verified and kept where the push is made (R108), never by the lead's own records",
                      "A marshal key is never present",
                      "A key of the namespace `check-record/1` whose principal `.check-record/allowed_signers` lists is never present",
                      "a push credential by another road"):
            with self.subTest(words=words):
                self.assertIn(words, r101)
        # the qualification checks are extended to the trust sets, the lead's keys and the relay's key
        for words in ("or any other key that a trust set of the authority side lists", "not the relay's key and not a token that can "
                      "only read", "4. no private key that can be read has its public half in a trust set of the authority side",
                      "no marshal key can be read", "is not a key of an earlier epoch",
                      "gets from the relay no more than the relay's checks allow (R108)"):
            with self.subTest(words=words):
                self.assertIn(words, r101)
        doc = seat_doc(101)
        for words in ("trust set", "grantee key", "marshal key", "relay's key", "only reads"):
            with self.subTest(observable=words):
                self.assertIn(words, doc)

    def test_a_managed_lead_pushes_by_request_and_the_relay_checks_outside_every_sandbox(self):
        blocks = rule_blocks(self.text)
        flat = {n: squash(b) for n, b in blocks.items()}
        pushes = section(self.text, "## Pushes by request")
        for n in (104, 105, 106, 107):
            self.assertIn("**R%d**" % n, pushes, "R%d stands in the section of its subject" % n)
        self.assertIn("**R108**", section(self.text, "## Conditions of the supervising layer"))
        # R104: no push and no call to a hosting service from the lead side; what a token would read is published instead
        r104 = flat[104]
        for words in ("no lead-side verb runs a push or calls a hosting service, to write or to read", "`push request REF`",
                      "`OWNER_SIGNERS`", "not even one that can only read (R101)", "the owner runs `qargi host feature finish`"):
            with self.subTest(rule=104, words=words):
                self.assertIn(words, r104)
        # R105: the request, its fields, a stable id and grant ids only
        request = fenced_json(blocks[105])
        self.assertEqual(request["schema"], "qargi.push-request/1")
        self.assertEqual(list(request), ["schema", "id", "verb", "updates", "atomic", "scan", "gate", "authority", "by", "at"])
        for words in ("at most 16 KiB (R18)", "the time of the verb's intent record, taken when the request is first written",
                      "writes the same request, byte for byte, with the same `id`", "the ids of the grants, never a copy of a grant",
                      "The relay takes neither as evidence (R108)", "no approval words and no plan token"):
            with self.subTest(rule=105, words=words):
                self.assertIn(words, flat[105])
        # R106: the result, where it lies, unsigned in phase 1
        result = fenced_json(blocks[106])
        self.assertEqual(result["schema"], "qargi.push-result/1")
        self.assertEqual(list(result), ["schema", "id", "project", "epoch", "state", "code", "detail", "checks",
                                        "refs", "repository", "at", "written_at", "by"])
        self.assertEqual((result["state"], result["code"], result["detail"]), ("pushed", None, None))
        self.assertRegex(result["written_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}Z$")
        self.assertEqual(set(result["refs"][0]), {"ref", "old", "new"})
        self.assertIn("`<projection_dir>/<project>/push/<id>.json`", flat[106])
        self.assertIn("Phase 1 does not sign it", flat[106])
        ids = flat[106].split("`checks` has the form of R49", 1)[1].split(" and reasons")[0]
        check_ids = ["seat", "policy", "objects", "lease", "secret-scan", "gate", "grant", "remote"]
        self.assertCountEqual(re.findall(r"`([a-z-]+)`", ids), check_ids)
        self.assertCountEqual([check["id"] for check in result["checks"]], check_ids)
        for check in result["checks"]:
            self.assertEqual(set(check), {"id", "ok", "reason"})
            self.assertIn(check["id"], check_ids)
            self.assertIs(check["ok"], True)
            self.assertIsNone(check["reason"])
        # R107: the exits of a verb that waits, the bound, and the codes that R66 and R70 gain
        rows = [ln for ln in blocks[107].splitlines() if ln.startswith("| ") and not ln.startswith(("| ---", "| Result"))]
        exits = [ln.rsplit("|", 2)[1].strip() for ln in rows]
        self.assertEqual(exits, ["0", "1", "3", "4", "70", "77"])
        self.assertIn("for at most 10 minutes by default", flat[107])
        self.assertIn("4 a push request whose result has not come within the bound (R107)", flat[66])
        self.assertIn("`push-remote-unreachable`", flat[66])
        # R70 has the row of push-refused, now that the catalogue holds the code (its seat-door codes are the rows of R70); the code that
        # exits 3 is named beside the table, in a class of its own
        self.assertIn("| `push-refused` | the result of a verb's push request is `refused` (R106, R107) |", blocks[70])
        self.assertIn("`push-remote-unreachable` (R107), is in the catalogue of refusals, `lib/refusals.json`, in the class `seat-push`", flat[70])
        # R108: every check has an id in R106. The check order also decides the top-level refusal code.
        r108 = flat[108]
        steps = re.findall(r"^(\d+)\. ([A-Z][\w ]*?)[.,]", blocks[108], re.M)
        self.assertEqual([(int(n), name.lower().replace(" ", "-")) for n, name in steps], list(enumerate(check_ids, 1)))
        for words in ("takes no field of the request as evidence of a check", "only a merge commit made with `--no-ff` whose first "
                      "parent is the old tip of develop", "An update that merely descends from the old tip is refused",
                      "requires a grant and computes the operation digest itself from `updates`",
                      "fetching exactly the object ids of `new` from the lead's clone",
                      "hooks, filters, alternates and repository configuration ignored", "`git fsck`",
                      "from the destination's current tip (A) to `new` (B)", "looks up by its key", "never takes from the request",
                      "a dedicated gate user", "where the owner imported them, never from the request",
                      "Until grants exist the relay refuses every update of develop",
                      "fetches from the mirror and not from the project's remote", "Phase 1 does not sign a result"):
            with self.subTest(rule=108, words=words):
                self.assertIn(words, r108)
        # the three points of the policy, and how the relay fits the rules of the authority side
        for words in ("`refs/qargi/*` has nothing to push on a seated project, so it is refused",
                      "`refs/check-record/1/*` is in the policy", "Marshal records signed by the broker's key are not R47"):
            with self.subTest(rule=108, words=words):
                self.assertIn(words, r108)
        for rule in ("R9", "R10", "R33", "R89", "R101", "R102"):
            with self.subTest(fit=rule):
                self.assertRegex(r108, r"\b%s\b" % rule)
        for n in (10, 76, 77):
            with self.subTest(rule=n):
                self.assertRegex(flat[n], r"\bR10[48]\b")
        self.assertIn("what the relay checks outside it, hold (R101, R108)", squash(section(self.text, "## Limits of phase 1")))

    def test_O19_fixes_the_records_the_authority_side_publishes(self):
        self.assertIn("(R104). Decided by the leads", decided_items(self.text)["O19"])
        self.assertNotIn("O19", open_marks(self.text) | set(open_items(self.text)))
        r104 = squash(rule_blocks(self.text)[104])
        for words in ("No sandbox can write there", "only for the head commit of each open pull request",
                      "`commit`, `pull_request` (a list of all open pull requests at that head, each with `number` and `state`)",
                      "`required` (the list of required check names)", "`name`, `state` and `conclusion` of each reported check",
                      '`fetched_at` (UTC) and `source: "host-api"`', "never derives a pass",
                      "`bytes` of the repository variable `OWNER_SIGNERS`, their `sha256` and `fetched_at` (UTC)",
                      "for display and rehearsal only", "temporary name in the same directory, calls `fsync` and renames it",
                      "A refresh replaces the older record", "A failed or partial API call changes nothing",
                      "never writes a placeholder, an empty record or a default", "Missing means unknown",
                      "A checks record older than 15 minutes is unknown", "`owner-signers.json` older than 45 minutes is unknown",
                      "refresh interval shorter than each record's age limit", "conditions of the layer",
                      "removes records from `<projection_dir>/<project>/remote/checks/` for commits that no longer head an open pull request",
                      "standard padded base64 without line breaks", "hash the decoded bytes",
                      "never treats unknown as a pass"):
            with self.subTest(words=words):
                self.assertIn(words, r104)
        for path, schema in (("checks/<commit>.json", "qargi.remote-checks/1"), ("owner-signers.json", "qargi.remote-owner-signers/1")):
            self.assertIn("`<projection_dir>/<project>/remote/%s` has schema `%s`" % (path, schema), r104)
        self.assertIn("| the files below `<projection_dir>/<project>/remote/` (R104) | lead side reads, authority side writes "
                      "| as the projection |", rule_blocks(self.text)[88])

    def test_O19_unknown_checks_cannot_pass(self):
        blocks = rule_blocks(self.text)
        r104 = squash(blocks[104])
        for words in ("read or parse error", "wrong schema", "missing, ill-typed or unknown field",
                      "invalid or future `fetched_at` also means unknown",
                      "Invalid base64 or a `sha256` mismatch makes the signers copy unknown",
                      "shows an unknown `owner-signers.json` as unknown", "never uses the copy for trust",
                      f"The trust root stays `{OWNER_SIGNERS}`",
                      "`commit` differs from the requested commit or the file name",
                      "requested pull request is absent or not open", "`required` is absent or empty",
                      "An empty `required` list is unknown by design",
                      "A project with no required checks cannot use the checks record",
                      "Its release verbs keep their existing behaviour",
                      "Every required name must have exactly one entry in `checks`",
                      "A missing or ambiguous entry makes the checks unknown",
                      "Only completed, successful results for all required names count as a pass",
                      "`release status` is the lead-side reader", "reports checks awaited and exits 4",
                      "`release finish` that reads checks also exits 4 with checks awaited on unknown, without a plan token",
                      "Applying `release finish`, including its check on resumption, belongs to the owner"):
            with self.subTest(words=words):
                self.assertIn(words, r104)
        self.assertIn("remote checks awaited (R104)", squash(blocks[66]))
        self.assertIn("exit 4", decided_items(self.text)["O19"])

    def test_the_relay_codes_and_their_check_ids_are_a_closed_list(self):
        blocks = rule_blocks(self.text)
        r106 = blocks[106]
        self.assertIn("The list of relay codes is closed. A new code needs a revision of this page", squash(r106))
        expected = {
            "policy": ["policy-ref-closed", "policy-delete-closed",
                       "develop-needs-owner-finish", "policy-not-fast-forward", "policy-develop-shape"],
            "seat": ["intake-refused", "seat-moved"],
            "lease": ["lease-stale"],
            "objects": ["objects-unavailable", "objects-too-large", "objects-fsck", "objects-not-commit"],
            "secret-scan": ["secret-scan-found", "secret-scan-unavailable"],
            "gate": ["gate-no-pass"],
            "grant": ["grant-refused"],
            "remote": ["remote-rejected"],
        }
        rows = [line.strip() for line in r106.splitlines() if line.lstrip().startswith("|")]
        self.assertEqual(rows[:2], ["| Relay code | Check id |", "| --- | --- |"])
        self.assertCountEqual(rows[2:], ["| `%s` | `%s` |" % (code, check) for check, codes in expected.items() for code in codes])
        relay = [row.split("`")[1] for row in rows[2:]]
        door = re.findall(r"^\| `([a-z-]+)` \|", blocks[70], re.M)
        self.assertIn("seat-changed", door)
        self.assertFalse(set(relay) & set(door))
        intake = ["content-too-large", "content-invalid"]
        for n in (32, 105):
            refusal = blocks[n].split("Refusal:", 1)[1]
            self.assertEqual(set(re.findall(r"`([a-z]+-[a-z-]+)`", refusal)) & set(door), set(intake))
        self.assertIn("refuses a `push-request` or `push-ack` with `content-invalid`, exit 1, when the seat is not `held` by a lead",
                      squash(blocks[32]))
        self.assertIn("only intake codes for a push request are `content-too-large` and `content-invalid`", squash(r106))
        self.assertIn("written as the word `null`, `content-too-large` or `content-invalid`", squash(blocks[107]))
        with open(os.path.join(ROOT, "lib", "refusals.json"), encoding="utf-8") as f:
            fields = json.load(f)["codes"]["push-refused"]["fields"]
        for name, codes in (("relay_code", relay), ("intake_code", ["null", *intake])):
            kind, values = fields[name].split(":", 1)
            self.assertEqual(kind, "enum")
            self.assertCountEqual(values.split(","), codes)
        self.assertIn("A missing or skipped scan fails with `secret-scan-unavailable`", squash(r106))

    def test_the_verb_acknowledges_a_push_last_after_ending_the_intent(self):
        blocks = rule_blocks(self.text)
        ack = fenced_json(blocks[105].partition("`push-ack`")[2])
        self.assertIsNotNone(ack, "R105 writes the acknowledgement out")
        self.assertEqual(ack["schema"], "qargi.push-ack/1")
        self.assertEqual(list(ack), ["schema", "id", "project", "epoch", "at"])
        self.assertEqual(ack["id"], "<request id>")
        r105 = squash(blocks[105])
        self.assertIn("On exit 0, 1 or 3 (R107) the verb writes the `push-ack` envelope to its spool last, "
                      "after any local branch move and journal entry and after ending the request's intent", r105)
        self.assertIn("The acknowledgement is at most 1 KiB (R18)", r105)
        self.assertIn("The supervising layer collects it like the request (R32)", r105)
        self.assertIn("`project` and `epoch` must match the envelope", r105)
        self.assertIn("acknowledgement is lead-stated. It can shorten retention to the 7-day floor (R106) "
                      "but can never extend retention", r105)
        self.assertIn("reports `push-remote-unreachable` and ends its intent", squash(blocks[107]))

    def test_the_layer_logs_unanswerable_requests_and_bounds_result_retention(self):
        r106 = squash(rule_blocks(self.text)[106])
        self.assertIn("If the content does not parse or the `id` does not match, the relay writes no result. "
                      "The supervising layer logs either failure in its own log", r106)
        self.assertIn("removes results under the same lock", r106)
        self.assertIn("A result is removable 7 days after `written_at` if the layer has collected a valid acknowledgement "
                      "for its id (R105) or the project's seat epoch has advanced past the result's epoch", r106)
        self.assertIn("The layer counts only an ack of the same project whose epoch equals the result's epoch, "
                      "from that project's spool", r106)
        self.assertIn("In every case the result is removable 30 days after `written_at` (the hard ceiling)", r106)
        self.assertIn("After removal, if the verb reruns the same request, the relay re-publishes the final state "
                      "kept in the attempt record (R108). With no final state it follows the recovery rules of R108", r106)
        self.assertIn("reserves room before processing a new id", r106)
        self.assertIn("if no held result is removable yet, the layer pauses new ids until space is available, "
                      "reports the pause to the owner and continues to answer retries", r106)
        self.assertIn("The owner can intervene with `qargi host` as for exit 70 (R107)", r106)

    def test_step_8_revises_the_check_that_failed_and_the_verb_rejects_inconsistent_results(self):
        blocks = rule_blocks(self.text)
        for n, words in ((106, "stops at the first failure, so `checks` holds at most one failure"),
                         (106, "each check id at most once"),
                         (106, "List `remote` only after the relay has attempted the push"),
                         (106, "A failure in step 8 sets the entry for its code's check id to `ok: false`"),
                         (106, "replacing any earlier success"),
                         (106, "`seat-moved` changes `seat` and `lease-stale` changes `lease`"),
                         (107, "A `pushed` result with any `ok: false` or a `refused` result with no `ok: false` "
                               "is a defect (exit 70)"),
                         (107, "On exit 70 the verb keeps the intent"),
                         (107, "If the defect persists, the owner settles it with `qargi host`")):
            with self.subTest(rule=n, words=words):
                self.assertIn(words, squash(blocks[n]))

    def test_the_relay_keeps_and_republishes_the_final_state_before_any_check(self):
        r108 = squash(rule_blocks(self.text)[108])
        before, remote = r108.split("8. Remote.", 1)
        self.assertNotIn("until publication of the final result", remote)
        self.assertIn("It keeps the attempt record for as long as the project's mirror exists", remote)
        self.assertIn("For an attempted push, the relay first writes the final `state` (`pushed` or `refused`), `code` "
                      "and `written_at` to the durable attempt record under the per-id lock. "
                      "Only then does it publish the result, still under the lock", remote)
        self.assertIn("If the relay crashes between the two writes, the next retry re-publishes the kept final state "
                      "and never returns to step 1", remote)
        replay, recovery = before.split("If the attempt record has no final state", 1)
        self.assertIn("If the relay finds no final result for an id but finds a final state in the project's attempt "
                      "record, it re-publishes that state without repeating any check", replay)
        self.assertIn("It reports `pushed` with the recorded updates or `refused` with the same code", replay)
        self.assertIn("It uses a fresh (`written_at`, `by`) pair as R106 requires and rebuilds `checks` to match the kept "
                      "state and code (R107)", replay)
        self.assertIn("For `pushed` there is no `ok: false` entry", replay)
        self.assertIn("For `refused` there is exactly one `ok: false` entry under the code's check id, "
                      "with the code as `reason`", replay)
        self.assertIn("logs the re-publication and stops", replay)
        self.assertLess(recovery.index("compares the live remote refs"), recovery.index("1. Seat."))

    def test_recovery_requires_an_attempt_and_precedes_intake(self):
        blocks = rule_blocks(self.text)
        self.assertIn("tries to recover any lost result before intake", squash(blocks[32]))
        before, steps = squash(blocks[108]).split("1. Seat.", 1)
        self.assertIn("writes `pushed` only for a request it attempted", before)
        self.assertIn("If the attempt record has no final state, the relay compares the live "
                      "remote refs with the recorded updates **before intake**, still under the lock", before)
        self.assertIn("If every ref is already at `new` (absent for a deletion), the relay writes `pushed` "
                      "with the recorded updates and stops", before)
        self.assertIn("even after a seat change, without another push or grant use", before)
        self.assertIn("If the remote cannot be asked, stop before intake", before)
        self.assertIn("or there is no attempt record, start at step 1", before)
        seat, rest = steps.split("2. Policy.", 1)
        self.assertNotIn("`pushed`", seat)
        remote = rest.split("8. Remote.", 1)[1]
        attempt = "Before the push, under the per-id lock, the relay writes a durable attempt record (`id`, `updates`)"
        self.assertLess(remote.index(attempt), remote.index("The relay pushes from the mirror"))

    def test_retries_preserve_final_results_and_only_compare_relay_times_for_unreachable(self):
        blocks = rule_blocks(self.text)
        for n, words in ((106, "content parses if it is one JSON object"),
                         (106, "the `id` does not match, the relay writes no result"),
                         (106, "project of the collected spool"),
                         (106, "`at` copies the intent time from R105"),
                         (106, "RFC 3339 with microseconds, UTC"),
                         (106, "exclusive lock per project and id from lookup through publication"),
                         (106, "reads the existing result first. A final result ends the work"),
                         (106, "`pushed` and `refused` are final. Only `unreachable` may be replaced"),
                         (106, "links the first result into place without replacing any file"),
                         (106, "rename over a result only if it read that result as `unreachable` under the lock"),
                         (106, "per-project size limit for push results, including intake refusals"),
                         (106, "`refused` with `code` `intake-refused` and intake's own refusal code in `detail`"),
                         (106, "one R70 code for `intake-refused` and null otherwise"),
                         (106, "first failing check in R108 order"),
                         (107, "Before writing the request it notes the pair (`written_at`, `by`)"),
                         (107, "reads each result through one open file descriptor"),
                         (107, "accepts `pushed` and `refused` whatever their `written_at`"),
                         (107, "Freshness applies only to `unreachable`"),
                         (107, "no result before the write or the pair differs from the pair it noted")):
            with self.subTest(rule=n, words=words):
                self.assertIn(words, squash(blocks[n]))
        self.assertRegex(blocks[107], r"\| .*`refused` with a code outside R106 .*\| 70 \|")
        self.assertIn("link or rename of R106 inside the directory descriptor", blocks[88])
        for words in ("(written_at, by)", "pre-existing pushed", "pre-existing refused", "exit 3, even with clock skew",
                      "unknown refusal code give exit 70"):
            self.assertIn(words, seat_doc(107))

    def test_the_relay_asks_the_broker_and_scans_with_the_authority_allowlist(self):
        r108 = squash(rule_blocks(self.text)[108])
        for words in ("Immediately before the push the relay asks the broker for the seat record",
                      "inability to confirm the seat gives `seat-moved`",
                      "Immediately after the push it asks the broker again",
                      "supervising layer records the event `seat-changed-after-push` in its own log and reports it to the owner",
                      "Nothing is undone", "supervising layer must configure a byte limit",
                      "the relay itself runs `qargi secret-scan --allow FILE --range A..B` in its mirror",
                      "The authority side holds FILE. It never comes from `new`, the clone or the request",
                      "asks the remote live for its current ref tips",
                      "For a ref creation the relay takes A from the remote tips read in step 1, never from the mirror's develop",
                      "Only verdict `pass` with exit 0 passes", "A finding outside the allowlist gives `secret-scan-found`",
                      "If the scan cannot run (including for lack of a merge base)",
                      "the scan is missing or skipped, the relay gives `secret-scan-unavailable`"):
            with self.subTest(words=words):
                self.assertIn(words, r108)
        for words in ("every ref at new", "authority side's allowlist", "pass with exit 0", "seat-moved",
                      "seat-changed-after-push event", "report to the owner"):
            self.assertIn(words, seat_doc(108))

    def test_the_path_reader_finds_what_it_must(self):
        # the check above is only as good as its reader: it must see a path in a code span, over a line break, and in a fenced block
        sample = "a `$STATE/x.json` b `/srv/a/b`, `$OTHER/y` and `marshal broker\nrun ../z/q` c\n```json\n{\"clone\": \"/srv/c\", \"s\": \"qargi.seat/1\"}\n```\n"
        self.assertEqual(named_paths(sample), ["$OTHER/y", "$STATE/x.json", "../z/q", "/srv/a/b", "/srv/c", "qargi.seat/1"])
        self.assertEqual([w for w in named_paths(sample) if outside_the_roots(w)], ["$OTHER/y", "../z/q", "/srv/a/b", "/srv/c"])
        self.assertIsNone(outside_the_roots("<projection_dir>/<project>/projection.json"))
        self.assertIsNone(outside_the_roots(OWNER_SIGNERS))
        self.assertIsNotNone(outside_the_roots(OWNER_SIGNERS + ".other"))
        self.assertIsNone(outside_the_roots("tests/test_seat_contract.py"))
        self.assertIsNotNone(outside_the_roots("lib/no_such_module.py"))
        self.assertIsNone(outside_the_roots("lib/no_such_module.py", ("lib/no_such_module.py",)))      # listed as not yet produced
        # below a location the assignment declares, the one listed path and no other
        self.assertIsNone(outside_the_roots("<clone>/.git/info/exclude"))
        self.assertIsNotNone(outside_the_roots("<clone>/.git/config"))
        self.assertIsNotNone(outside_the_roots("<state_root>/runs"))
        # a ref, the format check-record/1 and its trust file are no location; a path that only looks like one of them still is
        for word in ("refs/heads/develop", "refs/check-record/1/*", "refs/qargi/*", "check-record/1", ".check-record/allowed_signers"):
            with self.subTest(word=word):
                self.assertIsNone(outside_the_roots(word))
        for word in ("/refs/heads/develop", "<clone>/refs/heads/x", "$OTHER/refs/x", "check-record/x", ".check-record/sandbox_profiles",
                     ".git/refs/heads/x", "refs"):
            with self.subTest(word=word):
                self.assertIsNotNone(outside_the_roots(word))

    def test_the_rule_reader_finds_what_it_must(self):
        # the same for the rules: a rule is a paragraph that starts with its number, wherever it stands; a withdrawn one says so
        sample = "**R2** (b). Text. Refusal: none.\n\n**R3** (withdrawn). R9 replaces it.\n\nsee **R7** and `**Rn** (withdrawn)`\n\n**R1** (a). Refusal: none.\n"
        self.assertEqual(rule_numbers(sample), [2, 3, 1])
        self.assertEqual(withdrawn_numbers(sample), {3})
        self.assertEqual(sorted(rule_blocks(sample)), [1, 2, 3])
        self.assertNotIn("Refusal:", rule_blocks(sample)[3])


def unbuilt(n):
    """The skip of a rule that is not built: the reason names the rule."""
    return unittest.skip(NOT_BUILT % n)


def withdrawn(n):
    """The skip of a rule that a later revision withdrew: its test stays, so the number is never used for another rule."""
    return unittest.skip(WITHDRAWN % n)


class Seat(unittest.TestCase):
    """One test per rule. Each is skipped until the slice that satisfies its rule is built."""

    # ---- the seat and its states

    @unbuilt(1)
    def test_R1_seated_and_unseated(self):
        """R1: a project is seated when its answers hold marshal.seat.mode = managed; with no marshal.seat it is unseated and no
        rule but R73 changes a verb; any other marshal.seat is an invalid marker, never read as unseated.
        Observable: with a marker the gate answers from the seat; without one every verb behaves as before; a marker with another
        mode or without a directory field makes a read verb exit 77 with seat-record-invalid."""

    @unbuilt(2)
    def test_R2_closed_list_of_states(self):
        """R2: a seat is in exactly one of held, accepted, collected, fenced, pending-readback, vacant.
        Observable: a projection with another state makes a gated verb exit 77 with seat-record-invalid; a seat record with
        another state makes the broker exit 1 with content-invalid and write nothing."""

    @unbuilt(3)
    def test_R3_at_most_one_holder(self):
        """R3: held, accepted and collected carry the current holder, pending-readback the incoming one, fenced and vacant none.
        Observable: after every step of a transfer the seat record and the projection have a holder exactly in those states, and
        never two."""

    @unbuilt(4)
    def test_R4_holder_kinds(self):
        """R4: holder.kind is lead or caretaker.
        Observable: an assignment with another seat_role exits 1 with assignment-invalid and the store is unchanged."""

    @unbuilt(5)
    def test_R5_epoch_is_never_reused(self):
        """R5: the first assignment names epoch 1, every later one the epoch above the highest an accepted assignment named; the
        seat's epoch changes at S5.
        Observable: an assignment with a lower, equal or skipping epoch exits 1 with assignment-invalid; the seat record's epoch
        is N after S1 to S4 and the new epoch after S5; after an abort the next accepted epoch is not the aborted one."""

    @unbuilt(6)
    def test_R6_no_lapse_with_time(self):
        """R6: no gate decision reads a clock, a lease length or the age of a record.
        Observable: with the clock moved forward by more than any lease the gate gives the same answer to every class in every
        state."""

    # ---- records and where they live

    @unbuilt(7)
    def test_R7_authority_root_resolution(self):
        """R7: the authority store is a third root, outside the state root and the config root; its path is resolved by the
        first case that holds, in this order: QARGI_AUTH; a dev run (the dev data root with -authority-dev); QARGI_HOME (with
        -authority); QARGI_STATE or QARGI_CONF set (no default); else the default data root with -authority. The dev run is
        tried before the case of no default; the repository's .gitignore carries .qargi-authority-dev (the line comes with the
        change that makes the authority root resolve, not with the contract); resolving creates nothing.
        Observable: the resolved path in each of the five cases, and the earlier case wins where two hold; with QARGI_STATE
        alone, in a run that is not a dev run, a broker verb exits 1 with authority-store-unsafe; .gitignore holds the line
        .qargi-authority-dev, git check-ignore accepts it in a checkout and git status shows nothing after a broker call of a
        dev run; no directory exists after resolving."""

    @unbuilt(8)
    def test_R8_authority_root_is_apart(self):
        """R8: the authority root is never at or below the state root, the config root or the data root, is mode 700 and the
        caller's, and qargi export never includes it; a store that passes may be opened, which does not show that the caller is
        outside a sandbox (nor does the outside proof of R33).
        Observable: a broker verb exits 1 with authority-store-unsafe for a root below either root, for mode 755 and for a
        file of mode 644 inside; nothing is read or written; an export archive holds no file of it."""

    @unbuilt(9)
    def test_R9_store_layout(self):
        """R9: the store of a project holds the seat, the history, the door copies by epoch and the files of each transfer, among
        them the archive of open runs where there were any or the registry was unreadable; beside the projects the host audit,
        the broker key and the signers; the reserved names are not created; no file holds a caretaker request or a push request,
        which intake keeps no copy of, and the relay's results lie below the projection directory.
        Observable: after a whole transfer the store holds exactly the named files (an orphans directory with manifest.json
        and one archive file for each run inside the state root only when runs were archived or the registry was unreadable),
        the tx name has its form, the read-back and result files are numbered from 1 and never beyond 3, and no delegations
        directory or dormancy file exists. After broker intake accepts a caretaker-request envelope, a push-request envelope
        or a push-ack envelope, the store holds no file that it did not hold before, but one line more of the host audit."""

    @unbuilt(10)
    def test_R10_only_the_broker_writes_the_store(self):
        """R10: only the broker and qargi host write below the authority root; lead-side code never opens it, a verb that pushes
        by request (R104) included.
        Observable: every lead-side verb gives the same output and exit status with the authority root absent; no lead-side
        verb changes a file of it."""

    @unbuilt(11)
    def test_R11_seat_record_fields(self):
        """R11: the seat record is one object with schema, project, rev, epoch, state, holder, tx, step, readback, updated_at and
        updated_by, of the stated types.
        Observable: the record after each step has exactly these fields and types; a projection of another shape makes a gated
        verb exit 77 with seat-record-invalid."""

    @unbuilt(12)
    def test_R12_seat_record_is_written_atomically(self):
        """R12: a write locks the store, re-reads, compares rev, writes a new mode-600 file beside the record and renames it.
        Observable: a reader that loops during many writes never sees a partial record; a writer whose rev moved exits 1 with
        seat-changed and writes nothing; the file is mode 600 and rev grows by one per write."""

    @unbuilt(13)
    def test_R13_order_of_writes(self):
        """R13: every step writes its own records, then the seat record, then the projection; at init S3 writes the marker before
        the seat record; S4 publishes the archive between its seat record and its projection, and S5 removes the archived run
        folders before its seat record.
        Observable: with a stop injected after each write of each step, the files written so far are those earlier in that
        order and none later."""

    @unbuilt(14)
    def test_R14_history_line_per_change(self):
        """R14: every change of state appends one line {at, epoch, tx, from_state, to_state, step, kind, by} to the history.
        Observable: after a transfer the history has one line per change in order, and the earlier lines are byte for byte
        unchanged."""

    @unbuilt(15)
    def test_R15_host_audit_line(self):
        """R15: every door call, every step and every qargi host call that passed the outside proof appends {ts, verb, project,
        tx, epoch, detail, by} to the host audit, refused door calls too; a qargi host call that R33 refuses, at its first step or
        by its proof, records nothing.
        Observable: the audit grows by one line per call, a refused assignment included, and by none for a qargi host call
        that exits 1 with host-in-sandbox."""

    @unbuilt(16)
    def test_R16_seat_marker(self):
        """R16: the marker is marshal.seat = {mode, assignment_dir, projection_dir} in the answers; only the broker writes it;
        project set refuses it and import never carries it.
        Observable: qargi project set PROJECT marshal.seat.mode managed is refused and changes nothing; an import of an
        export made from a seated project yields answers without marshal.seat."""

    @unbuilt(17)
    def test_R17_bound_directories_come_from_the_marker(self):
        """R17: the lead side takes the assignment and projection directories from the marker only; an environment variable
        naming either counts in a dev run only.
        Observable: outside a dev run, an environment that points both directories at records of another holder changes no
        gate answer."""

    @unbuilt(18)
    def test_R18_record_form_and_size_limits(self):
        """R18: a record is a UTF-8 JSON object without floats, control characters or unknown fields (the reserved fields and
        the content of a state envelope, whose fields O10 leaves open, excepted; a caretaker-request content has exactly the fields
        runtime and note that R75 names, push-request and push-ack contents follow R105). Closed lists accept only their values.
        Limits are 8 KiB (assignment, fence and caretaker request), 16 KiB (spool state), 16 KiB (push request),
        1 KiB (push acknowledgement), 64 KiB (read-back) and 16 KiB (note text).
        Observable: each violation at the door exits 1 with content-too-large, assignment-invalid or content-invalid as the
        rule says, and the store is unchanged; a state content with a field of its own is accepted; a caretaker-request
        envelope whose content is over 8 KiB exits 1 with content-too-large, one of 8 KiB is accepted, and one whose content
        has a field other than runtime and note, no runtime or a note that is not a string exits 1 with content-invalid."""

    @unbuilt(19)
    def test_R19_assignment_record(self):
        """R19: an assignment has the fields of qargi.assignment/1, among them the clone and the state root, the two places that
        the holder's sandbox can write and the authority side must not trust (R102 asks that there be no other), and the
        tracked paths that a read-only bind hides; init and transfer need all, vacate and unseat carry no to, clone,
        state_root or hidden_tracked; role_name is kebab-case, at most 64, without a colon.
        Observable: the valid example is accepted; each missing field (state_root among them), each field a kind may not carry
        and each bad role_name exits 1 with assignment-invalid."""

    @unbuilt(20)
    def test_R20_fence_record(self):
        """R20: a fence has the fields of qargi.fence/1; method is one of four; process-tree needs owner_confirmed; epoch_ended
        is 0 at init.
        Observable: the valid example is accepted; process-tree without owner_confirmed and an unknown method exit 1 with
        fence-unproven or content-invalid and change nothing."""

    @unbuilt(21)
    def test_R21_projection(self):
        """R21: the projection is one file with the fields of qargi.projection/1, among them the rev of the seat record it was
        written from and, in its holder, the role_name that R24 and R56 compare (not the display id, which holds the epoch),
        replaced by a rename inside its directory at every step.
        Observable: after each step the file has that shape, a new inode and the epoch, tx and rev of the seat record, a holder
        with the kind, role_name, display_id, runtime, unit and clone of the seat record's holder, no temporary file is left in
        the directory, and a projection of another shape makes a gated verb exit 77 with seat-record-invalid."""

    @unbuilt(22)
    def test_R22_reserved_fields_stay_empty(self):
        """R22: delegations and child_units accept only the empty list; an open run's actor is null or a label.
        Observable: a fence with a non-empty child_units exits 1 with content-invalid; every projection written has
        delegations equal to the empty list."""

    # ---- who holds a seat

    @unbuilt(23)
    def test_R23_who_may_hold(self):
        """R23: a seat is held only by the unit an accepted assignment names, from S5 of its transfer to the next fence; no
        verb run in a sandbox makes a unit the holder.
        Observable: the holder of the seat record always equals to.unit of the last committed assignment; no lead-side verb
        changes the holder."""

    @unbuilt(24)
    def test_R24_identity_is_bound_by_the_assignment_file(self):
        """R24: a session is the holder when its assignment file and the projection agree on project, role_name, unit, runtime,
        clone and epoch.
        Observable: with agreeing records a lead-write verb passes; changing any one of the six fields in the assignment file
        makes it exit 77 with records-disagree, previous-epoch or projection-stale."""

    @unbuilt(25)
    def test_R25_display_id_is_derived(self):
        """R25: the display id is <role_name>@e<epoch>, derived from the assignment file, never passed in.
        Observable: marshal status, marshal handoff and a run's record name that id; no option or variable changes it."""

    @unbuilt(26)
    def test_R26_labels_do_not_select_the_holder(self):
        """R26: on a seated project --as, QARGI_LEAD, QARGI_NESTED and the actor label change no gate answer and no display id.
        Observable: the gate's answer and the display id are the same with each of them set to another lead's name, for a
        holder and for a session that is refused."""

    @unbuilt(27)
    def test_R27_only_the_door_changes_the_holder(self):
        """R27: on a seated project marshal claim, take and release change nothing; takeover, forget, resign, key and signers
        are class owner.
        Observable: the first three exit 1 with seated-project and leave the per-feature record and the seat as they were; the
        others exit 77 with not-assigned for the holder and run only under qargi host."""

    @unbuilt(28)
    def test_R28_the_order_is_a_label(self):
        """R28: an assignment needs ordered_by, which the broker trusts as given.
        Observable: an assignment without ordered_by exits 1 with assignment-invalid; one with any non-empty value is accepted
        and the value is stored unchanged."""

    # ---- the door and the broker

    @unbuilt(29)
    def test_R29_the_door_checks_form_and_leaves_the_store(self):
        """R29: the door verbs read one record from standard input and check its form against the contract and the seat; a
        refused call leaves the store as it was apart from its audit line.
        Observable: a wrong project, an epoch gap, a fence for another epoch or unit, a fence that carries a field of the
        order: each exits 1 and every file of the store but the host audit is byte for byte unchanged."""

    @unbuilt(30)
    def test_R30_git_from_the_mirror_only(self):
        """R30: the broker reads git only from the mirror the assignment names, with the environment for an untrusted tree, and
        never runs git in a clone.
        Observable: with a hook, an alias and an fsmonitor command planted in the configuration of the clone and of the
        mirror, a canary file is untouched after a whole transfer."""

    @unbuilt(31)
    def test_R31_the_broker_leaves_the_role_state(self):
        """R31: the broker never writes below a role's state root, the location state_root of its assignment names, and reads
        nothing there by path, except, while no unit of the role exists (the seat is fenced), the registry of the role's open
        runs (the file local-runs.jsonl, at most 8 MiB, lead-stated: it only directs the walk of R91) and the archive and
        removal of run folders.
        Observable: the role's state root is byte for byte the same before and after S1 to S6 with no open run; a record of
        every path that the broker opens below it shows the registry and the run folders only, and only between the fence and
        S5; a transfer completes with that root unreadable, the manifest saying that the registry was unreadable; a registry
        that names a folder outside the state root, or a link, makes the broker read nothing outside it."""

    @unbuilt(32)
    def test_R32_spool_envelope(self):
        """R32: lead content reaches the authority side as a spool envelope {schema, project, epoch, tx, kind, sha256, bytes},
        every field mandatory, followed by the content, written by one of the verbs of R96 or R104 (which take project, epoch and
        tx from the projection) and passed through broker intake, which takes it only when project, epoch and tx are the seat
        record's, stores the content of a state and of a readback envelope and keeps no copy of a caretaker-request,
        push-request or push-ack.
        Observable: a valid state or readback envelope is stored; a valid caretaker-request envelope is accepted (exit 0) and
        stores nothing but its audit line, as does a valid push-request or push-ack envelope while the seat is held by a lead.
        One over the limit of its kind exits 1 with content-too-large. A malformed
        one, a missing or null field, a wrong digest or length, another project, another epoch and another tx (the envelope of
        an aborted transfer, for one) exit 1 with content-invalid; the store is unchanged. A push-request or push-ack while the seat
        is vacant, in transfer or held by a caretaker also gives content-invalid, exit 1."""

    @unbuilt(33)
    def test_R33_owner_verbs_go_through_host(self):
        """R33: before anything else qargi host refuses when QARGI_AUTH, QARGI_CONF, QARGI_HOME or QARGI_STATE is set or the run
        is a dev run (the test switch of R103 lifts the refusal of the four variables and no other step), then makes the outside
        proof: the authority root passes R8, a payload (project, epoch, tx, rev: no nonce) that it signs with the broker's private
        key file, with no agent in reach, verifies against the signers line of the projection, and the seat record agrees with the
        projection in epoch, tx and rev; then it appends its audit line and runs the verb. The proof shows that the call reads a
        store, a projection and a key that agree, not that it runs outside a sandbox: it is a guard rail against a mistaken or
        stale lead. No variable, option or file stands for a proof that passed.
        Observable: with the true store the audit line exists before the verb's first effect; with each of the four variables
        set, and in a dev run, it exits 1 with host-in-sandbox before it reads a store; with the test switch honoured (R103) and a
        store the caller made (mode 700, its own key and a copied seat record) it exits 1 with host-in-sandbox, the verb did not
        run and no file changed; the same with the true store and its key file replaced by the public key while an agent that
        holds the private key is reachable through SSH_AUTH_SOCK, with the true key and a seat record whose rev is behind the
        projection, with the true store and an audit log that cannot be appended to, and for a verb that names an unseated
        project; a verb that names no project runs when the proof passes for one seated project and is refused when there is
        none; and, as the limit that Limits names, roots that the test made whole (marker, projection, signers line, key, seat
        record) pass the proof under the honoured switch, which a test keeps so that nobody claims more of it."""

    # ---- the handoff protocol

    @unbuilt(34)
    def test_R34_S1_accept(self):
        """R34: S1 needs a transfer assignment and a held seat, writes the copy, the seat (accepted, new tx) and the projection;
        from then A's lead-write verbs are refused, all but marshal seat state --submit.
        Observable: after S1 the seat and projection say accepted and A's lead-write verb exits 77 with
        transfer-in-progress while its read verb and its marshal seat state --submit pass."""

    @unbuilt(35)
    def test_R35_S2_collect(self):
        """R35: S2 takes A's spool state, which A wrote with marshal seat state --submit and which may be empty, when its
        envelope's project, epoch and tx are the seat record's, and writes the copy, the seat (collected) and the projection;
        it may be skipped.
        Observable: with and without a state the seat reaches collected; a state envelope of another transfer is not taken
        (exit 1, content-invalid); S3 from accepted is accepted too."""

    @unbuilt(36)
    def test_R36_S3_fence(self):
        """R36: S3 needs an accepted fence for the ending epoch and writes the fence copy, the seat (fenced, no holder) and the
        projection; the fence comes before the note, S3 before S4, S5 and S6, and no later step runs without it.
        Observable: with the fence the seat is fenced with holder null; without one, asking for S3 or a later step exits 1
        with fence-required and changes nothing; no note file exists before the fence copy does."""

    @unbuilt(37)
    def test_R37_S4_note(self):
        """R37: after S3 and the archive of open runs the broker builds and signs the note and writes the note files, the seat,
        the published archive and the projection.
        Observable: after S4 the three note files exist, the seat names the note's version and the projection carries the
        note with its digests."""

    @unbuilt(38)
    def test_R38_S5_commit(self):
        """R38: S5 first removes the run folders that were archived whole, then writes the seat (pending-readback, B, the new
        epoch) and the projection; B reads but may not write, its marshal seat readback --submit excepted.
        Observable: after S5 B's read verb and its marshal seat readback --submit pass and its other lead-write verbs exit 77
        with readback-pending; the seat's epoch is the new one; the run folders archived whole were gone before the seat
        changed and the folder of a cut run is still there."""

    @unbuilt(39)
    def test_R39_S6_check(self):
        """R39: S6 checks B's read-back, taken when its envelope's project, epoch and tx are the seat record's; on a match the
        seat is held and B is the lead; without one the seat stays pending-readback and B may read back again, up to three
        compared read-backs for a transfer; one that is refused before the comparison is not counted.
        Observable: a matching read-back gives held with readback matched and B's lead-write verb passes; a failing one exits
        1 with readback-mismatch, stores the result with its attempt and leaves pending-readback; a second, matching one then
        succeeds; after three failed comparisons a fourth read-back exits 1 with readback-exhausted, stores nothing and
        leaves the seat as it was; a read-back refused for its form, for another transfer or for another note version leaves
        the count as it was."""

    @unbuilt(40)
    def test_R40_interruption_and_resume(self):
        """R40: a transfer may stop between any two writes; seat status names the open step, broker run completes it and a
        second broker run changes nothing.
        Observable: for a stop after each write of S1 to S6 and of S3 at init, the state is the one the table gives, seat
        status names the step, broker run reaches the completed state and a second run exits 0 with no file changed."""

    @unbuilt(41)
    def test_R41_re_note(self):
        """R41: when a tip or a stored record changes after S4 and before a match, the note is built again as the next version
        in the same tx.
        Observable: after a tip moves the note has version 2 under the same tx, and a read-back that names version 1 exits 1
        with note-digest-mismatch."""

    @unbuilt(42)
    def test_R42_abort(self):
        """R42: before S3 broker abort returns the seat to held with A; from S3 on it changes nothing.
        Observable: an abort after S1 or S2 gives held at epoch N and A's lead-write verb passes again; an abort after S3,
        S4 or S5 exits 1 with abort-after-fence and the seat is unchanged."""

    @unbuilt(43)
    def test_R43_one_transfer_at_a_time(self):
        """R43: while S1 or S2 is open a new assignment for the project is refused.
        Observable: a second assignment of any kind or role exits 1 with transfer-open and the store is unchanged."""

    @unbuilt(44)
    def test_R44_init(self):
        """R44: a project is seated by an init assignment and a process-tree fence confirmed by the owner with epoch_ended 0; S3
        writes the marker, the seat and the projection in that order; the first holder has epoch 1.
        Observable: after init the marker, the seat and the projection exist and the holder has epoch 1; another fence method
        or a missing confirmation exits 1 with fence-unproven and no marker is written."""

    @unbuilt(45)
    def test_R45_vacate(self):
        """R45: a vacate assignment runs S1 and S3 and leaves the seat vacant; a vacant seat takes a transfer with a no-unit fence.
        Observable: after a vacate the seat is vacant with holder null and a read verb exits 77 with seat-vacant; a transfer
        with a no-unit fence then completes."""

    @unbuilt(46)
    def test_R46_note_content(self):
        """R46: the note has schema qargi.handoff/2 and the listed fields, active features first, lead-written content below
        lead_stated or marked unverified, a text form of at most 16 KiB whose first line names the JSON's digest.
        Observable: a note built from a fixture has exactly those fields, the order, the digest line and the bound; text a
        lead wrote appears nowhere outside lead_stated and the unverified lists."""

    @unbuilt(47)
    def test_R47_note_signature(self):
        """R47: the broker signs the note's payload with its key, and the signers line it writes into the projection names that
        key for the namespaces qargi-handoff and qargi-host; note verify checks both digests, the signature against the
        projection's signers line, and the transfer id and version.
        Observable: note verify exits 0 on the note as written; a changed byte of either form exits 1 with
        note-digest-mismatch; another key, transfer id or version exits 1 with note-invalid; the signers line of every
        projection lists both namespaces."""

    @unbuilt(48)
    def test_R48_read_back_record(self):
        """R48: a read-back is {project, transfer_id, note_sha256, epoch, believes} of schema qargi.readback/1, its transfer_id
        the tx of the envelope that carries it; seat readback --template prints the empty one and seat readback --submit FILE
        writes the filled one into the spool.
        Observable: the template parses, has every field and is accepted when filled in and submitted; an unknown field, or a
        transfer_id that is not the envelope's tx, exits 1 with content-invalid and one over 64 KiB with content-too-large."""

    @unbuilt(49)
    def test_R49_check_of_the_read_back(self):
        """R49: the broker compares the fields of readback_fields with the note, the mirror's tips and the assignment; the
        projection carries the checks with id, ok and reason, never an expected value.
        Observable: a read-back with a wrong develop yields a check with ok false and a reason of the closed list; the
        projection's last_result holds no value of the note or the mirror; the full result is in the store."""

    @unbuilt(50)
    def test_R50_seat_status(self):
        """R50: marshal seat status --json prints one object of schema qargi.seat-status/1 and reads only, in every state.
        Observable: in each state the object has the listed fields and next_action; no file changes; the verb exits 0 for a
        session that every other verb refuses."""

    # ---- exclusivity

    @unbuilt(51)
    def test_R51_one_gate_four_classes(self):
        """R51: every verb has one of the classes always-open, read, lead-write, owner (the broker verbs and qargi host are
        host), the three verbs that write a spool envelope being lead-write and every verb that writes below the config root,
        the clone's runtime configuration or the clone's .git/info/exclude being owner, and one gate in the preamble decides
        before the verb runs; an unseated project costs no extra process. The gate is a guard rail: it refuses a session that
        runs qargi as it is and does not stop a lead that runs code of its own.
        Observable: every verb the commands table describes has a class; a refused verb has no effect at all; for an
        unseated project a command starts the same number of processes as before."""

    @unbuilt(52)
    def test_R52_order_of_the_conditions(self):
        """R52: the conditions are tried in the order of their rules and the first that holds decides; from the held state on,
        class owner is answered not-assigned.
        Observable: for each pair of conditions made to hold at once the earlier one's code is printed; an owner verb in a
        vacant seat gets not-assigned."""

    @unbuilt(53)
    def test_R53_condition_unseated(self):
        """R53: with no marker and readable answers every class passes.
        Observable: one verb of each class passes on an unseated project."""

    @unbuilt(54)
    def test_R54_condition_answers_unreadable_or_invalid(self):
        """R54: with unreadable answers or an invalid marker always-open passes and the other classes are refused.
        Observable: read, lead-write and owner verbs exit 77 with seat-record-invalid; seat status exits 0."""

    @unbuilt(55)
    def test_R55_condition_no_bound_record(self):
        """R55: with the marker set and the assignment file or the projection missing, always-open passes and the other classes
        are refused: what a session the supervising layer did not assign gets.
        Observable: with either file missing, read, lead-write and owner verbs exit 77 with seat-record-missing."""

    @unbuilt(56)
    def test_R56_condition_records_disagree(self):
        """R56: when the projection carries a holder and the assignment file and the projection differ in project, role_name,
        unit, runtime or clone, always-open passes and the other classes are refused; where the holder is null, in fenced and
        in vacant, the condition is skipped.
        Observable: for each of the five fields, read, lead-write and owner verbs exit 77 with records-disagree; in fenced
        and in vacant a session with an assignment file of the seat's epoch gets the answer of R60 or R62
        (transfer-in-progress, seat-vacant) and never records-disagree."""

    @unbuilt(57)
    def test_R57_condition_previous_epoch(self):
        """R57: when the assignment file's epoch is below the projection's, always-open passes and the other classes are
        refused: what a stale lead gets after the cutover.
        Observable: A's read, lead-write and owner verbs exit 77 with previous-epoch after S5."""

    @unbuilt(58)
    def test_R58_condition_projection_stale(self):
        """R58: when the assignment file's epoch is above the projection's, always-open and read pass.
        Observable: a read verb passes; lead-write and owner verbs exit 77 with projection-stale."""

    @unbuilt(59)
    def test_R59_condition_held_by_a_lead(self):
        """R59: in held with a lead holder of the same epoch, always-open, read and lead-write pass.
        Observable: those pass for the holder; an owner verb exits 77 with not-assigned."""

    @unbuilt(60)
    def test_R60_condition_transfer_open(self):
        """R60: in accepted, collected and fenced, always-open and read pass, and of the lead-write verbs only marshal seat
        state --submit, in accepted only.
        Observable: in each of the three states a lead-write verb exits 77 with transfer-in-progress and an owner verb with
        not-assigned; marshal seat state --submit passes in accepted and exits 77 with transfer-in-progress in collected
        and in fenced."""

    @unbuilt(61)
    def test_R61_condition_read_back_pending(self):
        """R61: in pending-readback, always-open and read pass, and of the lead-write verbs only marshal seat readback --submit.
        Observable: B's lead-write verb exits 77 with readback-pending and its owner verb with not-assigned; B's marshal seat
        readback --submit passes; marshal seat state --submit and marshal caretaker request exit 77 with readback-pending."""

    @unbuilt(62)
    def test_R62_condition_vacant(self):
        """R62: in vacant only always-open passes.
        Observable: read and lead-write verbs exit 77 with seat-vacant, an owner verb with not-assigned."""

    @unbuilt(63)
    def test_R63_condition_held_by_a_caretaker(self):
        """R63: in held with a caretaker, always-open and read pass and of the lead-write verbs only env check, doctor, packs
        check and marshal caretaker request, the exceptions of the caretaker's row among the derived classes (R98).
        Observable: the four exceptions pass; every other lead-write verb of the commands table exits 77 with
        caretaker-denied; an owner verb exits 77 with not-assigned, not caretaker-denied."""

    @unbuilt(64)
    def test_R64_condition_no_project_named(self):
        """R64: a verb that names no project is answered by this condition alone: where some project under the config root is
        seated (an answers file that cannot be read or holds an invalid marker counts as seated), it passes unless its class is
        owner, inside a sandbox and outside; the owner runs it through qargi host.
        Observable: with one seated project such an owner verb exits 77 with not-assigned whatever the authority root is
        (absent, the true store, a store the caller made); verbs of the other classes pass; under qargi host with the true
        store the owner verb runs; with no seated project every class passes."""

    @unbuilt(65)
    def test_R65_refusal_line(self):
        """R65: every lead refusal and door refusal prints one line qargi-refusal/1 plus a JSON object {code, exit, verb,
        project, role, epoch, state, tx, detail, schema, kind} of at most 4 KiB on standard error; detail never carries text a lead wrote.
        Observable: every refusal of this file has exactly one such line that parses and whose exit equals the exit status;
        with a marker string planted in every lead-written field the line never contains it."""

    @unbuilt(66)
    def test_R66_exit_statuses(self):
        """R66: 0 done, 1 refused, 2 usage, 3 a refusal that a retry may cure (the remote could not be asked; on a seated project
        also push-remote-unreachable), 4 awaiting remote checks (R104) or a push result (R107), 70 a defect,
        77 a lead refusal; a verb that gets 77 from a verb it runs exits 77 and passes the line on.
        Observable: a flow verb whose inner marshal question is refused by the gate exits 77 and its standard error holds
        the inner refusal line once; a verb that waits for a push result that does not come exits 4 (R107)."""

    @unbuilt(67)
    def test_R67_the_preamble_decides(self):
        """R67: the preamble's first field is ok, refused or usage; refused exits 77, usage exits 2; no answer, another field
        or a gate that fails in any way is gate-error.
        Observable: with the preamble made to print each of ok, refused, usage, nothing and garbage, and the gate made to
        exit 1, 4, 70, 127, 137, be absent or hang, the command exits 0, 77, 2 and 77 with gate-error for all the rest."""

    @unbuilt(68)
    def test_R68_what_is_not_gated(self):
        """R68: the run-event hooks, help, completion, the guard's entry and campaign check --spec are not gated; the --json
        wrapper is gated by the run it wraps and the other campaign verbs before they start.
        Observable: in a vacant seat the ungated entries run; a --json run of a refused verb exits 77; a campaign state verb
        exits 77 before its program starts."""

    @unbuilt(69)
    def test_R69_the_store_checks_again(self):
        """R69: on a seated project a write of a per-feature record reads the projection again inside the feature's lock.
        Observable: with the projection changed to accepted between the preamble and the write, the write is refused with
        exit 77 and the record is unchanged."""

    @unbuilt(70)
    def test_R70_door_refusal_codes(self):
        """R70: the exit-1 codes are a closed list, each raised as the table says, each with the refusal line.
        Observable: each code of the table is produced by its trigger with exit 1; no refusal of the seat verbs prints a code
        outside the two lists."""

    @unbuilt(71)
    def test_R71_per_feature_questions_are_answered_by_the_seat(self):
        """R71: on a seated project marshal check and the flow verbs' question are answered from the projection; set and finish
        pass for the holder; status and handoff name the holder's display id.
        Observable: the holder gets yours and exit 0 on a feature whose record names another lead; a session that is not
        the holder gets exit 77; status and handoff show the display id."""

    @unbuilt(72)
    def test_R72_renewal_is_a_no_op(self):
        """R72: on a seated project marshal renew exits 0 and writes nothing, and local prepare records the holder's display
        id as the run's lead.
        Observable: the per-feature record is byte for byte unchanged after a renew and after a long verb's renewer ran; the
        registry line of a prepared run has the display id."""

    @unbuilt(73)
    def test_R73_unseated_projects_fail_closed(self):
        """R73: on an unseated project the marshal question lets a flow verb or local prepare go on only on exit 0, or on exit
        3 with the override for an unreachable remote.
        Observable: with the question made to exit 70 and 127 the verb stops, names the status and changes nothing; with 3
        and no override it stops; with 3 and the override it goes on."""

    @unbuilt(74)
    def test_R74_shared_backend_and_seat_exclude_each_other(self):
        """R74: on a seated project marshal enable is refused, and a project on the shared refs backend is not seated.
        Observable: both exit 1 with refs-backend-active; the switch file and the store are unchanged."""

    @unbuilt(75)
    def test_R75_caretaker_transitions(self):
        """R75: the rows C1 to C7 are the only caretaker transitions, each with its fence method, steps and read-back; marshal
        caretaker request writes a spool envelope of at most 8 KiB and changes no seat, and broker intake checks it and keeps
        no copy; its content is one JSON object with the fields runtime (mandatory) and note (a string, absent without --note)
        and no other.
        Observable: each of C1 to C4 and C7 completes with its fence and is refused with another method; C4 ends in held
        with readback waived; C5 exits 1 with caretaker-not-vacant, C6 with transfer-open; after marshal caretaker request
        and broker intake the seat record, the projection and the store are unchanged, but for the host audit; a content with
        another field, without runtime or with a note that is not a string exits 1 with content-invalid."""

    # ---- what never transfers

    @unbuilt(76)
    def test_R76_no_approval_from_inside(self):
        """R76: on a seated project a verb given --approved is refused before it does anything, unless a qargi host call that
        passed the outside proof runs it; a guard rail against a mistaken or stale lead, not a hostile one (a lead that runs code
        of its own or presents roots of its own is not stopped by it, which R101, R102, R108 and R89 bound instead).
        Observable: typed without qargi host, each verb that takes --approved exits 1 with approval-refused and leaves no file
        changed, with the true store present and with every variable of a qargi host call set by hand too; under qargi host
        with the true store it is accepted; under qargi host with a store the caller made the call exits 1 with
        host-in-sandbox."""

    @unbuilt(77)
    def test_R77_plan_tokens_do_not_cross(self):
        """R77: qargi host computes a plan token over the plan preceded by a line only it adds, so a lead's token never matches;
        the line is no secret, so this is a guard rail against a token that crosses by mistake and not against a forged one.
        Observable: the token a lead's plan prints is refused under qargi host for the same plan; the token qargi host
        prints is accepted."""

    @unbuilt(78)
    def test_R78_nothing_that_authorizes_is_carried(self):
        """R78: what qargi writes into the note, the seat record, the projection and the results holds no approval text, plan
        token or owner's words, and the note says authority none and lists what not to assume; what a lead wrote (the spool
        copies, the lead-stated parts of the note) may hold any text and is never read as an approval.
        Observable: with a marker string as the approval words of an owner's verb run under qargi host and a known plan token
        that the owner printed, neither occurs in any file of the store, the projection or the note; with the same two strings
        written into the outgoing lead's state and read-back, they occur only in the spool copies and below lead_stated of the
        note (and so in the projection's copy of the note), never in a field that qargi writes; the note has authority none and
        a non-empty do_not_assume; no gate answer, door call or verb changes for their presence: a verb that takes --approved
        and is given none is refused (R76)."""

    @unbuilt(79)
    def test_R79_the_owners_words_stay_with_the_owner(self):
        """R79: the record of a release cut is written below the owner's state root by qargi host, never below a role's state
        root or the authority root.
        Observable: after a cut through qargi host the record exists below the owner's state root and the words occur in no
        file of the role's state root or the authority root."""

    # ---- what is preserved

    @unbuilt(80)
    def test_R80_a_transfer_leaves_the_role_state_alone(self):
        """R80: S1 to S6 change nothing below the role's state root but the run folders R92 removes.
        Observable: the per-feature records, the registry of local runs, the suite records and the audit log have the same
        digests before and after a transfer."""

    @unbuilt(81)
    def test_R81_a_lease_does_not_block_the_successor(self):
        """R81: a per-feature record that names the previous holder with a live lease neither refuses the new holder nor needs
        a takeover.
        Observable: B's feature merge and local prepare pass on such a feature without --approved, and the record names B
        only after B's own verb wrote it."""

    @unbuilt(82)
    def test_R82_open_runs_are_carried_by_name(self):
        """R82: the note lists every open run as {run, feature, state, actor} and the read-back as {run, feature, actor};
        open_runs is a checked field.
        Observable: the note of a fixture with two open runs lists both; a read-back that omits one or adds one exits 1
        with readback-mismatch and a check named open_runs."""

    @unbuilt(83)
    def test_R83_the_evidence_of_a_transfer_is_kept(self):
        """R83: no step removes or rewrites an accepted assignment, a fence, a note version, a read-back or a result; after an
        unseat the store stays, read only.
        Observable: the digests of those files are unchanged by every later step and transfer; after an unseat they exist
        and no file or directory of the project's store has a write bit."""

    @unbuilt(84)
    def test_R84_the_clone_is_handed_over_in_place(self):
        """R84: the clone and the state root stay the role's across epochs; the note lists uncommitted work as lead-stated,
        unverified data and the hidden tracked files as the supervising layer's data, copied from the assignment and not
        lead-stated; a verb that writes below the config root, the clone's runtime configuration or the clone's
        .git/info/exclude is class owner.
        Observable: hidden_tracked of the note equals the assignment's and stands outside lead_stated; uncommitted work is
        marked unverified; each such verb exits 77 with not-assigned for the holder and runs under qargi host."""

    # ---- conditions of the supervising layer

    @unbuilt(85)
    def test_R85_managed_at_fence_time(self):
        """R85: the marker is written only by S3 of an init, after a fence that the owner confirmed; no other verb sets it.
        Observable: no marker exists after S1 of an init or after an init with no or an unconfirmed fence (exit 1,
        fence-required or fence-unproven); it exists after S3; from then a session without a bound assignment exits 77."""

    @unbuilt(86)
    def test_R86_the_undo_is_a_named_owner_step(self):
        """R86: a project is unseated only by an unseat assignment and a fence through broker unseat; the marker goes last,
        after its value is stored; output and audit say the refusals no longer apply.
        Observable: after unseat the answers hold no marker, the transfer's records hold its value, and the output and the
        audit line say so; without the fence it exits 1 with fence-required and the marker stays."""

    @unbuilt(87)
    def test_R87_never_half_managed(self):
        """R87: a project with the marker set is never treated as unseated, whatever is missing or unreadable.
        Observable: with the marker set and, in turn, no assignment file, an unreadable one, no projection and a partly valid
        marker, a lead-write verb exits 77 and no per-feature record changes."""

    @unbuilt(88)
    def test_R88_no_path_is_followed_through_a_link(self):
        """R88: every path a seat verb reads or writes is resolved one component at a time without following a symbolic link,
        at the time of use; the path of a root is resolved once and what it resolves to must pass an owner-only check as in
        R8 before anything below it is opened. This includes the paths below remote/ and push/ in the projection directory.
        Observable: for each row of the table, a symbolic link put in place of the file and of each directory component
        after it was recorded makes the authority side exit 1 with symlink-refused and the gate exit 77 with
        seat-record-invalid, and the link's target is neither read nor written (a link inside a run folder is no path
        component: R91 records it by type, and a link in place of the registry of open runs makes the registry unreadable, R91);
        a root that resolves to a directory of another owner, or one that group or others can enter, makes the authority side
        exit 1 with authority-store-unsafe and the gate exit 77 with seat-record-invalid, and nothing below it is opened."""

    @unbuilt(89)
    def test_R89_the_authority_side_avoids_the_places_the_assignment_declares_writable(self):
        """R89: authority-side code uses no path with a component a sandbox can write, but for what it reads below the declared
        state root while no unit of the role exists (R31, R97): the registry of the role's open runs, which is lead-stated and
        only directs a no-follow walk below that root, and the run folders; qargi knows what a sandbox can write from the clone
        and the state root that the assignment declares, and that there is no other such place that the authority side reads
        is the supervising layer's condition (R102); the assignment directory, the projection directory, the mirror and the
        authority and config roots are refused when equal to, below or containing either; who owns a path is not the test.
        Observable: an assignment whose mirror lies below its clone, equals its state root or contains its clone exits 1 with
        assignment-invalid; a marker whose directory lies below the declared state root makes authority-side verbs exit 1
        with authority-store-unsafe; a path outside both declared locations is accepted whoever owns its components, which is
        the limit that R102 names: qargi does not see a place the assignment does not declare; below the declared state root
        the broker opens the registry and the run folders only, and only between the fence and S5."""

    @unbuilt(90)
    def test_R90_archive_before_remove(self):
        """R90: nothing is removed before an archive of it exists and was read back and compared; the only removals are the
        open run folders after a fence and the marker at an unseat.
        Observable: with the archive write made to fail or the read-back made to differ, the run folder and the marker are
        still there and the step is open; no other file of the store or the role's state is ever removed."""

    @unbuilt(91)
    def test_R91_the_archive_of_open_runs(self):
        """R91: after S3 and before the note of S4 the broker reads the role's registry of open runs (R31) and archives the open
        run folders that it names, of the role whose epoch ended, walking only below the state_root of that epoch's assignment:
        one archive file for each run and manifest.json, owner only, verified by reading it back; it opens only regular files,
        with no-follow and non-blocking flags, and records every other entry by its path and type; a file it cannot read marks
        its run cut and kept, and the step goes on; the limits are 64 MiB of file content for each run and, for a transfer, 32
        runs and 256 MiB, files stored whole in the byte order of their paths; a registry that is absent lists no run and
        leaves no trace, and one that is not a regular file, is over its limit, cannot be read or has a line that does not name
        a run and its folder is unreadable and lists none: the manifest says so, no folder is read or removed for it and the
        step goes on; an init reads no registry and archives nothing.
        Observable: after S4 the manifest names each of the first 32 open runs with its feature, whether it lies outside the
        state root, the count and size of its regular files and of those stored, the entries recorded by type only, the files
        it could not read, the digest of its archive file and cut, and counts the runs beyond the 32nd (left_out), and says
        what the registry was (registry: read or unreadable); the files are mode 600; a run of 64 MiB and one byte is
        marked cut and the files stored are the first of its paths in byte order; a transfer whose runs hold more than 256 MiB
        marks the run that finds no room cut with nothing stored; a named pipe in a run folder is recorded by type and the walk
        does not block on it, a symbolic link or a device node is recorded by type and never followed or opened; a file made
        unreadable marks its run cut, the folder stays and S4 and S5 complete; a run that the registry places outside the state
        root is listed as outside and its folder is neither read nor changed; with the registry replaced by a link or by a
        named pipe, over 8 MiB, unreadable or holding a line that names no run, S4 and S5 complete, no folder of the role is
        read or removed, and the manifest and the note say that the registry was unreadable; with no registry nothing is
        written for it."""

    @unbuilt(92)
    def test_R92_orphans_are_named_published_then_removed(self):
        """R92: the note lists every archived run as a lead-stated orphan with the digest of its archive file; S4 publishes the
        manifest and the archive files read only below the projection directory, where the successor reads them; a run folder
        is removed only when its archive holds it whole, is verified and published and the note that names it is written, as
        the first act of S5; a run that was cut stays, and so does a run that the transfer left out, of which the note carries
        the number; where the registry was unreadable the note says so.
        Observable: with a stop between archive, note, publication and removal the folder exists until all three are written;
        the published files have the digests the note names and no write bit; the note's orphans equal the manifest's runs;
        the folder of a cut run and of a left-out run is still there after S5; no run of the registry is absent from both the
        note and the role's state; with an unreadable registry the note says so, below lead_stated; no gate answer changes with
        a file below the published directory."""

    # ---- the coordinator's place

    @unbuilt(93)
    def test_R93_coordinator_values_are_reserved_and_refused(self):
        """R93: an assignment with seat_role coordinator or kind delegate or undelegate is refused, the gate raises no code in
        its reserved place, and the coordinator's row among the derived classes is reserved too.
        Observable: each of the three exits 1 with assignment-invalid and the store is unchanged."""

    @unbuilt(94)
    def test_R94_the_actor_label_is_attribution(self):
        """R94: the actor label is recorded on a run and never makes the gate pass a verb it refuses without the label.
        Observable: for every class and state the gate's answer with a label equals its answer without one; the label
        appears as actor on the run and in the note, and nowhere as a holder."""

    @unbuilt(95)
    def test_R95_a_coordinator_is_the_holder_to_the_gate(self):
        """R95: a helper inside the lead's session shares its assignment file and is answered as the holder.
        Observable: a verb run with the holder's records and a label gets the holder's answer, and the store holds no record
        of a delegation."""

    # ---- rules added in revision 2 of the contract (in the page each stands in the section of its subject)

    @unbuilt(96)
    def test_R96_the_spool_writing_verbs(self):
        """R96: marshal seat state --submit, marshal seat readback --submit and marshal caretaker request each write one spool
        envelope (state, readback, caretaker-request) and nothing else; they are lead-write verbs, and each passes in the state
        that asks for its envelope: accepted, pending-readback, held by a caretaker; each stamps its envelope with the project,
        epoch and tx of the projection, and S2 and S6 take an envelope of the open transfer only.
        Observable: in accepted A's state --submit passes while its other lead-write verbs exit 77 with transfer-in-progress,
        and in collected it exits 77 too; in pending-readback B's readback --submit passes while its other lead-write verbs
        exit 77 with readback-pending; after each passing call exactly one new file exists below the state root, its envelope
        has the projection's project, epoch and tx, and no record of the project, no run and nothing in the repository
        changed; an envelope left over from an earlier transfer is not taken by S2 or S6."""

    @unbuilt(97)
    def test_R97_no_unit_of_the_role_between_the_fence_and_S5(self):
        """R97: the supervising layer does not start B's unit before S5 is written; from the fence until then no unit of the
        role exists, and only then does the broker read (the registry and the run folders) or remove below the role's state
        root.
        Observable: the archive, the publication and the removal are complete before the seat write of S5; seat status
        names the start of B's unit as the next action only after S5; a session with B's assignment file before S5 gets
        exit 77 with projection-stale for a lead-write verb; after S5 no broker step opens a path below the role's state
        root, the registry included."""

    @unbuilt(98)
    def test_R98_derived_classes(self):
        """R98: a derived class is answered as the lead is, less what its row takes away; the description of the commands
        carries one row (class, base rule, exceptions) for each: caretaker, with the exceptions env check, doctor, packs check
        and marshal caretaker request, and a reserved row for coordinator that nothing reads.
        Observable: the table has exactly these two rows; the verbs that pass for a caretaker in held (R63) are the
        exceptions of its row and no others; no assignment and no gate answer uses the coordinator's row."""

    @unbuilt(99)
    def test_R99_placeholders_are_the_supervising_layers(self):
        """R99: the supervising layer makes the placeholders of its read-only binds and records them in the clone's
        .git/info/exclude; qargi makes none, every qargi verb that writes that file is class owner, and the broker writes
        nothing below a clone.
        Observable: each verb of the commands description that writes the clone's .git/info/exclude exits 77 with
        not-assigned for the holder and changes nothing; after a whole transfer no file below the clone has changed, that
        file included."""

    @unbuilt(100)
    def test_R100_a_hidden_tracked_copy_is_an_intake_item(self):
        """R100: a tracked path that a read-only bind hides is listed in hidden_tracked of the assignment and carried
        unchanged by the note; a change to it is an intake item for the owner at the reviewed merge, which the text form of
        the note says for every listed path; no seat verb writes a listed path.
        Observable: hidden_tracked of the note equals the assignment's; the text form names each listed path as an intake
        item for the owner; after a whole transfer no listed path has changed in the clone or in the mirror."""

    # ---- rules added in revision 3 of the contract (in the page each stands in the section of its subject)

    @unbuilt(101)
    def test_R101_what_a_sandbox_never_holds(self):
        """R101: the supervising layer binds none of $AUTH, the broker's private key or a copy of it, an agent socket or other
        service that holds or signs with the key, a credential with which an approved verb makes a remote act, any token of a
        hosting service (one that only reads included), the relay's key or a way to make the relay push but a request, a marshal
        key, or a private key that a trust set of the authority side lists into the sandbox of a unit; a key may be there only
        when nothing outside acts on its signature alone, so the lead's grantee key, below its state root and new at every epoch,
        is allowed; qargi keeps every lead-side verb independent of all of it, reads the key on the authority side only and
        refuses a qargi host call that cannot read it.
        Observable: every lead-side verb gives the same output and exit status with $AUTH, the key, every agent socket and
        every remote credential absent as with them present, and opens no path below $AUTH; qargi host, called where none of
        them is readable, exits 1 with host-in-sandbox and the verb did not run. What the supervising layer binds is not
        observable by qargi: its own qualification of a sandbox shows it, by these checks run from inside the sandbox of a
        unit: a stat of $AUTH (at the path where the authority side resolves it) and a stat of $CONF/credentials/ both fail; no
        agent socket that the sandbox can reach offers a key that is in the signers line of the projection or another trust set;
        no push credential, no token of a hosting service and no login of a cloud service that the layer knows of can be read,
        the relay's key and a token that only reads among them; no private key that can be read has its public half in a trust
        set of the authority side (the broker's signers, the owner signers, .check-record/allowed_signers), no marshal key can be
        read, and the grantee key lies below the state root and is not a key of an earlier epoch."""

    @unbuilt(102)
    def test_R102_a_sandbox_writes_the_two_declared_places_and_no_other(self):
        """R102: the places a unit's sandbox can write are the clone and the state root that its assignment declares, and the
        supervising layer sees to it that there is no other that the authority side reads or writes (every root and directory
        of the page, the qargi code and its tools, the temporary directory of authority-side code), the registry of the role's
        open runs and the run folders of R91 excepted while no unit of the role exists; authority-side code puts its scratch
        files below the directory that TMPDIR names.
        Observable: with TMPDIR set to a directory the test made, every scratch file of a broker step and of a qargi host call
        appears there and nowhere else (none below a clone, a state root, the projection directory or the shared temporary
        directory of the system); the door refuses every overlap with the declared places (R89). What a sandbox can write
        beyond them is not observable by qargi: the supervising layer's own qualification of a sandbox shows it, by this check
        run from inside: a file that it writes into the sandbox's TMPDIR and into every other place outside the clone and the
        state root that the sandbox can write is not visible at the authority side's paths."""

    # ---- rules added in revision 4 of the contract (in the page each stands in the section of its subject)

    @unbuilt(103)
    def test_R103_the_test_switch_of_qargi_host(self):
        """R103: the one exception to the refusal of the root variables in step 1 of R33 is QARGI_TEST_HOST_ROOTS set to 1, honoured
        only when HOME is set and differs from the home that the password database gives the effective user (each resolved through
        its links) and every one of QARGI_AUTH, QARGI_CONF, QARGI_HOME and QARGI_STATE that is set names a path below HOME (links
        resolved as far as the path exists); it lifts that refusal and no other step, and no verb but qargi host reads it.
        Observable: with the switch set to 1, HOME the home that the password database gives and each of the four variables naming
        a path below it (nothing there need exist), qargi host exits 1 with host-in-sandbox before it reads a store and writes
        nothing; with HOME a scratch directory and, in turn, each of the four variables naming a root outside HOME (HOME itself, a
        sibling of HOME, and a path below HOME through a link that leads out of it among them), it exits 1 with host-in-sandbox the
        same way; with HOME a scratch directory, every variable naming a path below it and a store that the test made whole, step 1
        passes and the proof decides (R33); a switch set to 0, to the empty string or to true is no switch; in a dev run with the
        switch set it exits 1 with host-in-sandbox; no verb but qargi host answers differently with the switch set."""

    # ---- rules added in revision 5 of the contract (in the page each stands in the section of its subject)

    @unbuilt(104)
    def test_R104_a_managed_lead_pushes_by_request(self):
        """R104: on a seated project no lead-side verb runs a push or calls a hosting service, to write or to read; feature start,
        merge and sync, feature finish and push request REF write one push request and read its result; gate run and gate merge
        push no record; the marshal verbs that pushed change nothing (R27); the owner's verbs run through qargi host; what a token
        would read (the checks of a pull request, OWNER_SIGNERS) is read below the projection directory, where the authority side
        publishes qargi.remote-checks/1 for each open pull request's head and qargi.remote-owner-signers/1 for display
        and rehearsal only. A failed or partial fetch leaves both alone.
        Observable: with git and the hosting client replaced by programs that record every call, no verb of the table on a seated
        project makes a push or a call of the hosting client, and each of the first three rows leaves exactly one push-request
        envelope in the spool; the same verbs on an unseated project push as before; a verb that reads the checks of a pull
        request or OWNER_SIGNERS on a seated project reads the published record and nothing else; a missing record or one
        older than 15 minutes for checks or 45 minutes for signers is unknown and never a pass. The same holds for malformed
        or future records, unknown fields, the wrong schema, a different commit, no open matching pull request, an absent
        or empty required list, a missing required check, invalid base64 or a signers digest mismatch. Unknown signers are
        shown as unknown and the copy never supplies trust. With required checks, unknown checks make release status and a
        release finish preview report checks awaited and exit 4 without a token. Without required checks the release verbs
        behave as before and do not use the record. In accepted a verb of the table
        exits 77 with transfer-in-progress and writes no envelope."""

    @unbuilt(105)
    def test_R105_the_push_request(self):
        """R105: a push request is a spool envelope of kind push-request, at most 16 KiB, whose content is the record
        qargi.push-request/1 {schema, id, verb, updates, atomic, scan, gate, authority, by, at}; id is the sha256 of the content
        without it; at is the time of the verb's intent record; authority is none or the ids of the grants and the use statement,
        never a copied chain; it has no address, force option, approval words, plan token or object.
        Observable: the envelope has the projection's project, epoch and tx; its content parses as the record with exactly these
        fields and its id is the sha256 of the content without id; the same verb run twice writes the same bytes; a record of
        more than 16 KiB exits 1 at intake with content-too-large, one with another field, a chain of grants or a force option
        with content-invalid; with marker strings as the owner's words and a plan token in the session, neither occurs in the
        request. On exit 0, 1 or 3 the verb finishes any local branch move and journal entry, ends the intent and
        writes the push-ack envelope last with qargi.push-ack/1 {schema, id, project, epoch, at} for the same request id.
        Exit 4 or 70 writes no acknowledgement. Intake refuses
        content over 1 KiB with content-too-large and a project or epoch different from the envelope's with content-invalid."""

    @unbuilt(106)
    def test_R106_the_push_result(self):
        """R106: the relay answers a request whose content parses and whose id checks out with one record qargi.push-result/1
        at <projection_dir>/<project>/push/<id>.json for the collected spool's project. It copies the intent's at and
        stamps written_at in UTC with microseconds. Under the per-id lock the first result is linked without replacement.
        Pushed and refused are final. Only a result read as unreachable under the lock may be replaced by rename.
        Checks have the form of R49 with ids seat, policy, objects, lease, secret-scan, gate, grant and remote. The first
        failure in R108 order sets code and stops the checks. Each id appears at most once. There is no approval text
        or token and no signature in phase 1.
        Observable: the lead side reads a result only at that path, with no-follow on every component (R88), and finds it by
        the request's id; a result with another state, a check id or code outside the list or an unknown field is not read as
        pushed. An intake refusal gives refused with intake-refused and content-too-large or content-invalid in detail,
        otherwise detail is null. A wrong id or content that is not one JSON object gives no result and the layer logs
        the failure. In step 8 seat-moved changes seat to false without a remote entry and lease-stale changes lease to
        false. Six days after written_at the layer keeps the result even with an acknowledgement and a later seat epoch.
        At 7 days it may remove the result under the lock with either one alone. An acknowledgement for the right id
        but a different project, epoch or spool does not count. With neither condition met it keeps the result until
        30 days, when removal is unconditional. A rerun after removal gets the final state kept by R108. At the size limit with
        nothing removable the layer reports the pause, answers retries and leaves intervention to the owner with qargi host."""

    @unbuilt(107)
    def test_R107_what_the_verb_waits_for_and_reports(self):
        """R107: before writing the request the verb records its id in the intent and notes any result's (written_at, by).
        A feature branch push does not wait. Feature finish and push request wait up to 10 minutes by default and read each
        result through one open in the projection directory. Freshness applies only to unreachable.
        Observable: on a rerun a pre-existing pushed with matching refs exits 0 and moves the local branches. A pre-existing
        refused exits 1 with push-refused, relay_code, intake_code and failed check ids, without copying untrusted text.
        An unchanged unreachable is ignored. A new one or a change in either field alone gives push-remote-unreachable,
        exit 3, even with clock skew. With no accepted result by the bound the verb exits 4 and leaves the request for
        an identical retry. Mismatched pushed refs or an unknown refusal code give exit 70. The gate refuses with 77.
        A pushed result with a failed check or refused without one also gives exit 70 and keeps the intent until the
        owner settles a persistent defect with qargi host. Only exit 0 moves local branches."""

    @unbuilt(108)
    def test_R108_what_the_relay_does_and_checks(self):
        """R108: a condition of the supervising layer: the relay pushes only when the seat (held by a lead, the request's
        project, epoch and tx, checked by broker intake), the closed policy (feature and agent branches create or fast-forward;
        develop only a --no-ff merge onto its old tip with a grant; refs/check-record/1 only for the authority side's own gate;
        refs/qargi, master and tags refused), the objects (exact ids fetched from the clone with hooks, filters, alternates and
        config ignored, then fsck and a byte limit), the destination leases, its own secret scan in the mirror from the
        destination's tip (for creation a merge base with a remote tip read live in step 1), the gate record of develop
        looked up by key and made by a gate user whose key is in no sandbox, and grants read from the authority side's import
        all pass. It takes no field of the request as evidence; a managed lead fetches from the mirror; results are unsigned in
        phase 1; until grants exist the owner's qargi host feature finish moves develop.
        Observable: what the relay does is not observable by qargi; on qargi's side broker intake refuses a push-request whose
        project, epoch or tx is not the seat record's with exit 1 and content-invalid (R32), does the same while the seat is
        not held by a lead, and appends its audit line either way; the relay's own conformance shows the rest, by a request for each row of
        the policy and a request whose scan and gate fields name a range and a record that do not exist. A final result
        stops work under the lock. The relay durably records id and updates under the lock before pushing. Under the
        same lock it records final state, code and written_at before publication and keeps the record for the life of
        the project's mirror. After a crash between those writes or after result removal, even if the seat and refs
        have changed, it re-publishes pushed or the same refusal code without repeating checks and logs the replay.
        Each replay has a fresh (written_at, by) pair. Its checks show no failure for pushed or exactly one failure
        for refused under the kept code's check id.
        With no final state, the seat changed and every ref at new, it recovers pushed before intake
        without pushing again. With no attempt, matching refs do not suffice.
        The scan uses only the authority side's allowlist and covers commits on
        the mirror's develop absent from the remote. Only pass with exit 0 passes. A finding outside the allowlist gives
        secret-scan-found and a scan that cannot run gives secret-scan-unavailable.
        A changed broker seat record before the push gives seat-moved even when the projection lags. A change just after
        it gives a seat-changed-after-push event in the supervising layer's own log and a report to the owner, with no undo."""


if __name__ == "__main__":
    unittest.main()

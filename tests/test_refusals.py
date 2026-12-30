#!/usr/bin/env python3
"""The catalogue of refusals (lib/refusals.json) and lib/refusal.py: the schema and its lint, the renderer (the contract line, the human lines, a
digest for what a lead chose, a list as three and +N, `notice`), the codes a source file raises against the catalogue, the seat codes against the
contract page (skipped, with a line saying so, when the page is absent), the generated page and the ratchet of unclassified `die` calls.
Offline; a scratch home; no project. Run: python3 tests/test_refusals.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
import refusal as R  # noqa: E402

PY = [sys.executable, "-B", "-I"]


def real():
    return R.load(ROOT)


def entry(**over):
    """A catalogue entry that passes the lint, changed by over."""
    e = {"rule": "A rule", "why": "a reason", "class": "demo", "exit": 1, "status": "live",
         "fields": {"verb": "verb", "moved": "label-list", "ref": "ref", "refs": "ref-list", "n": "count", "context": "enum:lead,host"},
         "message": "{verb} moved {moved} at {ref} ({refs}, {n})",
         "next": {"lead": "lead: fix {ref}", "host": "host: fix {ref}"}}
    e.update(over)
    return e


def demo(**over):
    return {"schema": 1, "codes": {"demo-code": entry(**over)}}


class Tree(unittest.TestCase):
    """A scratch root laid out like the repository, for the checks that read files."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="refroot.")
        self.addCleanup(shutil.rmtree, self.root, True)
        for d in ("lib", "docs/reference", "tests"):
            os.makedirs(os.path.join(self.root, d))

    def put(self, rel, text):
        with open(os.path.join(self.root, rel), "w", encoding="utf-8") as f:
            f.write(text)

    def cat(self, cat):
        self.put(R.CATALOGUE, json.dumps(cat))


class TheCatalogue(unittest.TestCase):
    def test_local_dispatch_requires_a_sandbox(self):
        entry = real()["codes"]["member-sandbox-off"]
        self.assertEqual((entry["class"], entry["status"], entry["exit"]), ("seat-door", "live", 1))
        self.assertIn("Reviews always require a sandbox", entry["message"])
        for advice in entry["next"].values():
            for phrase in ("member-sandbox", "qargi doctor PROJECT", "owner", "writes", "qargi provider accept NAME --surface local --no-sandbox"):
                self.assertIn(phrase, advice)

    def test_nested_skill_sites_only_name_verbs_that_emit_the_structured_refusal(self):
        sites = real()["codes"]["skill-md-nested"]["sites"]
        self.assertEqual({v for site in sites for v in site["verbs"]},
                         {"skill import", "skill update", "skill seal", "packs apply", "packs render", "packs load"})

    def test_the_real_catalogue_passes_the_lint(self):
        problems, notes = R.check(ROOT)
        self.assertEqual(problems, [])

    def test_it_holds_the_verify_environment_codes_the_design_codes_and_the_seat_codes(self):
        codes = real()["codes"]
        self.assertTrue(any(e["class"] == "verify-environment" for e in codes.values()))
        for c in ("plan-missing", "plan-stale", "approval-missing", "approval-inside-run", "cut-not-covering", "cut-lead-changed", "cut-branch-moved",
                  "cut-fix-outside", "release-notes-empty", "release-fragments-unfolded", "feature-runs-open", "methodology-no-flow", "ro-write-outside", "ro-second-tree",
                  "ro-env-restricted", "member-push", "member-lead-verb", "member-run-record"):
            self.assertIn(c, codes)
        self.assertTrue(any(e["class"] in R.SEAT_CLASSES for e in codes.values()))

    # The codes of the capability, research, import, library, run draft and checkout rules, by class: catalogued before the verbs that raise
    # them, so each of those verbs raises a code that is already here. None starts with the reserved pack- and none exits 3 (only marshal-remote does).
    CAPABILITY_RULES = {
        "capability": ("capability-unknown", "capability-state", "capability-action", "capability-not-met"),
        "research": ("research-online-needed", "research-host-not-listed", "research-address-refused", "research-budget", "research-source-unreachable",
                     "research-entry-mismatch"),
        "acquisition": ("import-url-form", "import-path-form", "import-tree-entry", "import-too-large"),
        "library": ("origin-none", "origin-unconfirmed", "origin-unreachable", "library-drift", "library-local-fork", "library-unapproved"),
        "packs": ("skill-meta-invalid", "skill-md-nested", "tool-unlisted-unattended", "medium-invalid", "medium-unapproved", "medium-member-exec", "medium-judge-answer", "medium-unknown", "medium-role", "medium-mode",
                  "medium-egress", "generator-invalid"),
        "draft": ("draft-run-unverified", "draft-binding", "draft-write-ok", "draft-policy", "draft-not-mergeable", "draft-live-source"),
        "checkout": ("checkout-tracked-conflict",),
    }

    def test_the_codes_of_the_capability_research_import_library_draft_and_checkout_rules_are_live_with_the_verbs_that_raise_them(self):
        codes = real()["codes"]
        want = {c: cls for cls, cs in self.CAPABILITY_RULES.items() for c in cs}
        self.assertEqual(len(want), 39)
        self.assertEqual(sorted(c for c, e in codes.items() if e["class"] in self.CAPABILITY_RULES), sorted(want), "the classes hold these codes and no other")
        for code, cls in want.items():
            with self.subTest(code=code):
                e = codes[code]
                self.assertEqual((e["class"], e["exit"], e["status"]), (cls, 1, "live"))
                self.assertTrue(e.get("sites"), "a live code that no verb raises yet lists its sites")
                for site in e.get("sites") or []:
                    self.assertTrue(site["verbs"] and all(isinstance(v, str) and v.strip() for v in site["verbs"]), site)
                    self.assertTrue(site["text"].startswith("qargi: refused [%s] " % code), site)
                text, rc = R.render(real(), code, [])
                self.assertEqual(rc, 1)
                self.assertIn("qargi: refused [%s] " % code, text)
        self.assertFalse([c for c in codes if c.startswith(R.RESERVED_PREFIX)])
        self.assertNotIn("host", codes["research-host-not-listed"]["fields"], "the host of a redirect is text the source chose: it is not printed")
        self.assertEqual(codes["import-url-form"]["fields"], {"verb": "verb", "part": "enum:scheme,userinfo,query,fragment,host,ref,commit"},
                         "the URL, which may hold a credential, is never a field")

    LEAD_STATE = ("lead-state-member-run", "lead-state-out-invalid", "lead-state-unportable", "lead-state-manifest-invalid", "lead-state-project-mismatch",
                  "lead-state-digest-mismatch", "lead-state-entry-refused", "lead-state-conflict", "lead-state-bundle-invalid", "lead-state-secret",
                  "lead-state-library-refused")

    def test_the_codes_of_the_lead_state_bundle_are_live_raised_by_lib_lead_state_and_name_a_path_only_as_a_digest(self):
        codes = real()["codes"]
        self.assertEqual(sorted(c for c, e in codes.items() if e["class"] == "lead-state"), sorted(self.LEAD_STATE), "the class holds these codes and no other")
        with open(os.path.join(LIB, "lead_state.py"), encoding="utf-8") as f:
            src = f.read()
        for code in self.LEAD_STATE:
            with self.subTest(code=code):
                e = codes[code]
                self.assertEqual((e["class"], e["exit"], e["status"]), ("lead-state", 1, "live"))
                self.assertIn('refusal.refuse("%s"' % code, src, "lib/lead_state.py raises it")
                self.assertEqual(e["fields"].get("verb"), "verb")
        # the conflict names the path it would not write over; the path is lead-chosen, so detail holds its digest and the message the path
        text, rc = R.render(real(), "lead-state-conflict", [("verb", "lead state import"), ("path", "/seat/conf/projects/app.json")])
        self.assertEqual(rc, 1)
        self.assertIn("qargi: refused [lead-state-conflict] lead state import: /seat/conf/projects/app.json is there and differs", text)
        line = json.loads(text.splitlines()[0][len("qargi-refusal/1 "):])
        self.assertEqual(line["detail"], "path=" + R.digest("/seat/conf/projects/app.json"))
        text, rc = R.render(real(), "lead-state-entry-refused", [("verb", "lead state import"), ("path", "records/x"), ("why", "unlisted")])
        self.assertIn("records/x is refused (unlisted)", text)
        self.assertEqual(codes["lead-state-entry-refused"]["fields"]["why"], "enum:path,outside-class,link,not-a-file,unlisted,ref,not-json,answer-path")
        self.assertEqual(codes["lead-state-secret"]["fields"], {"verb": "verb", "why": "enum:finding,not-run"}, "the verdict line names rule, file and line; the secret is never a field")
        self.assertEqual(codes["lead-state-out-invalid"]["fields"]["why"], "enum:link,not-a-directory,not-empty,no-parent,not-writable,inside-qargi,inside-repository")
        with self.assertRaises(R.Defect):
            R.render(real(), "lead-state-bundle-invalid", [("why", "overwrite")])

    def test_it_holds_the_six_codes_of_the_marshal_federation_as_live_codes_of_the_marshal_class(self):
        codes = real()["codes"]
        six = ("marshal-instance-invalid", "marshal-instance-moved", "marshal-switch-old", "marshal-remote-absent", "marshal-key-old",
               "marshal-remote-unfetched")
        for c in six:
            with self.subTest(code=c):
                self.assertEqual((codes[c]["class"], codes[c]["exit"], codes[c]["status"]), ("marshal", 1, "live"))
        self.assertEqual(codes["marshal-remote-unreachable"]["exit"], 3, "the remote that cannot be asked keeps exit 3")
        self.assertEqual(len([c for c in codes if c.startswith("marshal-")]), 11, "the four marshal codes, the six new ones and marshal-remote-unreachable")

    def test_it_holds_the_owner_answer_code_as_a_live_code_of_the_project_rule_class_printed_where_a_change_of_an_owner_answer_is_refused(self):
        e = real()["codes"]["owner-answer-unapproved"]
        self.assertEqual((e["class"], e["exit"], e["status"]), ("project-rule", 1, "live"))
        verbs = {v for site in e["sites"] for v in site["verbs"]}
        self.assertEqual(verbs, {"project set", "project unset", "project init", "project new", "project attach"})
        with open(os.path.join(LIB, "project.sh"), encoding="utf-8") as f:
            self.assertIn("qargi: owner-answer-unapproved:", f.read(), "lib/project.sh prints the code the catalogue lists")
        # the codes of the owner signatures (lib/owner_sig.py) are tested against the module in tests/test_owner_sig.py (class Catalogue)
        self.assertTrue(any(c["class"] == "owner-signature" for c in real()["codes"].values()))

    def test_it_holds_the_project_id_codes_as_live_codes_that_say_what_the_id_is_for(self):
        codes = real()["codes"]
        for c in ("project-id-change", "project-id-taken"):
            with self.subTest(code=c):
                self.assertEqual((codes[c]["class"], codes[c]["exit"], codes[c]["status"]), ("project-rule", 1, "live"))
        self.assertEqual(codes["project-id-change"]["fields"], {"name": "label", "why": "enum:differs-from-stored,none-stored,set-or-unset,not-an-id"})
        self.assertEqual(codes["project-id-taken"]["fields"], {"name": "label", "holder": "label"})
        text, rc = R.render(real(), "project-id-taken", [("name", "alpha"), ("holder", "gamma")])
        self.assertEqual(rc, 1)
        self.assertIn("project alpha", text)
        self.assertIn("project gamma already holds", text)
        text, rc = R.render(real(), "project-id-change", [("name", "acme"), ("why", "none-stored")])
        self.assertEqual(rc, 1)
        self.assertIn("project acme", text)
        self.assertIn("none-stored", text)
        self.assertIn("qargi project id acme prints the stored id", text)
        with self.assertRaises(R.Defect, msg="a reason that is not in the enum is a defect of the caller"):
            R.render(real(), "project-id-change", [("name", "acme"), ("why", "somewhere-else")])

    def test_it_holds_the_two_codes_of_a_push_request_as_planned_codes_of_rule_R107(self):
        """lead-seat R107: a refused push request is push-refused (a door refusal, exit 1, a row of R70); one whose remote the relay could not
        ask is push-remote-unreachable, exit 3, a refusal a retry may cure, in a class of its own so that the door's codes stay the rows of R70."""
        codes = real()["codes"]
        self.assertEqual({c: (codes[c]["class"], codes[c]["exit"], codes[c]["status"]) for c in ("push-refused", "push-remote-unreachable")},
                         {"push-refused": ("seat-door", 1, "planned"), "push-remote-unreachable": ("seat-push", 3, "planned")})
        for c in ("push-refused", "push-remote-unreachable"):
            with self.subTest(code=c):
                self.assertIn("(R107)", codes[c]["rule"])
        refused = codes["push-refused"]
        self.assertEqual(set(refused["fields"]), {"verb", "relay_code", "intake_code", "checks"})
        self.assertEqual(refused["fields"]["verb"], "verb")
        self.assertEqual(refused["fields"]["checks"], "label-list")
        for text in refused["next"].values():
            self.assertIn("read the relay's code", text)
            self.assertNotIn("run the verb again", text)
        self.assertEqual([c for c, e in codes.items() if e["class"] == "seat-push"], ["push-remote-unreachable"])
        self.assertEqual(R.CLASS_EXITS["seat-push"], 3)

    def test_the_two_release_pr_codes_refuse_a_phase_outside_their_lists(self):
        """The catalogue lists the phases of release-pr-identity and release-pr-checks as enums; a phase outside the list is a defect of the caller
        (renderer and command line), never a refusal that names a phase no verb has. The state of the checks is a label, a form and no list."""
        codes = real()["codes"]
        listed = {"release-pr-identity": ["before-push", "after-push", "plan", "apply", "resume", "final"],
                  "release-pr-checks": ["plan", "apply", "resume", "final"]}
        for code, phases in listed.items():
            fields = codes[code]["fields"]
            self.assertEqual((fields["verb"], fields["phase"]), ("verb", "enum:" + ",".join(phases)))
            outside = [p for p in ("before-push", "after-push", "plan", "apply", "resume", "final") if p not in phases]
            outside += ["later", "Final", "", "final,plan", "plan\n", " plan"]
            for phase in phases:
                with self.subTest(code=code, phase=phase):
                    text, rc = R.render(real(), code, [("verb", "release finish"), ("phase", phase)], project="acme")
                    self.assertEqual(rc, 1)
                    self.assertEqual(json.loads(text.split("\n")[0].split(" ", 1)[1])["detail"], "phase=" + phase)
            for phase in outside:
                with self.subTest(code=code, outside=phase), self.assertRaises(R.Defect):
                    R.render(real(), code, [("verb", "release finish"), ("phase", phase)])
                r = subprocess.run(PY + [os.path.join(LIB, "refusal.py"), "refuse", code, "phase=" + phase], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   universal_newlines=True)
                self.assertEqual((r.returncode, r.stdout), (70, ""), r.stderr)
                self.assertTrue(r.stderr.startswith("qargi: defect: "), r.stderr)
        self.assertEqual(codes["release-pr-checks"]["fields"]["checks"], "label", "the state of the checks is no list: only its form is checked")
        for state in ("failing", "pending", "unverified", "unchecked"):
            text, rc = R.render(real(), "release-pr-checks", [("verb", "release finish"), ("phase", "final"), ("checks", state)])
            self.assertEqual(rc, 1)
            self.assertIn("(" + state + ")", text)
        for state in ("Failing", "", "not a label", "failing,pending"):
            with self.subTest(checks=state), self.assertRaises(R.Defect):
                R.render(real(), "release-pr-checks", [("verb", "release finish"), ("phase", "final"), ("checks", state)])

    def test_path_lookup_exits_2(self):
        self.assertEqual({c: e["exit"] for c, e in real()["codes"].items() if e["class"] == "path-lookup"}, {"task-check-path": 2})
        self.assertNotEqual(R.check_catalogue(demo(**{"class": "path-lookup", "exit": 1})), [], "a path-lookup code that exits 1 is a problem")

    def test_runtime_lookup_exits_3(self):
        codes = real()["codes"]
        self.assertEqual(R.CLASS_EXITS["runtime-lookup"], 3)
        self.assertEqual({c: e["exit"] for c, e in codes.items() if e["class"] == "runtime-lookup"}, {"runtime-program-unresolved": 3},
                         "a local run with no native program for the runtime's command exits 3, as lib/runtime_exec.py raises it")
        self.assertEqual(codes["runtime-program-drift"]["exit"], 1, "a pinned file that drifted stays a refusal of state, exit 1")
        self.assertNotEqual(R.check_catalogue(demo(**{"class": "runtime-lookup", "exit": 1})), [], "a runtime-lookup code that exits 1 is a problem")

    def test_push_refused_distinguishes_relay_and_intake_codes(self):
        cat = real()
        push = cat["codes"]["push-refused"]
        fields = push["fields"]
        relay, intake = (R.split_type(fields[name]) for name in ("relay_code", "intake_code"))
        self.assertEqual((relay[0], intake[0]), ("enum", "enum"))
        self.assertCountEqual(intake[1], ["null", "content-too-large", "content-invalid"])
        self.assertTrue(set(relay[1]).isdisjoint(intake[1]))
        # Exercise the renderer with this planned entry in a private test catalogue.
        push["status"] = "live"
        for code, detail, check in (("seat-moved", "null", "seat"), ("intake-refused", "content-invalid", "seat"),
                                    ("intake-refused", "content-too-large", "seat"),
                                    ("secret-scan-found", "null", "secret-scan"),
                                    ("secret-scan-unavailable", "null", "secret-scan")):
            values = dict(verb="push request", relay_code=code, intake_code=detail, checks=check)
            text, rc = R.render(cat, "push-refused", list(values.items()))
            self.assertEqual(rc, 1)
            line = json.loads(text.splitlines()[0].split(" ", 1)[1])
            self.assertEqual(line["verb"], "push request")
            self.assertEqual(line["detail"], f"relay_code={code} intake_code={detail} checks={check}")
        for field, value in (("relay_code", "seat-changed"), ("relay_code", "seat-changed-after-push"),
                             ("relay_code", "unknown-code"), ("intake_code", "seat-moved"),
                             ("intake_code", "seat-changed"), ("intake_code", "push-refused")):
            values = dict(verb="push request", relay_code="intake-refused", intake_code="content-invalid", checks="seat")
            values[field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(R.Defect, f"the field {field}:"):
                R.render(cat, "push-refused", list(values.items()))

    def test_the_key_refusal_names_the_principal_and_the_key_file(self):
        e = real()["codes"]["marshal-key-old"]
        self.assertEqual(e["fields"], {"principal": "name", "keyfile": "path"})
        text, rc = R.render(real(), "marshal-key-old", [("principal", "alice@laptop"), ("keyfile", "/home/a/.config/qargi/credentials/marshal_ed25519")])
        self.assertEqual(rc, 1)
        self.assertIn("principal alice@laptop", text)
        self.assertIn("/home/a/.config/qargi/credentials/marshal_ed25519.pub aside", text)

    def test_each_code_has_every_key_and_its_templates_name_only_its_fields(self):
        for code, e in real()["codes"].items():
            with self.subTest(code=code):
                self.assertTrue({"rule", "why", "class", "exit", "status", "fields", "message", "next"} <= set(e))
                self.assertEqual(set(e["next"]), {"lead", "host"})
                self.assertNotIn("{", e["why"], "why is static")
                for text in (e["message"], e["next"]["lead"], e["next"]["host"]):
                    self.assertLessEqual(set(R.PLACEHOLDER.findall(text)), set(e["fields"]))

    def test_the_lint_rejects_what_breaks_a_rule(self):
        self.assertEqual(R.check_catalogue(demo()), [])
        self.assertEqual(R.check_catalogue(demo(**{"class": "methodology", "exit": 2})), [], "a methodology code exits 2")
        self.assertEqual(R.check_catalogue(demo(**{"class": "marshal-remote", "exit": 3})), [], "a marshal-remote code exits 3")
        self.assertEqual(R.check_catalogue(demo(**{"class": "seat-push", "exit": 3})), [], "a seat-push code exits 3")
        self.assertEqual(R.check_catalogue(demo(**{"class": "marshal", "exit": 1})), [], "a marshal code exits 1")
        cases = {
            "an unknown placeholder": demo(message="{nowhere}"),
            "a why with a placeholder": demo(why="because {verb}"),
            "an exit that no class uses": demo(exit=4),
            "an exit 3 in a class that exits 1": demo(exit=3),
            "a marshal code that exits 3": demo(**{"class": "marshal", "exit": 3}),
            "a marshal-remote code that exits 1": demo(**{"class": "marshal-remote"}),
            "a seat-push code that exits 1": demo(**{"class": "seat-push"}),
            "an exit that is a float": demo(exit=1.0),
            "an exit that is a boolean": demo(exit=True),
            "a seat-gate code that exits 1": demo(**{"class": "seat-gate"}),
            "a methodology code that exits 1": demo(**{"class": "methodology"}),
            "an unknown status": demo(status="maybe"),
            "an unknown field type": demo(fields={"x": "string"}, message="m", next={"lead": "a", "host": "a"}),
            "a next with no host": demo(next={"lead": "x"}),
            "two nexts that differ and no context": demo(fields={"verb": "verb"}, message="{verb}", next={"lead": "a", "host": "b"}),
            "a context that is not lead or host": demo(fields={"context": "enum:lead"}, message="m", next={"lead": "a", "host": "a"}),
            "an extra key": demo(extra=1),
            "an empty rule": demo(rule=" "),
            "a verb field of another type": demo(fields={"verb": "label"}, message="m", next={"lead": "a", "host": "a"}),
        }
        for name, cat in cases.items():
            with self.subTest(name):
                self.assertTrue(R.check_catalogue(cat), name)
        self.assertTrue(R.check_catalogue({"schema": 2, "codes": {}}))
        self.assertTrue(R.check_catalogue({"schema": 1, "codes": {"Bad_Code": entry()}}))
        self.assertEqual(R.check_catalogue({"schema": 1, "codes": {"packet-lost": entry()}}), [], "only the prefix pack- is reserved")
        for code in ("pack-signature", "pack-x"):
            with self.subTest(code):
                self.assertTrue(any("reserved" in m for m in R.check_catalogue({"schema": 1, "codes": {code: entry()}})), "a code that starts with pack- is refused")
        self.assertTrue(R.check_catalogue({"schema": 1, "codes": {}, "extra": 1}))

    def test_a_code_is_never_reused_so_the_file_lists_each_once(self):
        objects = []
        with open(os.path.join(LIB, "refusals.json"), encoding="utf-8") as f:
            json.load(f, object_pairs_hook=lambda pairs: objects.append([k for k, _ in pairs]) or dict(pairs))
        codes = [o for o in objects if "verify-env-invalid" in o]
        self.assertEqual(len(codes), 1)
        self.assertEqual(len(codes[0]), len(set(codes[0])))
        self.assertEqual(len(codes[0]), len(real()["codes"]))


class Rendering(unittest.TestCase):
    def render(self, pairs, cat=None, **kw):
        return R.render(cat or demo(), "demo-code", pairs, **kw)

    def test_a_refusal_prints_the_contract_line_and_the_human_lines(self):
        text, rc = self.render([("verb", "release push"), ("moved", "head"), ("ref", "release/1.4.0"), ("n", "2")], project="acme", role="lead")
        self.assertEqual(rc, 1)
        lines = text.split("\n")
        self.assertTrue(lines[0].startswith("qargi-refusal/1 {"))
        obj = json.loads(lines[0][len("qargi-refusal/1 "):])
        self.assertEqual(list(obj), ["code", "exit", "verb", "project", "role", "epoch", "state", "tx", "detail", "schema", "kind"], "schema and kind are the last two keys")
        self.assertEqual((obj["schema"], obj["kind"]), (1, "qargi-refusal"))
        self.assertIs(type(obj["schema"]), int)
        self.assertEqual(obj["schema"], int(lines[0].split(" ", 1)[0].split("/")[1]), "the number in the prefix and schema are equal")
        self.assertEqual((obj["code"], obj["exit"], obj["verb"], obj["project"], obj["role"]), ("demo-code", 1, "release push", "acme", "lead"))
        self.assertEqual((obj["epoch"], obj["state"], obj["tx"]), (None, None, None))
        self.assertEqual(lines[1], "qargi: refused [demo-code] release push moved head at release/1.4.0 (?, 2)")
        self.assertEqual(lines[2:5], ["  why: a reason", "  next: lead: fix release/1.4.0", ""])
        self.assertTrue(text.endswith("\n"))

    def test_a_code_of_the_class_marshal_remote_exits_3_and_the_line_says_so(self):
        text, rc = self.render([], cat=demo(**{"class": "marshal-remote", "exit": 3}))
        self.assertEqual(rc, 3)
        self.assertEqual(json.loads(text.split("\n")[0].split(" ", 1)[1])["exit"], 3, "exit equals the status of the process")

    def test_the_catalogue_page_shows_the_two_keys_and_the_exit_classes(self):
        page = R.page_text(real())
        self.assertIn('"detail":"moved=head","schema":1,"kind":"qargi-refusal"}', page)
        self.assertIn("marshal-remote", page)

    def test_a_value_a_lead_chose_is_a_digest_in_detail_and_whole_in_the_human_lines(self):
        text, _ = self.render([("ref", "feature/secret-name"), ("refs", "a,b,c,d,e"), ("moved", "head,base"), ("n", "5")])
        obj = json.loads(text.split("\n")[0].split(" ", 1)[1])
        self.assertNotIn("secret-name", obj["detail"])
        self.assertNotIn("a,b", obj["detail"])
        pairs = dict(p.split("=", 1) for p in obj["detail"].split(" "))
        self.assertEqual(list(pairs), ["moved", "ref", "refs", "n"], "the typed fields in the order the catalogue declares them")
        self.assertRegex(pairs["ref"], r"^sha256:[0-9a-f]{12}$")
        self.assertRegex(pairs["refs"], r"^sha256:[0-9a-f]{12}$")
        self.assertEqual((pairs["moved"], pairs["n"]), ("head,base", "5"))
        self.assertIn("feature/secret-name", text.split("\n")[1])
        self.assertIn("(a, b, c +2,", text.split("\n")[1])
        self.assertEqual(pairs["ref"], R.digest("feature/secret-name"))

    def test_a_list_in_detail_has_no_spaces_so_a_pair_ends_at_the_next_space(self):
        text, _ = self.render([("moved", "a,b,c,d,e"), ("n", "1")])
        obj = json.loads(text.split("\n")[0].split(" ", 1)[1])
        self.assertEqual(obj["detail"], "moved=a,b,c,+2 n=1")

    def test_a_list_prints_three_items_and_a_count(self):
        self.assertEqual(R.list_text(["a", "b", "c"]), "a, b, c")
        self.assertEqual(R.list_text(["a", "b", "c", "d"]), "a, b, c +1")
        text, _ = self.render([("moved", "a,b,c,d,e,f")])
        self.assertIn("moved a, b, c +3 at", text.split("\n")[1])

    def test_the_host_reads_its_own_next(self):
        text, _ = self.render([("ref", "x"), ("context", "host")])
        self.assertIn("  next: host: fix x\n", text)
        text, _ = self.render([("ref", "x")])
        self.assertIn("  next: lead: fix x\n", text)

    def test_feature_runs_open_gives_neutral_advice_to_lead_and_host(self):
        cat = real()
        entry = cat["codes"]["feature-runs-open"]
        self.assertEqual(entry["fields"], {"verb": "verb", "count": "count", "runs": "name-list"})
        pairs = [("verb", "feature finish"), ("count", "2"), ("runs", "report,work")]
        text, rc = R.render(cat, "feature-runs-open", pairs)
        self.assertEqual(rc, 1)
        self.assertNotRegex(text, r"patches|verify|merge|discard|drop|close|clean|take .* in|review apply")
        # No context field on this refusal. Both templates must give the rendered advice.
        for who in ("lead", "host"):
            advice = R.fill(entry["next"][who], entry["fields"], dict(pairs), entry["fields"])
            self.assertIn("  next: " + advice + "\n", text)
            self.assertIn("preserve", advice)
            self.assertIn("inspect the private", advice)

    def test_an_absent_verb_reads_this_verb_and_an_absent_field_a_question_mark(self):
        text, _ = self.render([])
        self.assertIn("this verb moved ? at ?", text.split("\n")[1])
        self.assertIsNone(json.loads(text.split("\n")[0].split(" ", 1)[1])["verb"])
        text, _ = self.render([], verb="feature finish")
        self.assertEqual(json.loads(text.split("\n")[0].split(" ", 1)[1])["verb"], "feature finish")
        text, _ = self.render([("verb", "branch prune")], verb="feature finish")
        self.assertEqual(json.loads(text.split("\n")[0].split(" ", 1)[1])["verb"], "branch prune", "the field wins over the default")

    def test_the_project_and_the_role_are_null_unless_they_are_names(self):
        text, _ = self.render([], project="Not A Name!", role="x" * 99)
        obj = json.loads(text.split("\n")[0].split(" ", 1)[1])
        self.assertEqual((obj["project"], obj["role"]), (None, None))

    def test_the_contract_line_stays_under_four_kib(self):
        cat = demo(fields={"refs": "ref-list", "moved": "label-list"}, message="m", next={"lead": "a", "host": "a"})
        many = ",".join("l%d" % i for i in range(2000))
        text, _ = R.render(cat, "demo-code", [("moved", many)])
        self.assertLess(len(text.split("\n")[0].encode()), R.LINE_MAX)

    def test_a_notice_prints_no_contract_line_and_no_refusal_and_exits_0(self):
        text, rc = self.render([("ref", "x")], notice=True)
        self.assertEqual(rc, 0)
        self.assertEqual(text, "qargi: note [demo-code] this verb moved ? at x (?, ?)\n  next: lead: fix x\n")
        self.assertNotIn("qargi-refusal", text)
        self.assertNotIn("refused", text)
        self.assertNotIn("why:", text)

    def test_a_caller_that_is_wrong_is_a_defect(self):
        bad = [("an unknown field", [("nope", "x")]), ("a field twice", [("n", "1"), ("n", "2")]), ("a count that is not one", [("n", "x")]),
               ("a label with a capital", [("moved", "Head")]), ("an empty label", [("moved", "a,,b")]), ("an enum value", [("context", "owner")]),
               ("a ref with a line break", [("ref", "a\nb")]), ("a verb that is not one", [("verb", "Release Push")]), ("an empty ref", [("ref", "")]),
               ("a verb with a trailing line break", [("verb", "release push\n")]), ("a label with a trailing line break", [("moved", "head\n")]),
               ("a count with a trailing line break", [("n", "2\n")])]
        for name, pairs in bad:
            with self.subTest(name), self.assertRaises(R.Defect):
                self.render(pairs)
        with self.assertRaises(R.Defect):
            R.render(demo(), "unknown-code", [])
        text, _ = self.render([], verb="Not A Verb")
        self.assertIsNone(json.loads(text.split("\n")[0].split(" ", 1)[1])["verb"], "a default that is not a verb is no verb, never a defect")
        text, _ = self.render([], verb="release push\n", project="acme\n", role="lead\n")
        obj = json.loads(text.split("\n")[0].split(" ", 1)[1])
        self.assertEqual((obj["verb"], obj["project"], obj["role"]), (None, None, None), "a trailing line break makes none of them a verb or a name")
        for status in ("planned", "withdrawn"):
            with self.subTest(status), self.assertRaises(R.Defect):
                self.render([], cat=demo(status=status))

    def test_the_command_line_exits_with_the_code_and_70_on_a_defect(self):
        def run(*args):
            return subprocess.run(PY + [os.path.join(LIB, "refusal.py")] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        r = run("refuse", "verify-env-signals")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertTrue(r.stderr.startswith("qargi-refusal/1 {"))
        n = run("notice", "verify-env-signals")
        self.assertEqual((n.returncode, n.stdout), (0, ""))
        self.assertTrue(n.stderr.startswith("qargi: note [verify-env-signals] "))
        for args in (("refuse", "nope-code"), ("refuse", "verify-env-signals", "x=1"), ("refuse", "approval-missing"), ("refuse",), ("refuse", "verify-env-signals", "bare")):
            with self.subTest(args=args):
                d = run(*args)
                self.assertEqual((d.returncode, d.stdout), (70, ""), d.stderr)
                self.assertTrue(d.stderr.startswith("qargi: defect: "))
        self.assertEqual(run("nonsense").returncode, 2)


def sh(script, **env):
    """Runs a bash script that has sourced lib/lib.sh, in the scratch home of the test and from the scratch temporary directory (never the
    checkout, which may lie inside a member's run directory: a plan record is refused there, member-lead-verb); (status, standard output,
    standard error)."""
    e = dict(os.environ, **env)
    r = subprocess.run(["bash", "-c", 'set -u; . "$1/lib.sh"; shift; ' + script, "bash", LIB], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, env=e, cwd=tempfile.gettempdir())
    return r.returncode, r.stdout, r.stderr


def contract(err):
    """The JSON object of the contract line in a standard error text."""
    lines = [l for l in err.split("\n") if l.startswith("qargi-refusal/1 ")]
    assert len(lines) == 1, err
    return json.loads(lines[0][len("qargi-refusal/1 "):])


def combined_state(head, results, state=None, total=None):
    """GitHub's answer to the query of the combined state: a count for each result, of check runs and of statuses."""
    if state is None:
        state = "FAILURE" if {"FAILURE", "ERROR", "TIMED_OUT"} & set(results) else "PENDING" if {"IN_PROGRESS", "QUEUED", "PENDING", "EXPECTED"} & set(results) else "SUCCESS"
    statuses = {"ERROR", "EXPECTED", "PENDING"}
    count = lambda some: [{"state": s, "count": results.count(s)} for s in sorted(some)]
    contexts = {"totalCount": len(results) if total is None else total,
                "checkRunCountsByState": count((set(results) | {"FAILURE"}) - statuses), "statusContextCountsByState": count(statuses)}
    return json.dumps({"data": {"repository": {"object": {"oid": head, "statusCheckRollup": {"state": state, "contexts": contexts}}}}})


class TheShellHelpers(unittest.TestCase):
    def release_helper(self, script, **env):
        """Load only the PR helpers, without running a release command."""
        with open(os.path.join(LIB, "release.sh")) as f:
            source = f.read()
        helpers = source[source.index("PR_TOOL="):source.index("pr_checks_print()")]
        return sh('. "$QARGI_TOOL/lib/gitflow.sh"\n' + helpers + '''
            set -eo pipefail
            VER=1.0.0 HOTFIX='' BR=release/1.0.0 PR_REPO=github.com/acme/demo h=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
            ''' + script, **env)

    def test_hosted_ref_read_and_decoder_must_both_succeed(self):
        script = '''
            verb=push PR_STATE=nopr
            pr_find() { :; }
            ghq() {
                [ "$1" = api ] || { echo "unexpected create" >&2; return 1; }
                printf '%s' "$BODY"
                return "$STATUS"
            }
            pr_after_push ""
        '''
        url = "https://api.github.com/repos/acme/demo/git/"
        ref = "refs/heads/release/1.0.0"
        valid = json.dumps(dict(ref=ref, url=url + ref,
                                object=dict(type="commit", sha="a" * 40, url=url + "commits/" + "a" * 40)))
        for status, body in [(0, "{"), (1, valid), (2, "{"), (124, ""), (141, valid), (255, "{")]:
            with self.subTest(status=status):
                rc, out, err = self.release_helper(script, BODY=body, STATUS=str(status))
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn("pushed release/1.0.0, but could not confirm", err)
                self.assertIn("no pull request was created", err)
                self.assertNotIn("unexpected create", err)
                if status:
                    self.assertNotIn("qargi-refusal/1 ", err)
                else:
                    obj = contract(err)
                    self.assertEqual((obj["code"], obj["verb"], obj["detail"]),
                                     ("release-pr-identity", "release push", "phase=after-push"))

    def test_after_push_waits_only_while_the_old_head_is_the_one_difference(self):
        was, new = "b" * 40, "a" * 40

        def rows(*heads, **fields):
            return [dict(dict(number=7, url="https://github.com/acme/demo/pull/7", state="OPEN", baseRefName="master",
                              headRefName="release/1.0.0", headRefOid=head, isCrossRepository=False,
                              headRepository=dict(name="demo"), headRepositoryOwner=dict(login="acme")), **fields)
                    for head in heads]

        other = dict(number=8, url="https://github.com/acme/demo/pull/8")
        cases = [
            ("seen at once", [rows(new)], 0, 0),
            ("seen late", [rows(was), rows(was), rows(new)], 0, 2),
            ("never seen", [rows(was)] * 9, 1, 5),
            ("a third head", [rows("c" * 40), rows(new)], 1, 0),
            ("another number", [rows(was, **other), rows(new)], 1, 0),
            ("another base", [rows(was, baseRefName="develop"), rows(new)], 1, 0),
            ("another branch", [rows(was, headRefName="release/2.0.0"), rows(new)], 1, 0),
            ("closed", [rows(was, state="CLOSED"), rows(new)], 1, 0),
            ("two", [rows(was, new), rows(new)], 1, 0),
            ("gone", [[], rows(new)], 1, 0),
            ("retargeted late", [rows(was), rows(new, baseRefName="develop"), rows(new)], 1, 1),
            ("replaced late", [rows(was), rows(new, **other), rows(new)], 1, 1),
        ]
        for name, answers, status, naps in cases:
            with self.subTest(name):
                rc, out, err = self.release_helper('''
                    verb=push VER=1.0.0 HOTFIX='' CUT='' GH=true PR_STATE=found PR_TARGET="$PR_REPO $PR_BASE $BR" naps=0
                    trap 'echo "naps=$naps"' EXIT
                    pr_target() { :; }
                    sleep() { naps=$((naps + 1)); }
                    ghq() { sed -n "$((naps + 1))p" <<<"$ANSWERS"; }
                    pr_after_push 7 "$WAS"
                ''', ANSWERS="\n".join(map(json.dumps, answers)), WAS=was)
                self.assertEqual((rc, out.splitlines()[-1]), (status, f"naps={naps}"), err)
                if status:
                    obj = contract(err)
                    self.assertEqual((obj["code"], obj["detail"]), ("release-pr-identity", "phase=after-push"))
                    self.assertIn("pushed release/1.0.0, but", err)
                    self.assertEqual("still reports" in err, name == "never seen")
                    self.assertNotIn("updated PR", out)
                else:
                    self.assertIn("updated PR #7", out)

    def test_hosted_ref_status_pairs(self):
        # Exercise the pipeline with errexit enabled. A failed producer
        # takes precedence, including SIGPIPE and simultaneous failures.
        rc, out, err = self.release_helper('''
            ghq() { return "$producer"; }
            python3() { return "$decoder"; }
            for producer in 0 1 2 124 127 141 255; do
                for decoder in 0 1 2 127 141 255; do
                    status_code=0
                    pr_head_confirmed || status_code=$?
                    case $producer:$decoder in
                        0:0) want=0;;
                        0:1) want=1;;
                        *) want=2;;
                    esac
                    [ "$status_code" = "$want" ] || { echo "$producer:$decoder -> $status_code"; exit 1; }
                done
            done
        ''')
        self.assertEqual((rc, out, err), (0, "", ""))

    def test_final_check_results_require_a_compatible_command_status(self):
        script = '''
            verb=finish IGNORE_CHECKS=''
            remote_tip() { RSTATE=found RTIP=$h; }
            g() { echo "refs/heads/$BR $h symref="; }
            pr_find() { PR_STATE=found PR_WHY='' PR_NUM=1; }
            ghq() { printf '%s' "$BODY"; return "$STATUS"; }
            pr_confirm_finish
        '''
        for status, bucket, state in [
                (0, "fail", "failing"), (1, "fail", "failing"), (1, "cancel", "failing"),
                (0, "pending", "pending"), (8, "pending", "pending"), (8, "pass", "pending"),
                (1, "pass", "rejected"), (1, "pending", "rejected"), (8, "fail", "rejected"),
                (124, "fail", "rejected"), (255, "pending", "rejected"), (127, "pass", "unreadable")]:
            with self.subTest(status=status, bucket=bucket):
                body = json.dumps([dict(name="build", bucket=bucket)])
                rc, out, err = self.release_helper(script, STATUS=str(status), BODY=body)
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn(f"checks are {state} at final confirmation: nothing was pushed", err)
                if state in ("failing", "pending"):
                    obj = contract(err)
                    self.assertEqual((obj["code"], obj["verb"], obj["detail"], obj["exit"]),
                                     ("release-pr-checks", "release finish", f"phase=final checks={state}", 1))
                else:
                    self.assertNotIn("qargi-refusal/1 ", err)

    def test_ci_outage_override_is_scoped_and_the_next_read_starts_clean(self):
        script = '''
            verb=finish IGNORE_CHECKS=override PR_SCOPE=confirmed
            CHECKS_FOR='unreadable: gh pr checks failed (exit 124)' CHECKS_SEEN=$CHECKS_FOR
            verified() { echo "$h pass"; }
            remote_tip() { RSTATE=found RTIP=$h; }
            g() { echo "refs/heads/$BR $h symref="; }
            pr_find() { PR_STATE=found PR_WHY='' PR_NUM=1 PR_SCOPE=$SCOPE; }
            ghq() { echo "[{\\"name\\":\\"build\\",\\"bucket\\":\\"$bucket\\"}]"; return "$status"; }
            status=124 bucket=pass
            pr_confirm_finish
            [ "$IGNORED" = 1 ]
            status=1 bucket=fail
            pr_confirm_finish
        '''
        for scope in ("confirmed", "replacement"):
            with self.subTest(scope=scope):
                rc, out, err = self.release_helper(script, SCOPE=scope)
                self.assertEqual(rc, 1, err)
                obj = contract(err)
                if scope == "confirmed":
                    self.assertIn("cannot be read at final confirmation (unreadable: gh pr checks failed (exit 124)); ignored on your word: override", out)
                    self.assertEqual((obj["code"], obj["detail"]), ("release-pr-checks", "phase=final checks=failing"))
                else:
                    self.assertEqual(out, "")
                    self.assertEqual((obj["code"], obj["detail"]), ("release-pr-identity", "phase=final"))

    def test_ci_api_and_decoder_errors_are_not_rejected_evidence(self):
        # Every producer prints the same data even when it fails. A decoder
        # may also fail after writing its full result.
        script = r'''
            verb=finish
            pr_find() { PR_STATE=found PR_WHY='' PR_NUM=1; }
            ghq() {
                case $4 in
                    checks) echo '[{"name":"build","bucket":"pass"}]'; return 0;;
                    */actions/runs\?*) stage=runs;;
                    */contents/*) stage=workflow;;
                    */jobs\?*) stage=jobs;;
                    *) return 99;;
                esac
                echo '{}'
                if [ "$stage" = "$STAGE" ]; then return "$STATUS"; fi
            }
            python3() {
                case $3 in
                    github-run) echo "81 2 .github/workflows/build.yaml";;
                    github-jobs) :;;
                    checks) echo "candidate 1 0 0";;
                    *) command python3 "$@"; return;;
                esac
                if [ "$3" = "$STAGE" ]; then return "$STATUS"; fi
            }
            pr_checks
            [ "$PRC_STATE" = pass ] || pr_checks_refuse "$PHASE" "checks are $PRC_STATE"
        '''
        for stage in ("runs", "workflow", "jobs", "github-run", "github-jobs", "checks"):
            for status in (0, 1, 127):
                phase = {"runs": "plan", "workflow": "apply"}.get(stage, "resume")
                with self.subTest(stage=stage, status=status):
                    rc, out, err = self.release_helper(script, STAGE=stage, STATUS=str(status), PHASE=phase)
                    if not status:
                        self.assertEqual((rc, out, err), (0, "", ""))
                        continue
                    self.assertEqual((rc, out), (1, ""), err)
                    self.assertIn("checks are rejected" if status == 1 and stage.startswith("github-") else "checks are unreadable", err)
                    if status == 1 and stage.startswith("github-"):
                        obj = contract(err)
                        self.assertEqual((obj["code"], obj["verb"], obj["detail"], obj["exit"]),
                                         ("release-pr-checks", "release finish", f"phase={phase} checks=rejected", 1))
                    else:
                        self.assertNotIn("qargi-refusal/1 ", err)

    def test_one_function_decides_at_every_phase_and_words_cover_only_the_state_they_were_given_for(self):
        words = "the owner's words 7f3a"
        script = '''
            verb=finish IGNORE_CHECKS=$WORDS PRC_STATE=$STATE PRC_WHY=$WHY PRC_ERROR='' PRC_REASON='' IGNORED='' nm=''
            CHECKS_FOR=$FOR CHECKS_SEEN=$SEEN
            verified() { printf '%s\\n' "$RECORD"; }
            rec() { printf '%s\\n' "$RECFILE"; }   # the record file that verified read: one of a run on another host does not count (local_pass)
            if [ -n "$TREE" ]; then nm=bbbb; fi
            g() {
                case "$*" in
                    *"bbbb^{tree}") echo "$TREE";; *"$h^{tree}") echo tree-of-head;; *refs/heads/master) echo cccc;;
                    "ls-tree --name-only cccc -- .github/workflows/") echo "$MASTER";; "ls-tree --name-only $h -- .github/workflows/") echo "$HEAD_FILES";; *) exit 70;;
                esac
            }
            checks_decide "$PHASE"
            echo "went on, ignored=$IGNORED, for=$CHECKS_FOR"
            verb=finish PR_SCOPE=scope; checks_audit
        '''
        head = "a" * 40

        tmp = tempfile.mkdtemp(prefix="localpass.")
        self.addCleanup(shutil.rmtree, tmp, True)
        local, remote = os.path.join(tmp, "local.json"), os.path.join(tmp, "remote.json")
        with open(local, "w") as f:
            json.dump({"sha": head, "result": "pass"}, f)
        with open(remote, "w") as f:
            json.dump({"sha": head, "result": "pass", "remote": {"principal": "qargi-b"}}, f)

        def run(phase, state, given=words, why="", asked=None, seen=None, record=head + " pass", tree="", master="", files="", recfile=local):
            line = state + (": " + why if why else "")
            return self.release_helper(script, PHASE=phase, STATE=state, WHY=why, WORDS=given, RECORD=record, TREE=tree, MASTER=master, HEAD_FILES=files, RECFILE=recfile,
                                       FOR=line if asked is None else asked, SEEN=line if seen is None else seen)

        def refused(result, phase, state, *texts):
            rc, out, err = result
            self.assertEqual((rc, out), (1, ""), err)
            obj = contract(err)
            self.assertEqual((obj["code"], obj["verb"], obj["detail"]), ("release-pr-checks", "release finish", f"phase={phase} checks={state}"))
            for text in texts:
                self.assertIn(text, err)
            self.assertNotIn(words, err)

        coverable = [("unreadable", "pull request lookup failed"), ("nogh", "gh is not installed"), ("noauth", ""), ("unsupported", ""),
                     ("noci", "no workflow under .github/workflows/ at the released head"),
                     ("outside", "every reported check passed, and no workflow can prove them")]
        lasting = ("unsupported", "noci", "outside")
        for phase in ("plan", "apply", "resume", "final"):
            with self.subTest(phase=phase, state="pass"):
                rc, out, err = run(phase, "pass")
                self.assertEqual((rc, err), (0, ""))
                self.assertIn("went on, ignored=, for=pass", out)
            # Read and not passed, a missing pull request and a state nobody knows refuse whatever words are given.
            for state in ("failing", "pending", "rejected", "nochecks", "nopr", "later"):
                with self.subTest(phase=phase, state=state):
                    refused(run(phase, state), phase, state, "--ignore-checks does not cover this")
                    rc, out, err = run(phase, state, given="")
                    self.assertEqual((rc, out), (1, ""), err)
                    self.assertNotIn("--ignore-checks", err, "no way past is offered that does not help")
            for state, why in coverable:
                with self.subTest(phase=phase, state=state):
                    rc, out, err = run(phase, state, why=why)
                    self.assertEqual((rc, err), (0, ""))
                    self.assertIn("went on, ignored=" + ("" if phase == "plan" else "1"), out)
                    self.assertIn(words, out)
                    rc, out, err = run(phase, state, given="", why=why)
                    self.assertEqual((rc, out), (1, ""), "without words nothing is passed over")
                    # Nobody can make checks readable or prove them where there is no adapter or no workflow.
                    self.assertEqual("Make them readable" in err, state not in lasting, err)
                    self.assertIn("Prepare the finish again" if phase == "resume" and state in lasting else "--ignore-checks", err)
                    # The local pass: none, a failed one, and one of another commit.
                    for record in ("", head + " fail", "b" * 40 + " pass"):
                        refused(run(phase, state, why=why, record=record), phase, state, "run qargi release verify 1.0.0")
                    # A pass of the released head made on another host (the member `remote`) serves feature finish only.
                    refused(run(phase, state, why=why, recfile=remote), phase, state,
                            f"the passing run of the whole suite at {head[:12]} was made on another host (qargi-b, by qargi feature verify --on), "
                            "and such a run serves feature finish only, never a release: run the whole suite on this host (qargi release verify 1.0.0)")
                    if phase == "plan":
                        continue
                    for asked in ("pass", "", "unreadable: gh pr checks failed (exit 124)"):
                        refused(run(phase, state, why=why, asked=asked), phase, state, "do not cover this one", asked or "not recorded")
                    if phase != "resume":
                        refused(run(phase, state, why=why, seen="pass"), phase, state, "in another state (pass)")
                    refused(run(phase, state, why=why, tree="tree-of-master"), phase, state, "the merge into master has another tree")
                    self.assertEqual(run(phase, state, why=why, tree="tree-of-head")[0], 0)
        # A release may drop workflow files of master, and says so: a line for each, and in the reason that the token and the audit line carry.
        w = ".github/workflows/"
        master, files = f"{w}README.md\n{w}ci.yml\n{w}kept.yaml\n{w}lint.YAML", f"{w}kept.yaml\n{w}new.yml"
        lines = [f"warning: master has the workflow {w}{name}, and the released head {head[:12]} does not" for name in ("ci.yml", "lint.YAML")]
        gone = f"the released head lacks workflow files that master has: {w}ci.yml, {w}lint.YAML"
        for phase in ("plan", "apply", "resume", "final"):
            for state, why in coverable:
                with self.subTest(phase=phase, state=state, gone=True):
                    line = f"{state}: {why + '; ' if why else ''}{gone}"
                    rc, out, err = run(phase, state, why=why, master=master, files=files, asked=line, seen=line)
                    self.assertEqual((rc, err), (0, ""))
                    self.assertEqual([l for l in out.splitlines() if l.startswith("warning:")], lines)
                    self.assertIn(f"for={line}\n", out)
                    if phase != "plan":
                        self.assertIn(f"(reason: {line}; whole suite passed at {head})", out)
                        # Words given before the release lacked the files do not cover it.
                        rc, out, err = run(phase, state, why=why, master=master, files=files)
                        self.assertEqual((rc, contract(err)["code"]), (1, "release-pr-checks"), out)
            with self.subTest(phase=phase, state="pass", gone=True):
                rc, out, err = run(phase, "pass", master=master, files=files)
                self.assertEqual((rc, err), (0, ""))
                self.assertEqual([l for l in out.splitlines() if l.startswith("warning:")], lines)
                self.assertIn("for=pass\n", out)

    def test_the_audit_line_names_a_local_pass_only_when_one_was_required(self):
        script = 'IGNORED=1 IGNORE_CHECKS=words PR_SCOPE=scope CHECKS_FOR=nogh LOCAL_PASS=$PASSED; checks_audit'
        for passed, end in (("", "nogh)\n"), ("a" * 40, f"nogh; whole suite passed at {'a' * 40})\n")):
            with self.subTest(passed=passed):
                self.assertEqual(self.release_helper(script, PASSED=passed), (0, " checks ignored: words (scope: scope) (reason: " + end, ""))

    def test_output_that_was_read_is_never_unreadable(self):
        def verdict(text, rc):
            r = subprocess.run(PY + [os.path.join(LIB, "release_pr.py"), "checks", rc], input=text, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            return r.stdout.split()[0] if r.returncode == 0 else r.returncode
        row = '{"name":"a","bucket":"%s"}'
        for text, rc, want in (
                ("[" + row % "pass" + "]", "0", "candidate"), ("[" + row % "pass" + "]", "124", "unreadable"), ("[]", "0", "nochecks"), ("[]", "1", "unreadable"),
                ("not signed in", "1", 1), ("[" + row % "pass" + ",{", "0", 1), ("[" + row % "pass" + "]", "1", "rejected"), ("[]", "8", "rejected"),
                ("[" + row % "skipping" + "]", "0", "rejected"), ("[" + row % "unheard-of" + "]", "0", "rejected"), ("[" + row % "unheard-of" + "]", "2", "rejected"),
                ("[" + row % "fail" + "]", "124", "rejected"), ("[" + row % "pending" + "]", "255", "rejected"), ("[" + row % "cancel" + ",{", "0", "rejected"),
                ("a notice\n[" + row % "fail" + "]", "1", "rejected"), ('[{"name":"a","bucket":"pass","bucket":"fail"}]', "0", "rejected"),
                ("a notice", "8", "rejected"), ("", "8", "rejected"), ("[" + row % "pass" + ",{", "8", "rejected"), ("no checks reported on the branch", "8", "rejected"),
                ('[{"name":"a","bucket":["pass"]}]', "0", "rejected"), ('[{"name":"a"}]', "0", "rejected"), ('[{"bucket":"pass"}]', "0", "rejected"), ("[1]", "0", "rejected")):
            with self.subTest(text=text, rc=rc):
                self.assertEqual(verdict(text, rc), want)

    def test_a_rejected_check_list_gives_its_own_reason(self):
        row = '{"name":"unit tests","bucket":"%s"}'
        for text, rc, want in (
                ("[" + row % "skipping" + "]", "0", "no check of the pull request passed"),
                ("[" + row % "unheard-of" + "]", "0", 'the check "unit tests" has a result that qargi does not know'),
                ("[" + row % "fail" + ",{", "0", "the check list shows a failed or pending check, but it is cut off or mixed with other text"),
                ("[1]", "0", "the check list has a row that is no check with a name"), ('[{"name":" ","bucket":"pass"}]', "0", "the check list has a check without a readable name"),
                ("a notice", "8", "gh says that checks are pending (exit 8), but its output is no check list (gh pr checks failed (exit 8))"),
                ("[]", "8", "gh says that checks are pending (exit 8), but lists none (gh pr checks failed (exit 8))"),
                ("[" + row % "pass" + "]", "1", "the exit status 1 of gh does not fit the checks it lists (gh pr checks failed (exit 1))"),
                ("[" + row % "fail" + "]", "8", "the exit status 8 of gh does not fit the checks it lists (gh pr checks failed (exit 8))"),
                ("[" + row % "pending" + "]", "124", "the check list shows a failed or pending check (gh pr checks failed (exit 124))")):
            with self.subTest(text=text, rc=rc):
                got = self.release_helper('PR_NUM=1 PRC_ERROR=""; ghq() { printf "%s" "$BODY"; return "$STATUS"; }; github_checks; echo "$PRC_STATE: $PRC_WHY"', BODY=text, STATUS=rc)
                self.assertEqual(got, (0, f"rejected: {want}\n", ""))

    def test_without_a_workflow_every_reported_check_must_have_passed(self):
        def rows(*buckets):
            return json.dumps([{"name": f"ci/{i} {b}", "bucket": b} for i, b in enumerate(buckets)])

        for text, want in (
                (rows("pass"), (0, "")), (rows("pass", "pass"), (0, "")),
                (rows("pass", "skipping"), (1, 'the check "ci/1 skipping" did not pass, and without a workflow every reported check must\n')),
                (rows("pass", "unheard-of"), (1, 'the check "ci/1 unheard-of" did not pass, and without a workflow every reported check must\n')),
                ('[{"name":"a","bucket":"pass","bucket":"fail"}]', (1, "duplicate response field\n"))):
            with self.subTest(text=text):
                r = subprocess.run(PY + [os.path.join(LIB, "release_pr.py"), "outside"], input=text, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual((r.returncode, r.stdout), want, r.stderr)

    def test_a_refusal_of_checks_that_were_read_gives_the_reason(self):
        script = "verb=finish PRC_ERROR='' PRC_WHY='the check \"cov\" did not pass'; pr_checks_refuse \"$PHASE\" 'the checks are not passed'"
        for phase in ("plan", "apply", "resume", "final"):
            for state in ("rejected", "failing", "pending"):
                with self.subTest(phase=phase, state=state):
                    rc, out, err = self.release_helper(f"PRC_STATE={state}; " + script, PHASE=phase)
                    self.assertEqual((rc, out, contract(err)["detail"]), (1, "", f"phase={phase} checks={state}"))
                    self.assertIn('the checks are not passed. Reason: the check "cov" did not pass', err)
                    self.assertNotIn("run-name:", err)

    def test_passed_checks_that_no_run_proves_are_outside_only_on_a_head_without_a_workflow(self):
        repo = tempfile.mkdtemp(prefix="release-outside.")
        self.addCleanup(shutil.rmtree, repo, True)

        def git(*args):
            return subprocess.check_output(["git", "-C", repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args], text=True).strip()

        git("init", "-q", "-b", "source")
        git("commit", "-q", "--no-gpg-sign", "--allow-empty", "-m", "no workflow")
        bare = git("rev-parse", "HEAD")
        os.makedirs(os.path.join(repo, ".github", "workflows"))
        with open(os.path.join(repo, ".github", "workflows", "ci.YML"), "w") as f:
            f.write("on: pull_request\n")
        git("add", "-A")
        git("commit", "-q", "--no-gpg-sign", "-m", "a workflow")
        workflow = git("rev-parse", "HEAD")
        # A directory that is a symbolic link holds no workflow, as git-flow.md says.
        os.rename(os.path.join(repo, ".github", "workflows"), os.path.join(repo, "wf"))
        os.symlink("../wf", os.path.join(repo, ".github", "workflows"))
        git("add", "-A")
        git("commit", "-q", "--no-gpg-sign", "-m", "a link to a directory")
        linked = git("rev-parse", "HEAD")
        # The commit that is released decides, never one that a replace ref puts in its place.
        git("replace", workflow, bare)

        def state(head, body, status="0", api="0", decoder="", op="outside", checks=2, results=(), combined="0"):
            script = """
                PR_NUM=1 PRC_ERROR='' h=$HEAD_OID
                ghq() {
                    case $4 in checks) printf '%s' "$BODY"; return "$STATUS";; graphql) printf '%s' "$COMBINED"; return "$COMBINED_RC";; esac
                    echo '{"total_count":0,"workflow_runs":[]}'; return "$API"
                }
                python3() { if [ "$3" = "$OP" ] && [ -n "$DECODER" ]; then return "$DECODER"; fi; command python3 "$@"; }
                github_checks 2>/dev/null; echo "$PRC_STATE${PRC_RUN:+ run}"
            """
            rc, out, err = self.release_helper(script, REPO=repo, HEAD_OID=head, BODY=body, STATUS=status, API=api, DECODER=decoder, OP=op,
                                               COMBINED=combined_state(head, results or ["SUCCESS"] * checks), COMBINED_RC=combined)
            self.assertEqual(rc, 0, err)
            return out.strip()

        row = '{"name":"ci/%s","bucket":"%s","link":"https://ci.example.net/1"}'
        one, two = "[" + row % ("a", "pass") + "]", "[" + row % ("a", "pass") + "," + row % ("b", "%s") + "]"
        for body in (one, two % "pass"):
            self.assertEqual(state(bare, body), "outside")
            self.assertEqual(state(bare, body, api="1"), "outside", "whether Actions answers does not matter without a workflow")
            self.assertEqual(state(linked, body), "outside")
            self.assertEqual(state(workflow, body), "rejected run")
            self.assertEqual(state(workflow, body, api="1"), "unreadable")
            self.assertEqual(state("c" * 40, body), "rejected run", "a tree that cannot be read is not one without a workflow")
        for bucket, status, want in (("fail", "1", "failing"), ("cancel", "1", "failing"), ("pending", "8", "pending"), ("skipping", "0", "rejected"), ("unheard-of", "0", "rejected")):
            with self.subTest(bucket=bucket):
                self.assertEqual(state(bare, two % bucket, status), want)
        for code in ("1", "2", "127"):
            self.assertEqual(state(bare, one, decoder=code), "rejected", "a decoder that fails is no pass")
            self.assertEqual(state(bare, one, decoder=code, op="combined"), "rejected" if code == "1" else "unreadable", "nor is one of the combined state")
        # The list has one passed row for a name, and the combined state counts another check of that name.
        for hidden, want in (("FAILURE", "failing"), ("IN_PROGRESS", "pending"), ("SKIPPED", "rejected")):
            with self.subTest(hidden=hidden):
                self.assertEqual(state(bare, one, results=("SUCCESS", hidden)), want)
                self.assertEqual(state(bare, one, results=("SUCCESS", hidden), combined="1"), "unreadable" if hidden == "SKIPPED" else "rejected")
        self.assertEqual(state(bare, one, combined="1"), "unreadable", "a failed lookup is never outside, whatever it printed")

    def test_the_combined_state_counts_every_check_of_exactly_this_commit(self):
        head = "a" * 40

        def verdict(text, rc="0", listed="1"):
            r = subprocess.run(PY + [os.path.join(LIB, "release_pr.py"), "combined", rc, head, listed], input=text, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
            return r.returncode, r.stdout

        for results, want in (
                (["SUCCESS"], "outside 1 0 0"), (["SUCCESS"] * 3, "outside 3 0 0"), (["SUCCESS", "FAILURE"], "failing 1 1 0"), (["SUCCESS", "TIMED_OUT"], "failing 1 1 0"),
                (["SUCCESS", "ERROR", "PENDING"], "failing 1 1 1"), (["SUCCESS", "QUEUED"], "pending 1 0 1"), (["SUCCESS", "EXPECTED"], "pending 1 0 1"),
                (["SUCCESS", "NEUTRAL"], "rejected 1 0 0"), (["SUCCESS", "UNHEARD_OF"], "rejected 1 0 0")):
            with self.subTest(results=results):
                rc, out = verdict(combined_state(head, results))
                self.assertEqual((rc, " ".join(out.split()[:4])), (0, want))
                if not want.startswith("outside"):
                    self.assertIn(f"1 {results[1]}", out)
        self.assertTrue(verdict(combined_state(head, ["SUCCESS"], state="PENDING"))[1].startswith("rejected 1 0 0 GitHub's combined state of the commit is PENDING"))
        uncovered = (1, "the combined state of the commit does not cover every listed check\n")
        self.assertEqual(verdict(combined_state("b" * 40, ["SUCCESS"])), uncovered)
        self.assertEqual(verdict(combined_state(head, ["SUCCESS"], total=2)), uncovered)
        self.assertEqual(verdict(combined_state(head, ["SUCCESS"]), listed="2"), uncovered)
        for text in ("", "{", '{"data":{"repository":{"object":null}}}', '{"data":{"repository":{"object":{"oid":"%s","statusCheckRollup":null}}}}' % head):
            with self.subTest(text=text):
                self.assertEqual(verdict(text), (1, "invalid response\n"))
                self.assertEqual(verdict(text, rc="4"), (0, "unreadable 0 0 0 the lookup of the combined state of the commit failed (exit 4)\n"))

    def test_an_unreadable_answer_names_the_exit_status_of_gh(self):
        for rc in ("0", "1", "4"):
            with self.subTest(rc=rc):
                got = self.release_helper('PR_NUM=1 PRC_ERROR=""; ghq() { echo "a notice"; return "$STATUS"; }; github_checks; echo "$PRC_STATE: $PRC_WHY"', STATUS=rc)
                self.assertEqual(got, (0, f"unreadable: no valid check results (gh pr checks exit {rc})\n", ""))

    def test_no_checks_reported_is_read_from_the_released_commit(self):
        repo = tempfile.mkdtemp(prefix="release-ci.")
        self.addCleanup(shutil.rmtree, repo, True)

        def git(*args):
            return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()

        def commit(path):
            full = os.path.join(repo, path)
            os.makedirs(os.path.dirname(full) or repo, exist_ok=True)
            with open(full, "w") as f:
                f.write("x\n")
            git("add", "-A")
            git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "--no-gpg-sign", "-m", path)
            return git("rev-parse", "HEAD")

        git("init", "-q", "-b", "source")
        heads = {path: commit(path) for path in ("README", ".gitlab-ci.yml", ".github/workflows/README.md", ".github/workflows/sub/ci.yml", ".github/workflows/ci.yaml")}
        heads["no such commit"] = "c" * 40
        for path, head in heads.items():
            with self.subTest(path=path):
                rc, out, err = self.release_helper("h=$HEAD_OID; pr_nochecks 2>/dev/null; echo \"$PRC_STATE\"", REPO=repo, HEAD_OID=head)
                self.assertEqual((rc, out), (0, "nochecks\n" if path in (".github/workflows/ci.yaml", "no such commit") else "noci\n"), err)

    def test_final_ref_outage_is_distinct_from_a_missing_branch(self):
        for state in ("unchecked", "none", "absent", "found"):
            with self.subTest(state=state):
                rc, out, err = self.release_helper('''
                    verb=finish IGNORE_CHECKS=override
                    if [ "$STATE" = none ]; then
                        # Exercise remote_tip's failed origin configuration read.
                        g() { [ "$*" = "remote get-url origin" ] || exit 70; return 128; }
                    else
                        remote_tip() { RSTATE=$STATE RTIP=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb; }
                    fi
                    pr_checks() { echo "unexpected checks"; }
                    pr_confirm_finish
                ''', STATE=state)
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn("cannot confirm release/1.0.0", err)
                self.assertIn("nothing was pushed", err)
                if state in ("unchecked", "none"):
                    self.assertNotIn("qargi-refusal/1 ", err)
                else:
                    obj = contract(err)
                    self.assertEqual((obj["code"], obj["verb"], obj["detail"]),
                                     ("release-pr-identity", "release finish", "phase=final"))

    def test_final_local_branch_must_be_the_exact_direct_ref(self):
        repo = tempfile.mkdtemp(prefix="release-ref.")
        self.addCleanup(shutil.rmtree, repo, True)

        def git(*args):
            return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()

        git("init", "-q", "-b", "source")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
            "commit", "-q", "--no-gpg-sign", "--allow-empty", "-m", "fixture")
        head = git("rev-parse", "HEAD")
        git("branch", "master")   # checks_decide compares its workflow files with the head's
        ref = "refs/heads/release/1.0.0"
        # Revision lookup can fall back to this tag when the branch is missing.
        git("update-ref", "refs/tags/" + ref, head)
        script = '''
            verb=finish IGNORE_CHECKS=override h=$HEAD_OID
            remote_tip() { RSTATE=found RTIP=$h; }
            pr_checks() { echo "checked"; PRC_STATE=pass; }
            pr_confirm_finish
        '''
        for kind in ("missing", "direct", "symbolic"):
            with self.subTest(kind=kind):
                if kind == "direct":
                    git("update-ref", ref, head)
                elif kind == "symbolic":
                    git("symbolic-ref", ref, "refs/heads/source")
                rc, out, err = self.release_helper(script, REPO=repo, HEAD_OID=head)
                if kind == "direct":
                    self.assertEqual((rc, out, err), (0, "checked\n", ""))
                    continue
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn(f"cannot confirm release/1.0.0 at {head} here and on origin: nothing was pushed", err)
                obj = contract(err)
                self.assertEqual((obj["code"], obj["verb"], obj["detail"]),
                                 ("release-pr-identity", "release finish", "phase=final"))

    def test_final_local_read_must_succeed_even_with_an_override(self):
        head = "a" * 40
        ref = "refs/heads/release/1.0.0"
        valid = f"{ref} {head} symref="
        child = f"{ref}/child {head} symref="
        for status, body in [
                (0, valid), (0, ""), (0, f"{ref} {'b' * 40} symref="),
                (0, child), (0, "refs/tags/" + valid), (0, valid + "\n" + child),
                (1, ""), (1, valid), (128, ""), (128, valid), (128, valid[:30])]:
            with self.subTest(status=status, body=body):
                rc, out, err = self.release_helper('''
                    verb=finish IGNORE_CHECKS=override
                    remote_tip() { RSTATE=found RTIP=$h; }
                    workflows_gone() { :; }
                    g() {
                        [ "$1" = for-each-ref ] && [ "$3" = "refs/heads/$BR" ] || exit 70
                        printf '%s' "$BODY"
                        return "$STATUS"
                    }
                    pr_checks() { echo "checked"; PRC_STATE=pass; }
                    pr_confirm_finish
                ''', STATUS=str(status), BODY=body)
                if status == 0 and body == valid:
                    self.assertEqual((rc, out, err), (0, "checked\n", ""))
                    continue
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn(f"cannot confirm release/1.0.0 at {head} here and on origin: nothing was pushed", err)
                if status:
                    self.assertNotIn("qargi-refusal/1 ", err)
                else:
                    obj = contract(err)
                    self.assertEqual((obj["code"], obj["verb"], obj["detail"], obj["exit"]),
                                     ("release-pr-identity", "release finish", "phase=final", 1))

    def test_final_lookup_outage_cannot_transfer_an_override(self):
        rc, out, err = self.release_helper('''
            verb=finish IGNORE_CHECKS=override PR_SCOPE=confirmed
            remote_tip() { RSTATE=found RTIP=$h; }
            g() { echo "refs/heads/$BR $h symref="; }
            pr_checks() { PR_STATE=unchecked PR_WHY="lookup failed" PRC_STATE=invalid PR_SCOPE=unavailable; }
            pr_confirm_finish
        ''')
        self.assertEqual((rc, out), (1, ""), err)
        self.assertIn("lookup failed", err)
        self.assertIn("nothing was pushed", err)
        self.assertNotIn("qargi-refusal/1 ", err)

    def test_a_failed_second_lookup_after_the_push_is_a_plain_error_that_says_what_was_pushed(self):
        # pr_after_push looks the pull request up again once the branch is on origin. A lookup that fails then is no refusal of the catalogue
        # (no contract line, exit 1): the push happened, and the line says so and what to do about the pull request.
        script = '''
            verb=push VER=1.0.0 HOTFIX='' CUT='' GH=${GHPATH:-true} PR_STATE=nopr PR_TARGET="$PR_REPO $PR_BASE $BR"
            pr_target() { :; }
            ghq() { printf '%s' "$ROWS"; return "$STATUS"; }
            pr_after_push ""
        '''
        for name, ghpath, rows, status, want in (
                ("the lookup fails and says nothing", "", "", 1,
                 "pushed release/1.0.0, but pull request lookup failed: no pull request was verified; check it and plan the push again"),
                ("the lookup fails after part of an answer", "", "[", 1,
                 "pushed release/1.0.0, but partial pull request response: no pull request was verified"),
                ("gh is gone after the push", "/nonexistent/gh", "[]", 0,
                 "pushed release/1.0.0, but gh is not installed: open the pull request into master yourself")):
            with self.subTest(name):
                rc, out, err = self.release_helper(script, GHPATH=ghpath, ROWS=rows, STATUS=str(status))
                self.assertEqual((rc, out), (1, ""), err)
                self.assertEqual(err.strip(), "qargi: " + want)
                self.assertNotIn("qargi-refusal/1 ", err)

    def test_a_pull_request_that_changed_during_the_finish_says_nothing_was_pushed_and_never_the_owners_words(self):
        # The owner's words (--approved) are what the plan was approved in, kept in the record of the finish. A refusal of the finish names the phase and
        # the evidence, not the words, in the contract line and in the human lines. (--ignore-checks has its own text, which an override echoes.)
        words = "the owner approved this in these words 7f3a"
        script = '''
            verb=finish IGNORE_CHECKS='' PR_SCOPE=confirmed APPROVED=$WORDS
            remote_tip() { RSTATE=found RTIP=$h; }
            g() { echo "refs/heads/$BR $h symref="; }
            pr_checks() { PR_STATE=found PR_WHY='' PRC_STATE=$CHECKS PR_SCOPE=$SCOPE; }
            pr_confirm_finish
        '''
        for name, checks, scope, want, detail in (
                ("another pull request", "pass", "replacement", "the pull request identity changed during finish: nothing was pushed", "phase=final"),
                ("failing checks", "failing", "confirmed", "pull request checks are failing at final confirmation: nothing was pushed", "phase=final checks=failing")):
            with self.subTest(name):
                rc, out, err = self.release_helper(script, WORDS=words, CHECKS=checks, SCOPE=scope)
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn(want, err)
                self.assertEqual(contract(err)["detail"], detail)
                self.assertNotIn(words, err)

    def test_a_prepared_finish_whose_pull_request_cannot_be_confirmed_keeps_the_preparation_and_the_signature_request(self):
        words = "the owner approved this in these words 7f3a"
        script = '''
            verb=finish TS_STATE=$TSSTATE TS_STALE='' PR_SCOPE=prepared APPROVED=$WORDS
            source <(sed -n '/^ts_pr_scope() {/,/^}/p' "$QARGI_TOOL/lib/release.sh")
            pr_checks() { PR_STATE=$STATE PR_WHY="$WHY" PRC_STATE=invalid PRC_WHY="$WHY"; }
            ts_pr_scope checks
        '''
        for name, tsstate, state, why, want, refusal in (
                ("a replaced pull request", "prepared", "found", "pull request identity changed while reading checks",
                 "cannot confirm the prepared pull request identity (pull request identity changed while reading checks): the preparation and any signature request are kept", True),
                ("a lookup that failed", "prepared", "unchecked", "pull request lookup failed",
                 "cannot confirm the prepared pull request identity (pull request lookup failed): nothing was pushed, the preparation and any signature request or signed tag are kept", False),
                ("a preparation that is not prepared any more", "signed", "found", "x",
                 "the pull request identity changed since preparation: nothing was pushed, and the signed tag and preparation are kept", True)):
            with self.subTest(name):
                rc, out, err = self.release_helper(script, TSSTATE=tsstate, STATE=state, WHY=why, WORDS=words)
                self.assertEqual((rc, out), (1, ""), err)
                self.assertIn(want, err)
                self.assertNotIn(words, err)
                if refusal:
                    obj = contract(err)
                    self.assertEqual((obj["code"], obj["verb"], obj["detail"]), ("release-pr-identity", "release finish", "phase=resume"))
                else:
                    self.assertNotIn("qargi-refusal/1 ", err)

    def test_bulk_keeps_leading_and_later_records_separate(self):
        script = """
            source <(sed -n '/^bulk_kept() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            why=$(refuse clean-commits-uncovered clone=/fixture/clone count=1 2>&1)
            later=$(refuse clean-apply-unmerged run=/fixture tip=123456789abc 2>&1)
            bulk_kept /fixture "$why
$later"
        """
        rc, out, err = sh(script)
        self.assertEqual(rc, 0, err)
        self.assertEqual([contract(line)["code"] for line in err.splitlines()],
                         ["clean-commits-uncovered", "clean-apply-unmerged"])
        self.assertEqual(len(out.splitlines()), 1)
        self.assertRegex(out, r"^kept /fixture: refused .*never applied.*confirmed merge")
        self.assertNotIn("qargi-refusal/1 ", out)

    def test_interrupted_checkout_is_a_refusal_even_for_a_long_path(self):
        with tempfile.TemporaryDirectory() as state:
            for suffix in ("ABC123", "x" * 200):
                path = os.path.join(state, "apply-wt.qargi.Abc123." + suffix)
                os.mkdir(path)
                rc, out, err = sh('apply_checkout_guard qargi.Abc123', QARGI_STATE=state, QARGI_VERB="local clean")
                self.assertEqual((rc, out), (1, ""), err)
                obj = contract(err)
                self.assertEqual((obj["code"], obj["verb"]), ("apply-checkout-remains", "local clean"))
                self.assertNotIn(path, obj["detail"])
                self.assertIn("interrupted checkout remains", err)
                if suffix == "ABC123" and len(path) <= R.VALUE_MAX:
                    self.assertEqual(obj["detail"], "path=" + R.digest(path))
                    self.assertIn(path, err)
                os.rmdir(path)

    def test_commit_preservation_reports_counts_and_keeps_plain_resume_advice(self):
        script = """
            source <(sed -n '/^clean_commits() {/,/^}/p' "$QARGI_TOOL/lib/local.sh")
            RUN=/fixture/run KEEP_PLAIN=1
            python3() {
                if [ "$2" = -c ]; then echo "$COUNTS"; else command python3 "$@"; fi
            }
            clean_commits "$RUN" ""
        """
        for counts, code in (("3 2", "clean-commits-uncovered"), ("", "clean-commits-unknown")):
            rc, out, err = sh(script, COUNTS=counts)
            self.assertEqual((rc, out), (1, ""), err)
            obj = contract(err)
            self.assertEqual(obj["code"], code)
            self.assertNotIn("--discard", err)
            self.assertEqual(obj["detail"], "clone=" + R.digest("/fixture/run/clone") + (" count=2" if counts else ""))
            if counts:
                self.assertIn("2 commit(s) on HEAD or other local branches outside the collected history", err)

    def test_refuse_prints_the_refusal_and_exits_with_the_code_status(self):
        rc, out, err = sh('verb=push; refuse plan-stale moved=head,base token=012345012345; echo not-reached', PROJECT="acme", QARGI_ROLE="lead")
        self.assertEqual((rc, out), (1, ""))
        obj = contract(err)
        self.assertEqual((obj["code"], obj["exit"], obj["verb"], obj["project"], obj["role"]), ("plan-stale", 1, "push", "acme", "lead"))
        self.assertEqual(obj["detail"], "moved=head,base token=012345012345")
        lines = err.strip().split("\n")
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[1].startswith("qargi: refused [plan-stale] "))
        self.assertTrue(lines[2].startswith("  why: "))
        self.assertIn("--plan 012345012345", lines[3])

    def test_refuse_names_the_verb_from_qargi_verb_before_the_scripts_own_and_a_field_wins(self):
        _, _, err = sh('verb=push; refuse plan-missing', QARGI_VERB="release push")
        self.assertEqual(contract(err)["verb"], "release push")
        _, _, err = sh('verb=push; refuse plan-missing verb="branch prune"')
        self.assertEqual(contract(err)["verb"], "branch prune")
        _, _, err = sh('verb="--help"; refuse plan-missing')
        self.assertIsNone(contract(err)["verb"], "a script word that is not a verb is no verb")

    def test_a_caller_that_is_wrong_exits_70_and_prints_no_refusal(self):
        for script in ("refuse no-such-code", "refuse plan-missing nofield=1", "refuse plan-missing token=nothex", "refuse approval-missing token=a1a1a1a1a1a1",
                       "refuse", "notice no-such-code", "notice plan-missing token=x"):
            with self.subTest(script=script):
                rc, out, err = sh(script + "; echo after")
                self.assertEqual((rc, out), (70, ""), err)
                self.assertNotIn("qargi-refusal", err)
                self.assertTrue(err.startswith("qargi: defect: "), err)

    def test_notice_returns_and_the_verb_goes_on(self):
        rc, out, err = sh('notice plan-missing verb="release push" token=012345012345; echo after')
        self.assertEqual((rc, out), (0, "after\n"))
        self.assertTrue(err.startswith("qargi: note [plan-missing] "), err)
        self.assertNotIn("qargi-refusal", err)
        self.assertNotIn("refused", err)
        self.assertEqual(len(err.strip().split("\n")), 2)

    def test_fail_and_die_print_one_line_and_exit_1(self):
        for word in ("fail", "die"):
            with self.subTest(word):
                self.assertEqual(sh('%s "it broke:" x; echo after' % word), (1, "", "qargi: it broke: x\n"))

    def test_need_plan_passes_the_token_and_refuses_a_missing_or_a_stale_one_with_its_own_code(self):
        rc, out, err = sh('PLAN_ARG=0123456789ab; need_plan 0123456789ab; echo ok')
        self.assertEqual((rc, out, err), (0, "ok\n", ""))
        rc, out, err = sh('PLAN_ARG=; verb=merge; need_plan 0123456789ab; echo not-reached')
        self.assertEqual((rc, out), (1, ""))
        self.assertEqual(contract(err)["code"], "plan-missing")
        self.assertIn("--plan 0123456789ab", err)
        rc, out, err = sh('PLAN_ARG=ba9876543210; verb=merge; need_plan 0123456789ab; echo not-reached')
        self.assertEqual((rc, out), (1, ""))
        obj = contract(err)
        self.assertEqual((obj["code"], obj["verb"]), ("plan-stale", "merge"))
        self.assertIn("--plan 0123456789ab", err)
        rc, out, err = sh('unset PLAN_ARG; need_plan 0123456789ab')
        self.assertEqual((rc, contract(err)["code"]), (1, "plan-missing"), "an unset --plan is a missing one")

    def test_the_two_refusals_keep_the_words_the_scripts_tests_look_for(self):
        for script in ("PLAN_ARG=; need_plan 0123456789ab", "PLAN_ARG=ba9876543210; need_plan 0123456789ab"):
            _, _, err = sh(script)
            self.assertIn("the plan changed or --plan is missing", err)

    def test_a_token_that_is_not_twelve_hex_digits_is_left_out_and_is_still_a_refusal(self):
        for tok in ("short", "0123456789AB", "0123456789abc", "0123456789ab\n"):
            with self.subTest(token=tok):
                rc, out, err = sh('PLAN_ARG=; need_plan "$TOK"; echo after', TOK=tok)
                self.assertEqual((rc, out), (1, ""), err)
                obj = contract(err)
                self.assertEqual(obj["code"], "plan-missing")
                self.assertNotIn("token=", obj["detail"])
                self.assertIn("--plan ?", err)

    def test_the_nested_variable_does_not_stand_in_for_the_token_except_for_need_plan_nested(self):
        rc, out, err = sh('PLAN_ARG=; need_plan 0123456789ab; echo after', QARGI_NESTED="1")
        self.assertEqual((rc, contract(err)["code"]), (1, "plan-missing"))
        rc, out, err = sh('PLAN_ARG=; need_plan_nested 0123456789ab; echo after', QARGI_NESTED="1")
        self.assertEqual((rc, out, err), (0, "after\n", ""))
        rc, out, err = sh('PLAN_ARG=; need_plan_nested 0123456789ab; echo after')
        self.assertEqual((rc, contract(err)["code"]), (1, "plan-missing"))


def plans_dir():
    return os.path.join(os.environ["QARGI_STATE"], "plans")


def stored(token):
    with open(os.path.join(plans_dir(), token + ".json"), encoding="utf-8") as f:
        return json.load(f)


class ThePlanBasis(unittest.TestCase):
    PLAN = "head abc\nbase def\nfiles a b\n"

    WHO = ' --verb "feature finish" --target acme:demo'     # what a call site says: the verb and the project and object it acts on

    def token(self, text, labels=None, **env):
        """plan_token (with --basis LABELS when given) on the text: (status, token, standard error)."""
        script = 'printf "%s" "$PLAN" | plan_token' + (' --basis "$LABELS"' + self.WHO if labels is not None else "")
        rc, out, err = sh(script, PLAN=text, LABELS=labels or "", **env)
        return rc, out.strip(), err

    def test_the_token_is_the_same_with_and_without_the_basis(self):
        plain = hashlib.sha256(b"head abc\nbase def\nfiles a b\n").hexdigest()[:12]
        self.assertEqual(self.token(self.PLAN), (0, plain, ""))
        self.assertEqual(self.token(self.PLAN, "head base files"), (0, plain, ""))
        self.assertEqual(self.token("", "head"), (0, hashlib.sha256(b"").hexdigest()[:12], ""))

    def test_the_labelled_lines_are_kept_in_a_file_of_mode_600_in_a_directory_of_mode_700(self):
        _, tok, _ = self.token(self.PLAN, "head base files")
        rec = stored(tok)
        self.assertEqual(rec["token"], tok)
        self.assertEqual(rec["basis"], [{"label": "head", "lines": ["head abc"]}, {"label": "base", "lines": ["base def"]}, {"label": "files", "lines": ["files a b"]}])
        self.assertEqual(os.stat(os.path.join(plans_dir(), tok + ".json")).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(plans_dir()).st_mode & 0o777, 0o700)

    def test_the_lines_after_the_last_label_belong_to_it_and_a_surplus_label_has_none(self):
        self.assertEqual(R.basis_lines("a\nb\nc\nd\n", ["x", "y"]), [["x", ["a"]], ["y", ["b", "c", "d"]]])
        self.assertEqual(R.basis_lines("a\n", ["x", "y"]), [["x", ["a"]], ["y", []]])
        self.assertEqual(R.basis_lines("", ["x"]), [["x", []]])

    def test_a_stale_token_names_the_labels_that_moved(self):
        _, old, _ = self.token("head abc\nbase def\nfiles a b\n", "head base files")
        _, new, _ = self.token("head abc\nbase f00\nfiles a b c\n", "head base files")
        self.assertNotEqual(old, new)
        rc, out, err = sh('PLAN_ARG="$OLD"; verb=push; need_plan "$NEW"', OLD=old, NEW=new)
        self.assertEqual((rc, out), (1, ""))
        obj = contract(err)
        self.assertEqual((obj["code"], obj["verb"]), ("plan-stale", "push"))
        self.assertEqual(obj["detail"], "moved=base,files token=" + new)
        self.assertIn("(moved: base, files)", err)

    def test_a_plan_made_without_a_basis_is_unrecorded(self):
        _, old, _ = self.token("one\n")
        _, new, _ = self.token("two\n", "line")
        rc, out, err = sh('PLAN_ARG="$OLD"; need_plan "$NEW"', OLD=old, NEW=new)
        self.assertEqual(rc, 1)
        self.assertEqual(contract(err)["detail"], "moved=unrecorded token=" + new)
        rc, out, err = sh('PLAN_ARG=0123456789ab; need_plan "$NEW"', NEW=new)
        self.assertEqual(contract(err)["detail"], "moved=unrecorded token=" + new, "a token that was never planned is unrecorded too")
        rc, out, err = sh('PLAN_ARG="../../x"; need_plan "$NEW"', NEW=new)
        self.assertEqual((rc, contract(err)["detail"]), (1, "moved=unrecorded token=" + new), "a --plan that is no token reads no file")

    def test_nothing_is_kept_in_a_dry_run(self):
        rc, tok, err = self.token("a dry plan\n", "line", QARGI_DRY="1")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(tok, hashlib.sha256(b"a dry plan\n").hexdigest()[:12])
        self.assertFalse(os.path.exists(os.path.join(plans_dir(), tok + ".json")))

    def test_only_one_is_a_dry_run_so_unset_empty_and_zero_keep_the_plan(self):
        for value in ("", "0"):
            with self.subTest(QARGI_DRY=value):
                rc, tok, err = self.token("a plan for %r\n" % value, "line", QARGI_DRY=value)
                self.assertEqual((rc, err), (0, ""))
                self.assertEqual(stored(tok)["token"], tok)

    def test_a_basis_that_cannot_be_kept_is_a_note_and_the_token_is_still_printed(self):
        d = tempfile.mkdtemp(prefix="nobasis.")
        self.addCleanup(shutil.rmtree, d, True)
        state = os.path.join(d, "state")
        os.makedirs(state)
        with open(os.path.join(state, "plans"), "w") as f:      # a regular file where the directory of the plans belongs
            f.write("in the way\n")
        rc, tok, err = self.token(self.PLAN, "head base files", QARGI_STATE=state, QARGI_CONF=os.path.join(d, "conf"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(tok, hashlib.sha256(self.PLAN.encode()).hexdigest()[:12])
        self.assertIn("qargi: note: the basis of the plan could not be kept", err)
        self.assertNotIn("defect", err)

    def test_a_damaged_or_hand_edited_record_is_unrecorded_and_never_a_defect(self):
        _, old, _ = self.token("one\n", "line")
        _, new, _ = self.token("two\n", "line")
        records = ('{"token":"%s","basis":[{"label":"X Y","lines":["a"]}]}', '{"token":"%s","basis":[{"label":"ok","lines":"a"}]}',
                   '{"token":"%s","basis":[{"label":"ok","lines":[1]}]}', '{"token":"%s","basis":[{"label":7,"lines":[]}]}', '{"token":"%s","basis":[{"label":"ok\\n","lines":[]}]}',
                   '{"token":"%s","basis":"line"}', '[1]', 'not json')
        for text in records:
            with self.subTest(record=text):
                with open(os.path.join(plans_dir(), old + ".json"), "w", encoding="utf-8") as f:
                    f.write((text % old if "%s" in text else text) + "\n")
                self.assertIsNone(R.basis_read(old))
                rc, out, err = sh('PLAN_ARG="$OLD"; need_plan "$NEW"', OLD=old, NEW=new)
                self.assertEqual(rc, 1, err)
                self.assertEqual(contract(err)["detail"], "moved=unrecorded token=" + new)

    def test_a_plan_is_kept_seven_days_and_no_longer(self):
        os.makedirs(plans_dir(), mode=0o700, exist_ok=True)
        old, fresh, other = (os.path.join(plans_dir(), n) for n in ("aaaaaaaaaaaa.json", "bbbbbbbbbbbb.json", "keep.txt"))
        for p in (old, fresh, other):
            with open(p, "w") as f:
                f.write("{}")
        long_ago = time.time() - 8 * 86400
        os.utime(old, (long_ago, long_ago))
        os.utime(other, (long_ago, long_ago))
        self.token("prune\n", "line")
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(fresh))
        self.assertTrue(os.path.exists(other), "only plan files are pruned")

    def test_a_state_directory_with_pattern_characters_prunes_its_plans_as_well(self):
        # glob.glob(os.path.join(plans, "*.json")) took the "[sq]*odd" of the state path for a pattern and pruned nothing
        state = os.path.join(tempfile.mkdtemp(prefix="refstate."), "[sq]*odd")
        self.addCleanup(shutil.rmtree, os.path.dirname(state), True)
        plans = os.path.join(state, "plans")
        os.makedirs(plans, mode=0o700)
        old, fresh = (os.path.join(plans, n) for n in ("aaaaaaaaaaaa.json", "bbbbbbbbbbbb.json"))
        for p in (old, fresh):
            with open(p, "w") as f:
                f.write("{}")
        long_ago = time.time() - 8 * 86400
        os.utime(old, (long_ago, long_ago))
        self.token("prune\n", "line", QARGI_STATE=state)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(fresh))

    def test_labels_that_are_not_words_are_a_defect_and_a_missing_label_list_a_usage_error(self):
        rc, out, err = self.token("x\n", "Bad,Label")
        self.assertEqual((rc, out), (0, hashlib.sha256(b"x\n").hexdigest()[:12]), "the record is refused, the token is not")
        self.assertIn("qargi: defect:", err)
        rc, out, err = sh('echo x | plan_token --basis')
        self.assertEqual(rc, 2)
        self.assertIn("needs the labels", err)
        rc, out, err = sh('echo x | plan_token --basis ""' + self.WHO)
        self.assertEqual((rc, out.strip()), (0, hashlib.sha256(b"x\n").hexdigest()[:12]), err)
        self.assertIn("qargi: defect:", err)
        rc, _, err = sh('echo x | plan_token --basis "line"')
        self.assertEqual((rc, "needs --verb VERB and --target PROJECT:OBJECT" in err), (2, True), err)

    def test_the_stored_plans_are_read_by_token_only(self):
        self.assertIsNone(R.basis_read("../x"))
        self.assertIsNone(R.basis_read("0123456789ab\n"))
        self.assertIsNone(R.basis_read("0123456789ab"))
        self.assertIsNone(R.basis_moved("0123456789ab", "ba9876543210"))
        self.assertEqual(R.basis_moved(self.token("a\n", "x y")[1], self.token("a\n", "x y")[1]), [])


class TheDryStops(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="drystop.")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.state = os.path.join(self.dir, "state")
        os.makedirs(self.state)
        self.file = os.path.join(self.dir, "data.json")
        with open(self.file, "w") as f:
            f.write('{"n":1}\n')
        self.run_sh("true")             # the first load makes the state and the configuration: what a dry run must not add is what comes after

    def run_sh(self, script, **env):
        return sh(script, QARGI_STATE=self.state, QARGI_CONF=os.path.join(self.dir, "conf"), DATA=self.file, **env)

    def listing(self):
        return sorted(os.listdir(self.state)) + sorted(os.listdir(os.path.join(self.dir, "conf"))) + sorted(os.listdir(self.dir))

    def test_audit_log_writes_one_line_outside_a_dry_run(self):
        rc, out, err = self.run_sh('audit_log demo "some detail"')
        self.assertEqual((rc, out, err), (0, "", ""))
        with open(os.path.join(self.state, "audit.log"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual((json.loads(lines[0])["verb"], json.loads(lines[0])["detail"]), ("demo", "some detail"))
        for value in ("", "0"):
            with self.subTest(QARGI_DRY=value):
                rc, _, err = self.run_sh('audit_log demo again', QARGI_DRY=value)
                self.assertEqual(rc, 0, "only QARGI_DRY=1 is a dry run: " + err)

    def test_audit_log_in_a_dry_run_is_a_defect_that_writes_nothing_and_takes_no_lock(self):
        before = self.listing()
        rc, out, err = self.run_sh('audit_log demo x; echo after', QARGI_DRY="1")
        self.assertEqual((rc, out), (70, ""))
        self.assertEqual(err, "qargi: defect: audit_log was reached in a dry run (QARGI_DRY is set): a dry run changes nothing, so this path must not write\n")
        self.assertEqual(self.listing(), before)
        self.assertFalse(os.path.exists(os.path.join(self.state, "audit.log")))
        self.assertFalse(os.path.exists(os.path.join(self.state, "audit.log.lock")))

    def test_need_asked_audits_first_so_it_stops_in_a_dry_run_too(self):
        rc, out, err = self.run_sh('verb=start; need_asked; echo after', QARGI_DRY="1")
        self.assertEqual((rc, out), (70, ""))
        self.assertIn("audit_log was reached", err)

    def test_json_update_updates_outside_a_dry_run(self):
        rc, out, err = self.run_sh('json_update "$DATA" ".n = 2"')
        self.assertEqual((rc, out, err), (0, "", ""))
        with open(self.file) as f:
            self.assertEqual(json.load(f), {"n": 2})
        self.assertTrue(os.path.exists(self.file + ".lock"))
        for value in ("", "0"):
            with self.subTest(QARGI_DRY=value):
                rc, out, err = self.run_sh('json_update "$DATA" ".n = 3"', QARGI_DRY=value)
                self.assertEqual((rc, out, err), (0, "", ""), "only QARGI_DRY=1 is a dry run")
                with open(self.file) as f:
                    self.assertEqual(json.load(f), {"n": 3})

    def test_json_update_in_a_dry_run_is_a_defect_that_changes_nothing_and_makes_no_lock_file(self):
        before = self.listing()
        rc, out, err = self.run_sh('json_update "$DATA" ".n = 2"; echo after', QARGI_DRY="1")
        self.assertEqual((rc, out), (70, ""))
        self.assertIn("qargi: defect: json_update was reached in a dry run", err)
        with open(self.file) as f:
            self.assertEqual(f.read(), '{"n":1}\n')
        self.assertEqual(self.listing(), before)
        self.assertFalse(os.path.exists(self.file + ".lock"))
        self.assertFalse(os.path.exists(self.file + ".tmp"))

    def test_dry_stop_is_for_any_writing_helper_and_names_it(self):
        self.assertEqual(self.run_sh('dry_stop journal_line; echo after')[:2], (0, "after\n"))
        rc, out, err = self.run_sh('dry_stop journal_line; echo after', QARGI_DRY="1")
        self.assertEqual((rc, out), (70, ""))
        self.assertIn("journal_line was reached in a dry run", err)
        for value in ("", "0"):
            with self.subTest(QARGI_DRY=value):
                self.assertEqual(self.run_sh('dry_stop journal_line; echo after', QARGI_DRY=value)[:2], (0, "after\n"), "only QARGI_DRY=1 is a dry run")


class WhatTheSourceRaises(Tree):
    def test_a_raise_is_found_at_the_start_of_a_command_and_a_comment_is_not_one(self):
        self.put("lib/a.sh", "x() {\n  # refuse demo-code verb=no\n  [ a ] || refuse demo-code verb=\"$v\" n=2; true\n  if y; then notice demo-code ref=\"$r\"; fi\n"
                             "  refuse plain words here\n  echo \"refuse the-thing\"\n}\n")
        self.put("lib/b.py", "from x import refusal\nrefusal.refuse('demo-code', {})\n# refusal.refuse('other-code')\n")
        self.assertEqual([(p, n, c, k) for p, n, c, k in R.raised(self.root)],
                         [("lib/a.sh", 3, "demo-code", ["verb", "n"]), ("lib/a.sh", 4, "demo-code", ["ref"]), ("lib/b.py", 2, "demo-code", [])])

    def test_an_unknown_code_a_code_that_is_not_live_and_an_undeclared_field_are_problems(self):
        cat = {"schema": 1, "codes": {"demo-code": entry(), "later-code": entry(status="planned")}}
        self.put("lib/a.sh", "refuse demo-code verb=a\nrefuse ghost-code\nrefuse later-code\nrefuse demo-code bogus=1\n")
        problems = R.check_raises(cat, self.root)
        self.assertTrue(any("ghost-code" in p and "not in the catalogue" in p for p in problems), problems)
        self.assertTrue(any("later-code" in p and "planned" in p for p in problems), problems)
        self.assertTrue(any("bogus" in p for p in problems), problems)
        self.assertEqual(len(problems), 3, problems)

    def test_a_live_code_nothing_raises_is_a_problem_unless_it_lists_its_print_sites(self):
        cat = {"schema": 1, "codes": {"demo-code": entry(), "printed-code": entry(sites=[{"verbs": ["x y"], "text": "t"}]), "later-code": entry(status="planned")}}
        self.put("lib/a.sh", "true\n")
        problems = R.check_raises(cat, self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("demo-code is live and nothing raises it", problems[0])
        self.put("lib/a.sh", "refuse demo-code\n")
        self.assertEqual(R.check_raises(cat, self.root), [])


SEAT = """**R52** (order) text. The codes in order:
`gate-one`, `gate-two`, one reserved place (R93), `gate-three`. Refusal: as each says.

**R70** (door) text.

| Code | Raised when |
| --- | --- |
| `door-one` | when |
| `door-two` | when |

Refusal: as the table says.

**R71** (next).
"""


class TheSeatCodes(Tree):
    def seat_cat(self, gate=("gate-one", "gate-two", "gate-three"), door=("door-one", "door-two")):
        codes = {c: entry(**{"class": "seat-gate", "exit": 77, "status": "planned"}) for c in gate}
        codes.update({c: entry(**{"class": "seat-door", "status": "planned"}) for c in door})
        return {"schema": 1, "codes": codes}

    def test_the_lists_are_read_from_the_page_without_the_reserved_place(self):
        self.assertEqual(R.seat_lists(SEAT), (["gate-one", "gate-two", "gate-three"], ["door-one", "door-two"]))

    def test_the_seat_codes_must_equal_the_pages_lists_with_the_gate_in_the_order_of_r52(self):
        self.put(R.SEAT_PAGE, SEAT)
        self.assertEqual(R.check_seat_codes(self.seat_cat(), self.root), ([], []))
        problems, _ = R.check_seat_codes(self.seat_cat(gate=("gate-two", "gate-one", "gate-three")), self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("R52", problems[0])
        problems, _ = R.check_seat_codes(self.seat_cat(door=("door-one",)), self.root)
        self.assertTrue(problems and "R70" in problems[0], problems)
        problems, _ = R.check_seat_codes(self.seat_cat(door=("door-one", "door-two", "door-three")), self.root)
        self.assertTrue(problems and "R70" in problems[0], problems)

    def test_with_no_contract_page_the_check_is_skipped_and_says_so_without_failing(self):
        problems, notes = R.check_seat_codes(self.seat_cat(), self.root)
        self.assertEqual(problems, [])
        self.assertEqual(notes, ["seat codes: not checked, docs/reference/lead-seat.md is absent at this base"])

    def test_the_command_line_with_no_contract_page_exits_0_and_prints_the_line(self):
        shutil.copytree(LIB, os.path.join(self.root, "lib"), dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "site"))
        for rel in (R.PAGE, R.RATCHET):
            os.makedirs(os.path.dirname(os.path.join(self.root, rel)), exist_ok=True)
            shutil.copy(os.path.join(ROOT, rel), os.path.join(self.root, rel))
        r = subprocess.run(PY + [os.path.join(LIB, "refusal.py"), "check", "--root", self.root], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("seat codes: not checked, docs/reference/lead-seat.md is absent at this base\n", r.stdout)
        self.assertRegex(r.stdout, r"refusals: \d+ codes, 0 problems\n$")
        # and with the page present the same tree is checked, not skipped
        os.makedirs(os.path.join(self.root, "docs", "reference"), exist_ok=True)
        shutil.copy(os.path.join(ROOT, R.SEAT_PAGE), os.path.join(self.root, R.SEAT_PAGE))
        r = subprocess.run(PY + [os.path.join(LIB, "refusal.py"), "check", "--root", self.root], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("not checked", r.stdout)

    def test_the_real_catalogue_matches_the_real_contract_page(self):
        self.assertEqual(R.check_seat_codes(real(), ROOT), ([], []))
        with open(os.path.join(ROOT, R.SEAT_PAGE), encoding="utf-8") as f:
            r52, r70 = R.seat_lists(f.read())
        self.assertTrue(r52 and r70, "the page lists the gate and the door codes")


class ThePage(Tree):
    def test_the_page_is_the_catalogue_rendered(self):
        with open(os.path.join(ROOT, R.PAGE), encoding="utf-8") as f:
            self.assertEqual(f.read(), R.page_text(real()))

    def test_the_page_names_every_code_once_as_a_heading_and_does_not_name_the_lead_chosen_values(self):
        text = R.page_text(real())
        for code in real()["codes"]:
            self.assertEqual(len(re.findall(r"^### %s$" % re.escape(code), text, re.M)), 1, code)

    def test_the_print_sites_of_a_code_are_counted_and_pointed_at_by_its_class(self):
        """One site is `1 site`; a verify.environment code points at that page and a guard code at the guard's own text, never at the other's."""
        text = R.page_text(real())
        self.assertIsNone(re.search(r"(?<!\d)1 sites", text))
        for code, e in real()["codes"].items():
            if not e.get("sites"):
                continue
            n = len(e["sites"])
            body = text.split("### %s\n" % code, 1)[1].split("\n### ", 1)[0]
            line = next(l for l in body.splitlines() if l.startswith("- Printed at "))
            self.assertTrue(line.startswith("- Printed at %d site%s; " % (n, "" if n == 1 else "s")), (code, line))
            self.assertEqual("(verify-environment.md)" in line, e["class"] == "verify-environment", (code, line))
            self.assertEqual("qargi help guard" in line, e["class"] == "guard", (code, line))

    def test_a_stale_or_missing_page_is_a_problem(self):
        self.cat(real())
        self.assertTrue(any("missing" in p for p in R.check_page(real(), self.root)))
        self.put(R.PAGE, R.page_text(real()))
        self.assertEqual(R.check_page(real(), self.root), [])
        self.put(R.PAGE, R.page_text(real()) + "\nhand edit\n")
        self.assertTrue(any("not the page" in p for p in R.check_page(real(), self.root)))


class ARootWithPatternCharacters(unittest.TestCase):
    """The checks that read lib/*.sh and lib/*.py of a root take its path literally: "[sq]*odd" is a directory, not a pattern."""

    def test_raised_and_die_sites_find_the_files(self):
        root = os.path.join(tempfile.mkdtemp(prefix="refroot."), "[sq]*odd")
        self.addCleanup(shutil.rmtree, os.path.dirname(root), True)
        os.makedirs(os.path.join(root, "lib"))
        with open(os.path.join(root, "lib", "a.sh"), "w") as f:
            f.write('[ a ] || refuse demo-code verb="$v"\n[ a ] || die "one"\n')
        with open(os.path.join(root, "lib", "b.py"), "w") as f:
            f.write("refusal.refuse('demo-code', {})\n")
        self.assertEqual([(p, n, c) for p, n, c, k in R.raised(root)], [("lib/a.sh", 1, "demo-code"), ("lib/b.py", 1, "demo-code")])
        self.assertEqual(R.die_sites(root), {"lib/a.sh": 1})


class TheRatchet(Tree):
    def test_the_real_ratchet_holds(self):
        self.assertEqual(R.check_ratchet(ROOT), [])

    def test_it_counts_the_die_calls_that_are_code_and_not_comments_or_the_definition(self):
        self.put("lib/a.sh", "die() { echo x; exit 1; }\n# die \"in a comment\"\n[ a ] || die \"one\"\ncase $x in *) die \"two\";; esac; die $three\nrefuse x\n")
        self.put("lib/none.sh", "true\n")
        self.assertEqual(R.die_sites(self.root), {"lib/a.sh": 3})

    def test_a_new_die_call_fails_and_a_converted_one_asks_for_the_number_to_be_lowered(self):
        self.put("lib/a.sh", "die \"one\"\ndie \"two\"\n")
        self.put(R.RATCHET, "2 lib/a.sh\n")
        self.assertEqual(R.check_ratchet(self.root), [])
        self.put("lib/a.sh", "die \"one\"\ndie \"two\"\ndie \"three\"\n")
        self.assertTrue(any("allows 2" in p for p in R.check_ratchet(self.root)))
        self.put("lib/a.sh", "die \"one\"\nfail \"two\"\n")
        self.assertTrue(any("lower it" in p for p in R.check_ratchet(self.root)))
        self.put("lib/b.sh", "die \"new file\"\n")
        self.put("lib/a.sh", "die \"one\"\ndie \"two\"\n")
        self.assertTrue(any("lib/b.sh" in p for p in R.check_ratchet(self.root)))

    def test_the_file_is_what_sites_prints(self):
        r = subprocess.run(PY + [os.path.join(LIB, "refusal.py"), "sites"], stdout=subprocess.PIPE, universal_newlines=True)
        with open(os.path.join(ROOT, R.RATCHET), encoding="utf-8") as f:
            self.assertEqual(f.read(), r.stdout)


if __name__ == "__main__":
    unittest.main()

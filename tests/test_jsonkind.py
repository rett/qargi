#!/usr/bin/env python3
"""lib/jsonkind.py and the registry files of lib/kinds/: the parser hooks (a float, a non-finite constant, a duplicate key), the rules of a
document (R-J1 to R-J6, one broken case for each), the rules of the registry format (each broken once), the directory check, and the command
line (`check`, `check FILE|-`, `validate KIND FILE|-` on standard input and on a file, the exit statuses). A valid and an invalid document of
each of the four first kinds. Offline; a scratch home; no repository state. Run: python3 tests/test_jsonkind.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import copy, json, os, shutil, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
KINDS = os.path.join(LIB, "kinds")
sys.path.insert(0, LIB)
import jsonkind as J  # noqa: E402

PY = [sys.executable, "-B", "-I", os.path.join(LIB, "jsonkind.py")]
FIRST_KINDS = ("qargi-refusal", "qargi-handoff", "qargi-marshal-status", "qargi-marshal-check")
DRAFT_KINDS = ("qargi-local-list", "qargi-run-plan", "qargi-run-plan-check", "qargi-history", "qargi-history-entry", "qargi-suite-queue")      # registered, not pinned: no fixtures yet (tests/test_json_registry.py skips them)
CAPABILITY_KINDS = ("qargi-capability", "qargi-capability-list", "qargi-research-report", "qargi-packs-outdated", "qargi-skill-check",
                    "qargi-checkout-inventory")      # drafts of 0.3.21, registered ahead of the verbs that print them; fixtures come with a pin
VERB_KINDS = ("qargi-discover-search", "qargi-discover-entry", "qargi-discover-recommend", "qargi-capability-transition", "qargi-capability-brief",
              "qargi-pack-manifest")      # drafts of 0.3.22: the --json of discover search|show|recommend, of the capability verbs and of packs manifest
MEDIA_KINDS = ("qargi-medium-check", "qargi-medium-judge")      # drafts of the media feature: the --json of medium check and the record of medium judge-record
ARTIFACT_KINDS = ("qargi-artifact-pointer", "qargi-artifact-check")      # drafts of the media feature: the pointer artifact check reads and its --json
RENDER_KINDS = ("qargi-render-production",)      # a draft of the media feature: the production record render fetch writes beside a pointer
MANAGED_KINDS = ("qargi-paths", "qargi-lead-state")      # drafts of the managed lead: what qargi reads, writes and executes for one project (`qargi paths --json`), and the manifest of a bundle of the lead's state (`qargi lead state export|import`)
REPORT_KINDS = ("qargi-report-approvals",)
HISTORY_KINDS = ("qargi-history-stats",)      # a draft of the release after 0.3.23: the figures of the whole-suite runs; tests/test_history.py checks its document
MAX_NEST = J.MAX_DEPTH
RULE_NAMES = list(J.RULES)
DOC_RULES = RULE_NAMES[:RULE_NAMES.index("registry-not-object")]
FORMAT_RULES = RULE_NAMES[RULE_NAMES.index("registry-not-object"):]


def run(*args, stdin=None):
    p = subprocess.run(PY + list(args), input=stdin, capture_output=True)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def registry(kind):
    with open(os.path.join(KINDS, kind + ".json")) as f:
        return json.load(f)


def dump(v):
    return json.dumps(v)


def rules(findings):
    return {f[0] for f in findings}


# ---- documents that are valid against the four kinds ------------------------------------------------------------------------------

INSTANCE = "0123456789abcdef0123456789abcdef"
LEAD = {"id": "lead-a", "instance": INSTANCE, "since": "2026-01-02T03:04:05Z"}
WHO = {"instance": INSTANCE, "instance_state": "ok"}       # the fields of every status, check and handoff document about this machine's instance
SOURCE = {"observed_at": "2026-01-02T03:04:05Z", "snapshot": "5" * 64, "fetched_at": "2026-01-02T03:00:00Z", "project_id": "00112233445566778899aabbccddeeff"}      # where a status or a check comes from (schema 4)


# ---- a document of each draft kind of 0.3.21 (no fixtures: these are the test's own) ----------------------------------------------------

CAP = "cap-3f9a12c0"
CAPABILITY_DOCS = {
    "qargi-capability": lambda: {
        "schema": 1, "kind": "qargi-capability", "id": CAP, "project": "acme", "state": "decided", "need": "render the manual page",
        "terms": ["man", "roff"], "roles": ["write"], "kind_wanted": "skill", "targets": [{"role": "write", "runtime": "rt-a", "surface": "local"}],
        "source": {"type": "owner", "ref": None, "at": "2026-01-02T03:04:05Z"}, "evidence": [{"type": "noticed", "ref": "n-81c2"}],
        "candidates": [{"id": "library:skill:man-pages", "class": "library", "eligible": {"rt-a": True}}],
        "research": {"report": "7" * 64, "candidate": "library:skill:man-pages"},
        "decision": {"candidate": "library:skill:man-pages", "action": "link", "why": "it is owned", "at": "2026-01-02T03:04:05Z"},
        "closure": [{"role": "write", "runtime": "rt-a", "linked": True, "eligible": True, "delivered": "unknown"}]},
    "qargi-capability-list": lambda: {
        "schema": 1, "kind": "qargi-capability-list", "project": "acme",
        "capabilities": [{"id": CAP, "state": "open", "need": "render the manual page", "kind_wanted": None, "action": None}]},
    "qargi-research-report": lambda: {
        "schema": 1, "kind": "qargi-research-report", "digest": "7" * 64,
        "identity": {"source": "registry-a", "entry": "io.example/files", "version": "1.4.2", "repository": None, "remote_url": None},
        "fetched": "2026-01-02T03:04:05Z", "requests": 7, "failed": 0,
        "maintenance": {"created": "2025-03-02", "last_push": None, "archived": False, "releases": 14, "latest_release": "2026-11-20"},
        "adoption": None, "security": {"advisories": [{"id": "ADV-1", "severity": "high", "patched": "1.4.2", "date": None}], "policy_file": True,
                                       "issue_terms": {"security": 3}},
        "licence": "MIT", "flags": ["look-alike"], "instruction_classes": [{"class": "asks-to-approve", "quotes": [7]}],
        "quotes": {"kept": 1, "items": [{"index": 7, "field": "description", "source": "registry-a"}]}},
    "qargi-packs-outdated": lambda: {
        "schema": 1, "kind": "qargi-packs-outdated", "checked_at": None, "age_seconds": None,
        "packs": [{"name": "pdf", "pack_kind": "skill", "state": "origin-unknown", "advisories": []}]},
    "qargi-skill-check": lambda: {
        "schema": 1, "kind": "qargi-skill-check", "name": "pdf", "ok": False,
        "findings": [{"severity": "fail", "file": "SKILL.md", "line": 3, "rule": "duplicate-key", "text": "description is written twice"}]},
    "qargi-checkout-inventory": lambda: {
        "schema": 1, "kind": "qargi-checkout-inventory", "project": "acme",
        "items": [{"runtime": "rt-a", "place": "skills", "type": "skills", "reads": "yes", "path": "skills/x/SKILL.md", "ownership": "unmanaged",
                   "outside_link": False}]},
}

# a document of each draft kind of 0.3.22 (no fixtures either: these are the test's own)
VERB_DOCS = {
    "qargi-discover-search": lambda: {
        "schema": 1, "kind": "qargi-discover-search", "query": ["pdf"], "entry_kind": None, "role": "write", "online": True,
        "entries": [{"id": "registry-a:io.example/files", "entry_kind": "mcp", "name": "io.example/files", "source": "registry-a", "risk": "medium",
                     "summary": "found online", "installed": False, "online": True, "score": 4}],
        "notes": ["the source registry-b could not be reached"]},
    "qargi-discover-entry": lambda: {
        "schema": 1, "kind": "qargi-discover-entry", "id": "mcp-files", "entry_kind": "mcp", "name": "files", "source": "catalog", "summary": "files",
        "online": False, "cached": False, "fetched": None, "version": None, "roles": {"write": "recommended"}, "stack": [], "compatible_providers": ["any"],
        "risk": "medium", "risk_note": None, "install": {"name": "files", "url": "https://mcp.example.net/files", "tools": {"read_file": "always_ask"},
                                                         "needs_secret": False},
        "verify": None, "scope_hint": "project-role"},
    "qargi-discover-recommend": lambda: {
        "schema": 1, "kind": "qargi-discover-recommend", "project": "acme", "stack": ["go"],
        "roles": [{"role": "build", "entries": [{"id": "pkg-lint", "entry_kind": "package", "level": "recommended", "have": False, "risk": "low", "summary": "a linter",
                                                 "score": 23}],
                   "skipped": [{"id": "skill-x", "why": "not compatible with rt-a"}]}]},
    "qargi-capability-transition": lambda: {
        "schema": 1, "kind": "qargi-capability-transition", "verb": "need", "project": "acme", "id": CAP, "state": "open", "changed": True,
        "audit_completed": False, "note": {"id": "n1", "disposition": "followup", "resolved": True}, "next": "qargi capability interpret %s" % CAP, "notes": [],
        "capability": CAPABILITY_DOCS["qargi-capability"]()},
    "qargi-capability-brief": lambda: {
        "schema": 1, "kind": "qargi-capability-brief", "project": "acme", "id": CAP, "role": "write", "pack_kind": "skill", "name": "man-pages",
        "need": "render the manual page", "task": ["Draft a skill."], "done": "qargi skill lint .qargi-drafts/skills/man-pages --name man-pages",
        "scope": [".qargi-drafts/skills/man-pages/**"], "dispatch": "qargi local prepare ...", "agent": "qargi agent for write --project acme",
        "take_in": "qargi skill import --from-run RUN"},
    "qargi-pack-manifest": lambda: {
        "schema": 1, "kind": "qargi-pack-manifest", "scope": "role", "project": "acme", "role": "build",
        "packs": [{"name": "style", "pack_kind": "skill", "compatible_providers": ["any"], "content_hash": "0123456789abcdef", "content_sha256": "a" * 64,
                   "manifest_sha256": None, "manifest_rule": "skill-manifest/1",
                   "files": [{"path": "SKILL.md", "sha256": "b" * 64, "exec": False, "owner_exec": False, "size": 12, "refused": None},
                             {"path": "link.md", "sha256": None, "exec": False, "owner_exec": False, "size": None, "refused": "symlink"}],
                   "origin": {"type": "git", "url": "https://forge.example/a/b.git", "ref": "main", "commit": None, "path": None, "id": None, "version": None,
                              "restored": False},
                   "approval": "drift", "drift": True, "exec_bound": True}]},
}


def feature_row(**over):
    d = {"feature": "demo", "project": "proj", "status": "active", "lead": dict(LEAD), "lease": "live", "lease_clock": "wall",
         "minutes_since_renewal": 3, "ttl_minutes": 15, "renewed_at": "2026-01-02T03:04:05Z", "rev": 4, "branch": True, "ghost": False,
         "updated_by": "lead-a", "purpose": "", "goal": "a goal", "plan": "", "note": "", "finished_at": None}
    d.update(over)
    return d


def task(**over):
    t = {"run": "r1", "slug": "s", "role": "build", "started": "2026-01-02T03:04:05Z", "verified": True, "applied": False, "cleaned": False,
         "closed": False, "directory_gone": False, "state": "verified"}
    t.update(over)
    return t


def status_doc(**over):
    row = dict(feature_row(), tasks=[task()], agent_branches=["agent/s"], worktrees=[{"path": "/w", "branch": "agent/s"}], overlap={"other": ["a.txt"]})
    d = {"schema": 4, "kind": "qargi-marshal-status", "project": "proj", "integrity": "off", "backend": "refs", "remote": "checked", "features": [row],
         "agent_unattributed": [{"branch": "agent/x", "base": ""}], "instance_bind": "machine", "old_records": 0, **WHO, **SOURCE}
    d.update(over)
    return d


def check_doc(**over):
    d = {"schema": 4, "kind": "qargi-marshal-check", "project": "proj", "integrity": "off", "backend": "local", "remote": "none", "feature": "demo", "answer": "free-stale",
         "lead": dict(LEAD), "warnings": [{"text": "the lead is stale", "severity": "info"}], "instance_bind": "machine", "old_records": 0, **WHO, **SOURCE}
    d.update(over)
    return d


def head(**over):
    h = {"path": "/repo", "branch": "develop", "detached": False, "sha": "0" * 40}
    h.update(over)
    return h


def handoff_doc(**over):
    feat = {"name": "demo", "branch_exists": True, "tip": "1" * 40, "ahead": 2, "behind": None,
            "suite": {"state": "at-tip", "text": "pass at this tip", "sha": "1" * 40, "result": "pass", "at": "2026-01-02T03:04:05Z"},
            "agent_merged": ["agent/a"], "agent_unmerged": [["agent/b", 1], ["agent/c", None]], "commits": ["abc1234 a subject"],
            "worktrees": [{"path": "/w", "branch": "feature/demo"}], "tasks": [task()], "overlap": {},
            "record": {"status": "active", "lease": "live", "minutes_since_renewal": 0, "ttl_minutes": 15, "rev": 1, "ghost": False,
                       "finished_at": None, "updated_by": "lead-a", "lead": dict(LEAD), "has_record": True,
                       "data": {"purpose": "", "goal": "g", "plan": "", "note": "", "truncated": [], "from": "lead-a"}}}
    d = {"schema": 2, "kind": "qargi-handoff", "project": "proj", "generated_at": "2026-01-02T03:04:05Z", "generated_by": "lead-a", **WHO,
         "where": {"repo": "/repo", "repo_is_work_tree": True, "head": head(), "cwd": None, "develop": "0" * 40, "host": "somehost", "user": "someone",
                   "instance": INSTANCE, "qargi_data_present": True, "answers_file": "/conf/projects/proj.json"},
         "gates": [{"tier": "feature", "name": "unit", "command": "make test"}],
         "deviations": {"accepted": [{"gap": "g", "reason": "r", "date": "2026-01-01", "status": "accepted"}], "open_gaps": None},
         "features": [feat], "worktrees_unattributed": [], "agent_unattributed": [], "backend": "local", "remote": "none", "backend_fallback": False,
         "integrity": "off",
         "packs": {"provider": "rt", "unsupported": None, "render_dir": "/r", "render_exists": True, "skills_dir": "skills", "linked": True,
                   "launch": "rt --x", "launch_why": "", "render_target": "rt", "check_why": "",
                   "link_path": "/repo/skills", "check": {"exit": 0, "first": ["ok"], "last": [], "omitted": 0}},
         "environment": {"recorded": True, "check": {"head": "abc", "at_head": False, "verdict": "ENV OK", "exit": 0, "missing": 0, "expected": 0,
                                                       "time": "2026-01-02T03:04:05Z", "doctor_command": "make doctor", "builtin_minimum": False},
                         "apply": None},
         "read_first": {"memory": [{"tier": "project", "kind": "dir", "location": "/m", "indexes": ["/m/INDEX.md"]}], "repo_docs": [],
                        "status_command": "qargi marshal status --all", "successor": [{"feature": "demo", "lead": "lead-a"}]},
         "do_not_assume": ["a sentence"], "notes": [], "truncated": False}
    d.update(over)
    return d


def refusal_doc(**over):
    d = {"schema": 1, "kind": "qargi-refusal", "code": "plan-missing", "exit": 1, "verb": None, "project": None, "role": None,
         "epoch": None, "state": None, "tx": None, "detail": ""}
    d.update(over)
    return d


VALID = {"qargi-refusal": refusal_doc, "qargi-handoff": handoff_doc, "qargi-marshal-status": status_doc, "qargi-marshal-check": check_doc}

# One invalid document for each kind, by a change a real writer could make.
INVALID = {
    "qargi-refusal": (refusal_doc(schema=2), "schema-unknown"),
    "qargi-handoff": (handoff_doc(truncated="no"), "type-wrong"),
    "qargi-marshal-status": (status_doc(remote="maybe"), "enum-unknown"),
    "qargi-marshal-check": (check_doc(answer="held"), "enum-unknown"),
}


class Tmp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="jsonkind.")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def put(self, name, text):
        p = os.path.join(self.dir, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text if isinstance(text, str) else dump(text))
        return p


class ParserHooks(unittest.TestCase):
    def test_float_is_found_where_it_stands(self):
        for text, path in (('{"a": 1.5}', "$.a"), ('{"a": [1, 2e3]}', "$.a[1]"), ('{"a": {"b": 3.0}}', "$.a.b"), ('{"a": 1E-2}', "$.a")):
            v, fs = J.checked_parse(text)
            self.assertEqual([(f.rule, f.path) for f in fs], [("integer-float", path)], text)
            self.assertIsInstance(v, dict)

    def test_the_float_hook_marks_the_value(self):
        v, _ = J.parse('{"a": 1.0, "b": 1}')
        self.assertIsInstance(v["a"], J.Flt)
        self.assertNotIsInstance(v["b"], J.Flt)

    def test_non_finite_constants_are_found(self):
        for word in ("NaN", "Infinity", "-Infinity"):
            v, fs = J.checked_parse('{"a": [%s]}' % word)
            self.assertEqual([(f.rule, f.path) for f in fs], [("non-finite", "$.a[0]")], word)
            self.assertIsInstance(v["a"][0], J.NonFinite)

    def test_duplicate_key_is_found_at_any_depth(self):
        _, fs = J.checked_parse('{"a": 1, "a": 2}')
        self.assertEqual([(f.rule, f.path) for f in fs], [("duplicate-key", "$.a")])
        _, fs = J.checked_parse('{"x": [{"b": 1, "c": 2, "b": 3}]}')
        self.assertEqual([(f.rule, f.path) for f in fs], [("duplicate-key", "$.x[0].b")])

    def test_integer_range_is_plus_or_minus_two_to_the_53_minus_1(self):
        for n, ok in ((2 ** 53 - 1, True), (-(2 ** 53 - 1), True), (2 ** 53, False), (-(2 ** 53), False)):
            _, fs = J.checked_parse('{"n": %d}' % n)
            self.assertEqual(fs == [], ok, n)
            if not ok:
                self.assertEqual(fs[0].rule, "integer-range")

    def test_a_boolean_is_not_an_integer_and_a_clean_document_has_no_finding(self):
        v, fs = J.checked_parse('{"a": true, "b": [1, -2, 0], "c": "1.5", "d": null}')
        self.assertEqual(fs, [])
        self.assertEqual(v["b"], [1, -2, 0])

    def test_text_that_is_not_one_document(self):
        for text, rule in (("", "truncated"), ("  \n", "truncated"), ('{"a": ', "truncated"), ('{"a": 1', "truncated"), ('{"a": 1} {"b": 2}', "two-documents"),
                           ('{"a": 1} x', "two-documents"), ("{'a': 1}", "invalid-json"), ('{"a" 1}', "invalid-json")):
            _, fs = J.checked_parse(text)
            self.assertEqual([f.rule for f in fs], [rule], repr(text))
        _, fs = J.checked_parse(b"\xff\xfe")
        self.assertEqual([f.rule for f in fs], ["invalid-json"])


class Documents(unittest.TestCase):
    """The rules of a document, each broken once, on the status kind (schema 4)."""
    def check(self, text, kind="qargi-marshal-status"):
        return J.validate(os.path.join(KINDS, kind + ".json"), text)

    def test_the_integrity_and_the_severity_of_a_check_are_closed_enums(self):
        for word in ("off", "advisory", "strict"):
            self.assertEqual(self.check(dump(check_doc(integrity=word)), "qargi-marshal-check"), [], word)
        self.assertEqual(rules(self.check(dump(check_doc(integrity="on")), "qargi-marshal-check")), {"enum-unknown"})
        self.assertEqual(rules(self.check(dump({k: v for k, v in check_doc().items() if k != "integrity"}), "qargi-marshal-check")), {"required-missing"})
        for word in ("info", "damaging"):
            self.assertEqual(self.check(dump(check_doc(warnings=[{"text": "x", "severity": word}])), "qargi-marshal-check"), [], word)
        for bad, rule in ((check_doc(warnings=[{"text": "x", "severity": "fatal"}]), "enum-unknown"), (check_doc(warnings=["a sentence"]), "type-wrong"),
                          (check_doc(warnings=[{"text": "x"}]), "required-missing")):
            self.assertEqual(rules(self.check(dump(bad), "qargi-marshal-check")), {rule}, rule)

    def test_a_lead_is_the_pair_instance_and_id_and_the_instance_is_an_id(self):
        """A lead with a user and a host and no instance is the shape before 0.3.11; an instance, a lead's or the top level's, is checked against the pattern of an id."""
        for kind, doc, make in (("qargi-marshal-status", status_doc, lambda lead: status_doc(features=[feature_row(lead=lead)])),
                                ("qargi-marshal-check", check_doc, lambda lead: check_doc(lead=lead)),
                                ("qargi-handoff", handoff_doc, None)):
            with self.subTest(kind=kind):
                self.assertEqual(self.check(dump(doc()), kind), [])
                if make is not None:
                    old = {"id": "lead-a", "user": "someone", "host": "somehost", "since": "2026-01-02T03:04:05Z"}
                    self.assertEqual(rules(self.check(dump(make(old)), kind)), {"required-missing"}, "a lead with a user and no instance is invalid")
                    self.assertEqual(rules(self.check(dump(make(dict(LEAD, instance="a b"))), kind)), {"pattern-mismatch"}, "a lead whose instance is not an id")
                    self.assertEqual(rules(self.check(dump(make(dict(LEAD, worktree="0123456789abcdef"))), kind)), set(), "worktree is optional and a digest")
                    no_worktree = {k: v for k, v in LEAD.items() if k != "worktree"}
                    self.assertEqual(self.check(dump(make(no_worktree)), kind), [], "a lead without worktree is valid")
                self.assertEqual(rules(self.check(dump(doc(instance="a b")), kind)), {"pattern-mismatch"}, "the top-level instance is an id")
                self.assertEqual(self.check(dump(doc(instance=None, instance_state="none")), kind), [], "no instance: null")
                self.assertEqual(rules(self.check(dump(doc(instance_state="copied")), kind)), {"enum-unknown"})
        for kind, doc in (("qargi-marshal-status", status_doc), ("qargi-marshal-check", check_doc)):
            with self.subTest(kind=kind, field="instance_bind"):
                self.assertEqual(self.check(dump(doc(instance_bind=None, instance=None, instance_state="none")), kind), [])
                self.assertEqual(self.check(dump(doc(instance_bind="none")), kind), [])
                self.assertEqual(rules(self.check(dump(doc(instance_bind="host")), kind)), {"enum-unknown"})
                self.assertEqual(rules(self.check(dump(doc(old_records="0")), kind)), {"integer-string"})
                self.assertEqual(rules(self.check(dump({k: v for k, v in doc().items() if k != "old_records"}), kind)), {"required-missing"})

    def test_where_the_answer_comes_from_is_four_required_fields(self):
        """observed_at, snapshot, fetched_at and project_id (schema 4): the two times and the id may be null where the registry says so, the snapshot is 64 hex."""
        for kind, doc in (("qargi-marshal-status", status_doc), ("qargi-marshal-check", check_doc)):
            with self.subTest(kind=kind):
                for field in SOURCE:
                    self.assertEqual([f.rule for f in self.check(dump({k: v for k, v in doc().items() if k != field}), kind)], ["required-missing"], field)
                self.assertEqual(self.check(dump(doc(fetched_at=None, project_id=None)), kind), [])
                self.assertEqual(rules(self.check(dump(doc(observed_at=None)), kind)), {"null-not-allowed"})
                self.assertEqual(rules(self.check(dump(doc(snapshot=None)), kind)), {"null-not-allowed"})
                for field, bad in (("observed_at", "2026-01-02 03:04:05"), ("observed_at", "2026-01-02T03:04:05+00:00"), ("snapshot", "5" * 63), ("snapshot", "G" * 64),
                                   ("fetched_at", "yesterday"), ("project_id", "x"), ("project_id", "00112233445566778899AABBCCDDEEFF"), ("project_id", "0" * 31)):
                    self.assertEqual(rules(self.check(dump(doc(**{field: bad})), kind)), {"pattern-mismatch"}, "%s %r" % (field, bad))
                self.assertEqual(rules(self.check(dump(doc(project_id=5)), kind)), {"type-wrong"})
        self.assertEqual([h["schema"] for h in registry("qargi-marshal-status")["history"]][-1], 4)
        self.assertEqual(registry("qargi-marshal-check")["history"][-1]["since"], "0.3.12")

    def test_every_rule_of_a_document_has_a_broken_case(self):
        good = dump(status_doc())
        broken = {
            "invalid-json": "{'a': 1}",
            "truncated": good[:len(good) // 2],
            "two-documents": good + "\n" + good,
            "not-an-object": "[1, 2]",
            "schema-missing": dump({k: v for k, v in status_doc().items() if k != "schema"}),
            "schema-string": dump(status_doc(schema="1")),
            "schema-float": good.replace('"schema": 4,', '"schema": 4.0,', 1),
            "schema-unknown": dump(status_doc(schema=5)),
            "kind-missing": dump({k: v for k, v in status_doc().items() if k != "kind"}),
            "kind-wrong": dump(status_doc(kind="qargi-marshal-check")),
            "required-missing": dump({k: v for k, v in status_doc().items() if k != "project"}),
            "type-wrong": dump(status_doc(features={})),
            "integer-string": dump(status_doc(features=[feature_row(ttl_minutes="15")])),
            "enum-unknown": dump(status_doc(backend="cloud")),
            "null-not-allowed": dump(status_doc(project=None)),
            "pattern-mismatch": None,
            "const-wrong": None,
            "integer-float": dump(status_doc(features=[feature_row(minutes_since_renewal=3.0)])),
            "non-finite": good.replace('"rev": 4', '"rev": NaN', 1),
            "integer-range": dump(status_doc(features=[feature_row(rev=2 ** 53)])),
            "duplicate-key": good.replace('"project": "proj",', '"project": "proj", "project": "proj",', 1),
            "too-deep": '{"deep": ' + "[" * 5000 + "]" * 5000 + "}",
        }
        self.assertEqual(sorted(k for k in broken if k not in ("pattern-mismatch", "const-wrong")), sorted(set(DOC_RULES) - {"pattern-mismatch", "const-wrong"}))
        for rule, text in broken.items():
            if text is None:
                continue
            fs = self.check(text)
            self.assertIn(rule, rules(fs), "%s: %s" % (rule, [f.line() for f in fs]))
            self.assertTrue(fs, rule)

    def test_pattern_and_const_of_a_nested_field(self):
        reg = copy.deepcopy(registry("qargi-refusal"))
        reg["document"]["properties"]["detail"] = {"type": "string", "pattern": "^a+$"}
        reg["document"]["properties"]["code"] = {"type": "string", "const": "plan-missing"}
        self.assertEqual(J.check_registry(reg), [])
        self.assertEqual(J.validate_doc(reg, dump(refusal_doc(detail="aaa"))), [])
        self.assertEqual([f.rule for f in J.validate_doc(reg, dump(refusal_doc(detail="b")))], ["pattern-mismatch"])
        self.assertEqual([f.rule for f in J.validate_doc(reg, dump(refusal_doc(detail="a", code="other-code")))], ["const-wrong"])

    def test_rules_of_a_float_in_schema_and_a_float_among_unknown_fields(self):
        self.assertEqual([f[0] for f in self.check('{"schema": 1.0, "kind": "qargi-marshal-status"}')][:1], ["schema-float"])
        fs = self.check(dump(status_doc(extra_field=1.5)))
        self.assertEqual(sorted(rules(fs)), ["integer-float"])
        self.assertEqual([f.path for f in fs], ["$.extra_field"])

    def test_an_unknown_field_is_accepted(self):
        doc = status_doc(brand_new={"a": [1, 2]})
        doc["features"][0]["also_new"] = "x"
        self.assertEqual(self.check(dump(doc)), [])

    def test_findings_are_pairs_with_a_sentence_and_a_path(self):
        fs = self.check(dump(status_doc(features=[feature_row(status="gone")])))
        self.assertEqual(len(fs), 1)
        rule, path = fs[0]
        self.assertEqual((rule, path), ("enum-unknown", "$.features[0].status"))
        self.assertIn("gone", fs[0].message)

    def test_a_registry_that_is_not_well_formed_is_an_error_not_a_finding(self):
        d = tempfile.mkdtemp(prefix="jsonkind.")
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "x.json")
        with open(p, "w") as f:
            f.write('{"registry": 1}')
        with self.assertRaises(J.RegistryError):
            J.validate(p, "{}")

    def test_a_valid_and_an_invalid_document_of_each_kind(self):
        for kind in FIRST_KINDS:
            self.assertEqual(self.check(dump(VALID[kind]()), kind), [], kind)
            doc, rule = INVALID[kind]
            fs = self.check(dump(doc), kind)
            self.assertEqual([f.rule for f in fs], [rule], "%s: %s" % (kind, [f.line() for f in fs]))

    def test_the_minimal_document_of_each_kind_needs_only_the_required_fields(self):
        for kind in FIRST_KINDS:
            reg = registry(kind)
            doc = VALID[kind]()
            for k in list(doc):
                if k not in reg["document"]["required"]:
                    del doc[k]
            self.assertEqual(self.check(dump(doc), kind), [], kind)

    def test_each_required_field_of_each_kind_is_needed(self):
        for kind in FIRST_KINDS:
            reg = registry(kind)
            for k in reg["document"]["required"]:
                if k in ("schema", "kind"):
                    continue
                doc = VALID[kind]()
                del doc[k]
                self.assertEqual([f.rule for f in self.check(dump(doc), kind)], ["required-missing"], "%s %s" % (kind, k))

    def test_the_status_row_of_a_refs_record_with_a_float_age_is_refused(self):
        # the defect of the code before the pin (the age was a float on the refs backend): the registry says an integer
        fs = self.check(dump(status_doc(features=[feature_row(minutes_since_renewal=3.0)])))
        self.assertEqual([(f.rule, f.path) for f in fs], [("integer-float", "$.features[0].minutes_since_renewal")])

    def test_the_marker_of_a_refusal_equals_the_number_of_its_prefix(self):
        self.assertEqual(registry("qargi-refusal")["document"]["properties"]["schema"], {"const": 1})
        self.assertEqual(registry("qargi-refusal")["stream"], "stderr")


class RegistryFormat(Tmp):
    """The rules of the registry format, each broken once on a copy of a real file."""
    def reg(self):
        r = copy.deepcopy(registry("qargi-marshal-check"))
        r["schema"], r["history"] = 1, r["history"][:1]      # a copy at its first integer, so that each test breaks the one rule it names
        r["document"]["properties"]["schema"] = {"const": 1}
        return r

    def test_the_real_files_are_well_formed(self):
        self.assertEqual(J.check_dir(), [])
        for kind in FIRST_KINDS:
            self.assertEqual(J.check_registry(registry(kind)), [], kind)
            self.assertEqual(registry(kind)["kind"], kind)

    def test_every_rule_of_the_format_is_broken_once(self):
        def doc(fn):
            r = self.reg()
            fn(r["document"])
            return r

        def top(fn):
            r = self.reg()
            fn(r)
            return r
        props = lambda d: d["properties"]
        deep = {"type": "array", "items": {}}
        cur = deep
        for _ in range(MAX_NEST + 2):
            cur["items"] = {"type": "array", "items": {}}
            cur = cur["items"]
        cases = {
            "registry-version": top(lambda r: r.update(registry=1)),
            "writes-forms": top(lambda r: r["writes"].pop("marshal check --json --no-write")),
            "writes-entry": top(lambda r: r["writes"]["marshal check --json"][0].update(extra="x")),
            "writes-target": top(lambda r: r["writes"]["marshal check --json"][0].update(target="the-moon")),
            "writes-order": top(lambda r: r["writes"]["marshal check --json"].reverse()),
            "writes-emitter": top(lambda r: r["writes"].update({"marshal check --json": "emitter"})),
            "envelope-missing": top(lambda r: r.pop("about")),
            "envelope-unknown": top(lambda r: r.update(extra="x")),
            "envelope-type": top(lambda r: r.update(verbs=[])),
            "kind-name": top(lambda r: r.update(kind="Check")),
            "schema-number": top(lambda r: r.update(schema=0)),
            "status-value": top(lambda r: r.update(status="released")),
            "since-form": top(lambda r: r.update(since="0.3")),
            "stream-value": top(lambda r: r.update(stream="file")),
            "stream-none-pinned": top(lambda r: r.update(stream="none")),
            "history-entry": top(lambda r: r.update(history=[{"schema": 1}])),
            "history-order": top(lambda r: r.update(schema=2)),
            "history-since": top(lambda r: r["history"][0].update(since="0.3.8")),
            "document-not-object": top(lambda r: r.update(document={"type": "array"})),
            "document-markers": doc(lambda d: d["required"].remove("kind")),
            "node-not-object": doc(lambda d: props(d).update(project="string")),
            "keyword-unknown": doc(lambda d: props(d)["project"].update(maxLength=3)),
            "keyword-needs-type": doc(lambda d: props(d).update(project={"pattern": "^a$"})),
            "type-number": doc(lambda d: props(d).update(project={"type": "number"})),
            "type-unknown": doc(lambda d: props(d).update(project={"type": "date"})),
            "enum-shape": doc(lambda d: props(d).update(project={"enum": []})),
            "const-shape": doc(lambda d: props(d).update(project={"const": [1]})),
            "value-type-mismatch": doc(lambda d: props(d).update(project={"type": "string", "const": 1})),
            "pattern-invalid": doc(lambda d: props(d).update(project={"type": "string", "pattern": "("})),
            "required-shape": doc(lambda d: d.update(required="project")),
            "required-unknown": doc(lambda d: d["required"].append("ghost_field")),
            "required-after-pin": doc(lambda d: props(d)["project"].update({"x-since": "0.4.0"})),
            "properties-shape": doc(lambda d: props(d).update(project={"type": "object", "properties": []})),
            "items-shape": doc(lambda d: props(d).update(project={"type": "array", "items": []})),
            "additional-shape": doc(lambda d: props(d).update(project={"type": "object", "additionalProperties": False})),
            "ref-form": doc(lambda d: props(d).update(project={"$ref": "lead"})),
            "ref-unresolved": doc(lambda d: props(d).update(project={"$ref": "#/$defs/nope"})),
            "ref-cycle": doc(lambda d: d["$defs"].update(a={"$ref": "#/$defs/b"}, b={"$ref": "#/$defs/a"})),
            "ref-siblings": doc(lambda d: props(d).update(project={"$ref": "#/$defs/lead", "type": "object"})),
            "defs-shape": doc(lambda d: props(d).update(project={"type": "string", "$defs": {}})),
            "annotation-type": doc(lambda d: props(d)["project"].update({"x-text": "yes"})),
            "annotation-misplaced": doc(lambda d: props(d)["project"].update({"x-ordered": True})),
            "reserved-not-null": doc(lambda d: props(d).update(project={"type": "string", "x-reserved": True})),
            "too-nested": doc(lambda d: props(d).update(project=deep)),
        }
        self.assertEqual(sorted(cases), sorted(set(FORMAT_RULES) - {"registry-not-object", "directory-entry", "directory-empty", "directory-unreadable",
                                                                    "file-name", "kind-duplicate"}))
        for rule, reg in cases.items():
            self.assertIn(rule, rules(J.check_registry(reg)), rule)

    def test_writes_is_an_entry_for_each_form_and_forms_maps_a_call_to_it(self):
        """The rules of `writes` and `forms`, one change at a time on a copy of a real file, and what each finding names."""
        def broken(fn):
            r = self.reg()
            fn(r)
            return [(f.rule, f.path) for f in J.check_registry(r)]
        key = "marshal check --json"
        self.assertEqual(broken(lambda r: None), [])
        # a form without an entry, an entry that is no form
        self.assertEqual(broken(lambda r: r["writes"].pop("marshal check --json --no-fetch"))[0][0], "writes-forms")
        self.assertEqual(broken(lambda r: r["writes"].update({"marshal check --json --nothing": []}))[0], ("writes-forms", "$.writes"))      # and the key itself carries an option that `precedence` does not have
        # an entry: both keys and nothing else, `when` one line, the value an array or emitter
        self.assertEqual(broken(lambda r: r["writes"][key][0].pop("when")), [("writes-entry", '$.writes["%s"][0]' % key)])
        self.assertEqual(broken(lambda r: r["writes"][key][0].update(when="two\nlines")), [("writes-entry", '$.writes["%s"][0]' % key)])
        self.assertEqual(broken(lambda r: r["writes"][key][0].update(when=" padded")), [("writes-entry", '$.writes["%s"][0]' % key)])
        self.assertEqual(broken(lambda r: r["writes"].update({key: "nothing"})), [("writes-entry", '$.writes["%s"]' % key)])
        self.assertEqual(broken(lambda r: r["writes"].update({key: [{"target": "marshal-record"}]})), [("writes-entry", '$.writes["%s"][0]' % key)])
        # a target outside the vocabulary, a repeated one, one out of order
        self.assertEqual(broken(lambda r: r["writes"][key][1].update(target="elsewhere")), [("writes-target", '$.writes["%s"][1].target' % key)])
        self.assertEqual(broken(lambda r: r["writes"][key].append(dict(r["writes"][key][0]))), [("writes-order", '$.writes["%s"]' % key)])
        self.assertEqual(broken(lambda r: r["writes"][key].reverse()), [("writes-order", '$.writes["%s"]' % key)])
        # writes is an object, forms is {ignore, precedence}, and emitter is for a verb that is no command line
        self.assertEqual(broken(lambda r: r.update(writes="Nothing.")), [("envelope-type", "$.writes")])
        self.assertEqual(broken(lambda r: r.pop("forms")), [("envelope-missing", "$.forms")])
        self.assertEqual(broken(lambda r: r.update(forms={"ignore": []})), [("envelope-type", "$.forms")])
        self.assertEqual(broken(lambda r: r.update(forms={"ignore": ["project"], "precedence": []}))[0], ("envelope-type", "$.forms"))
        # the options: in both lists, a key with an option that is not in `precedence`, with an option of `ignore`, with two of `precedence`
        self.assertEqual(broken(lambda r: r["forms"].update(ignore=["--project", "--as", "--no-write"]))[0], ("writes-forms", "$.forms"))
        self.assertEqual(broken(lambda r: r["forms"].update(precedence=["--no-write", "--assume-unreachable-ok"]))[0][0], "writes-forms")
        self.assertEqual(broken(lambda r: r["forms"].update(ignore=["--project", "--as", "--no-fetch"], precedence=["--no-write", "--assume-unreachable-ok"]))[0][0], "writes-forms")
        both = "marshal check --json --no-fetch --no-write"
        self.assertEqual(broken(lambda r: (r["verbs"].append(both), r["writes"].update({both: []}))), [("writes-forms", '$.writes["%s"]' % both)])
        r = self.reg()
        r["verbs"].append("marshal check --json --as ID")
        r["writes"]["marshal check --json --as ID"] = []
        self.assertEqual([f.rule for f in J.check_registry(r)], ["writes-forms"])
        # a verb string that is no command line may be emitter, a command line may not
        r = copy.deepcopy(registry("qargi-refusal"))
        self.assertEqual(J.check_registry(r), [])
        self.assertEqual(list(r["writes"].values()), ["emitter"])
        self.assertEqual(J.WRITE_TARGETS and list(J.WRITE_TARGETS), ["marshal-record", "refs-cache", "observation-cache", "acceptance-marks", "audit-log", "named-file",
                                                                       "handoff-stamp", "qargi-setup", "temp-file", "capability-record", "noticed-events",
                                                                       "research-cache", "judge-log", "artifact-store", "render-gate", "render-files", "lead-state-bundle",
                                                                       "lead-state-import"])

    def test_every_form_of_every_file_has_an_entry_and_nothing_else_has(self):
        for kind in J.kind_names():
            r = registry(kind)
            self.assertEqual(sorted(r["writes"]), sorted(r["verbs"]), kind)
            self.assertEqual(r["registry"], J.REGISTRY_FORMAT, kind)
            self.assertEqual(sorted(r["forms"]), ["ignore", "precedence"], kind)

    def test_a_registry_file_of_format_1_is_refused_and_a_frozen_one_is_judged_by_its_document(self):
        frozen = os.path.join(ROOT, "tests", "fixtures", "json", "qargi-handoff", "v1", "registry.json")
        with open(frozen, "rb") as f:
            raw = f.read()
        old = json.loads(raw)
        self.assertEqual(old["registry"], 1)
        self.assertIsInstance(old["writes"], str)
        # check, and the directory check, take format 2 only
        rc, out, err = run("check", frozen)
        self.assertEqual(rc, 1)
        self.assertIn("registry-version", err)
        self.assertIn("writes", err)
        reg, fs = J.load_registry(frozen)
        self.assertIsNone(reg)
        self.assertIn("registry-version", rules(fs))
        # check_shape looks at kind, schema, since and the document, and at nothing of the envelope
        self.assertEqual(J.check_shape(old), [])
        reg, fs = J.load_shape(frozen)
        self.assertEqual((fs, reg["kind"]), ([], "qargi-handoff"))
        self.assertEqual(J.check_shape(registry("qargi-handoff")), [])
        for change, rule in ((lambda r: r["document"]["properties"].update(project={"type": "number"}), "type-number"),
                             (lambda r: r.update(kind="Handoff"), "kind-name"), (lambda r: r.update(schema=0), "schema-number"), (lambda r: r.update(since="0.3"), "since-form"),
                             (lambda r: r["document"]["required"].remove("kind"), "document-markers"), (lambda r: r.pop("document"), "envelope-missing")):
            r = copy.deepcopy(old)
            change(r)
            self.assertIn(rule, rules(J.check_shape(r)), rule)
        self.assertEqual([f.rule for f in J.check_shape([])], ["registry-not-object"])
        # what is not in the list is not looked at: a broken `writes`, a missing `forms`, an unknown key
        r = copy.deepcopy(old)
        r.update(registry=7, writes=[], verbs=[], extra="x")
        self.assertEqual(J.check_shape(r), [])

    def test_a_break_names_the_rule_and_the_path(self):
        r = self.reg()
        r["document"]["properties"]["project"] = {"type": "number"}
        fs = J.check_registry(r)
        self.assertEqual([(f.rule, f.path) for f in fs], [("type-number", "$.document.properties.project.type")])

    def test_registry_not_object(self):
        self.assertEqual([f.rule for f in J.check_registry([])], ["registry-not-object"])
        _, fs = J.check_text(b"[]")
        self.assertEqual([f.rule for f in fs], ["registry-not-object"])

    def test_the_parser_hooks_apply_to_a_registry_file_too(self):
        text = dump(self.reg())
        for rule, bad in (("duplicate-key", text.replace('"registry": 2,', '"registry": 2, "registry": 2,', 1)),
                          ("integer-float", text.replace('"registry": 2,', '"registry": 2.0,', 1)),
                          ("schema-float", text.replace('"schema": 1,', '"schema": 1.0,', 1)),
                          ("non-finite", text.replace('"registry": 2', '"registry": NaN', 1)),
                          ("truncated", text[:50])):
            reg, fs = J.check_text(bad)
            self.assertIsNone(reg, rule)
            self.assertIn(rule, rules(fs), rule)

    def test_the_directory_rules(self):
        good = dump(self.reg())
        # an empty directory
        self.assertEqual([f.rule for f in J.check_dir(self.dir)], ["directory-empty"])
        self.assertEqual([f.rule for f in J.check_dir(os.path.join(self.dir, "missing"))], ["directory-unreadable"])
        self.put("qargi-marshal-check.json", good)
        self.assertEqual(J.check_dir(self.dir), [])
        # a file that is not named after its kind, a second file with the same kind, a file that is not a plain .json file, a link
        self.put("qargi-other.json", good)
        self.put("notes.txt", "x")
        os.symlink(os.path.join(self.dir, "qargi-marshal-check.json"), os.path.join(self.dir, "link.json"))
        os.mkdir(os.path.join(self.dir, "sub.json"))
        fs = J.check_dir(self.dir)
        self.assertEqual(sorted((f.where, f.rule) for f in fs),
                         [("link.json", "directory-entry"), ("notes.txt", "directory-entry"), ("qargi-other.json", "file-name"),
                          ("qargi-other.json", "kind-duplicate"), ("sub.json", "directory-entry")])

    def test_a_broken_file_in_the_directory_is_named(self):
        self.put("qargi-marshal-check.json", self.reg())
        r = self.reg()
        r["kind"] = "qargi-second"
        r["history"] = [{"schema": 1, "since": "0.3.9", "change": "x"}]
        r["document"]["properties"]["kind"] = {"const": "qargi-second"}
        r["document"]["properties"]["project"] = {"type": "number"}
        self.put("qargi-second.json", r)
        fs = J.check_dir(self.dir)
        self.assertEqual([(f.where, f.rule) for f in fs], [("qargi-second.json", "type-number")])

    def test_the_manifest_lists_each_kind_with_the_digest_of_its_file(self):
        import hashlib
        self.put("qargi-marshal-check.json", self.reg())
        r = self.reg()
        r["kind"], r["status"] = "qargi-second", "draft"
        r["document"]["properties"]["kind"] = {"const": "qargi-second"}
        self.put("qargi-second.json", r)
        text, fs = J.manifest(self.dir)
        self.assertEqual(fs, [])
        def digest(k):
            with open(os.path.join(self.dir, k + ".json"), "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()
        want = [{"kind": k, "status": st, "schema": 1, "sha256": digest(k), "frozen": {}} for k, st in (("qargi-marshal-check", "pinned"), ("qargi-second", "draft"))]
        self.assertEqual(json.loads(text), {"manifest": 1, "kinds": want})
        self.assertTrue(text.endswith("}\n"))
        # the manifest is no registry file: the directory check leaves it alone, and it does not change the manifest
        self.put("MANIFEST.json", text)
        self.assertEqual(J.check_dir(self.dir), [])
        self.assertEqual(J.manifest(self.dir), (text, []))
        self.assertEqual(J.manifest_digest(self.dir), hashlib.sha256(text.encode()).hexdigest())
        # a symlink of that name is still a file the directory does not allow, and a broken registry file gives no manifest
        os.remove(os.path.join(self.dir, "MANIFEST.json"))
        os.symlink(os.path.join(self.dir, "qargi-second.json"), os.path.join(self.dir, "MANIFEST.json"))
        self.assertEqual([(f.where, f.rule) for f in J.check_dir(self.dir)], [("MANIFEST.json", "directory-entry")])
        os.remove(os.path.join(self.dir, "MANIFEST.json"))
        self.put("qargi-second.json", "{}")
        text, fs = J.manifest(self.dir)
        self.assertIsNone(text)
        self.assertTrue(fs)
        self.assertIsNone(J.manifest_digest(self.dir))

    def test_the_committed_manifest_is_what_the_registry_files_make(self):
        text, fs = J.manifest()
        self.assertEqual(fs, [])
        with open(os.path.join(KINDS, "MANIFEST.json"), encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), text)
        self.assertEqual(run("manifest")[:2], (0, text))
        self.assertEqual(run("manifest", "--check"), (0, "", ""))

    def test_a_tree_without_its_frozen_copies_makes_no_manifest_and_says_why(self):
        # a pinned kind whose frozen copy of its integer is not there (an install made with --copy leaves tests/ out): findings, never `frozen: {}` in silence
        self.put("qargi-marshal-check.json", self.reg())
        fs = J.frozen_missing(self.dir)
        self.assertEqual([(f.where, f.rule) for f in fs], [("qargi-marshal-check.json", "directory-unreadable")])
        self.assertIn("v1/registry.json", fs[0].message)
        r = self.reg()
        r["kind"], r["status"] = "qargi-second", "draft"
        r["document"]["properties"]["kind"] = {"const": "qargi-second"}
        self.put("qargi-second.json", r)
        self.assertEqual(len(J.frozen_missing(self.dir)), 1)      # a draft has none and needs none
        self.assertEqual(J.frozen_missing(), [])                  # this checkout has them all
        # the command line of a copy of lib/ with no tests/ next to it
        top = os.path.join(self.dir, "copy")
        shutil.copytree(LIB, os.path.join(top, "lib"), ignore=shutil.ignore_patterns("__pycache__"))
        for args in (("manifest",), ("manifest", "--check")):
            p = subprocess.run([sys.executable, "-B", "-I", os.path.join(top, "lib", "jsonkind.py")] + list(args), capture_output=True, text=True)
            self.assertEqual(p.returncode, 1, args)
            self.assertEqual(p.stdout, "")
            self.assertIn("the frozen copy of qargi-handoff schema", p.stderr)
            self.assertIn("without tests/", p.stderr)

    def test_every_rule_has_a_sentence(self):
        for r in RULE_NAMES:
            self.assertTrue(J.RULES[r].strip(), r)

    def test_the_four_first_kinds_are_pinned_at_the_first_release_and_named_after_their_files(self):
        self.assertEqual(J.kind_names(), sorted(FIRST_KINDS + DRAFT_KINDS + CAPABILITY_KINDS + VERB_KINDS + MEDIA_KINDS + ARTIFACT_KINDS + RENDER_KINDS + MANAGED_KINDS + HISTORY_KINDS + REPORT_KINDS))
        for kind in FIRST_KINDS:
            r = registry(kind)
            schema = {"qargi-marshal-status": 4, "qargi-marshal-check": 4, "qargi-handoff": 2}.get(kind, 1)      # 0.3.10: the required `integrity`; 0.3.11: the lead is {id, instance, since}; 0.3.12: observed_at, snapshot, fetched_at, project_id
            self.assertEqual((r["registry"], r["schema"], r["status"], r["since"]), (2, schema, "pinned", "0.3.9"), kind)

    def test_the_production_record_is_a_draft_that_is_never_printed_and_a_record_of_it_is_valid(self):
        r = registry("qargi-render-production")
        self.assertEqual((r["registry"], r["schema"], r["status"], r["since"], r["stream"]), (2, 1, "draft", "0.3.23", "none"))
        self.assertEqual([w["target"] for w in r["writes"]["render fetch ENVELOPE ATTEMPT SLOT --to DIR"]],
                         ["audit-log", "artifact-store", "render-gate", "render-files"])
        d = "sha256:" + "a" * 64
        doc = {"schema": 1, "kind": "qargi-render-production", "envelope": {"id": "renv-0001", "sha256": d}, "attempt_id": "att-0123", "intent_id": "intent-0123",
               "launch_sha256": d, "receipt": {"sequence": 3, "sha256": d}, "slot": "intent-0123-image-1",
               "output": {"sha256": "b" * 64, "size": 1234, "media_type": "image/png"}, "generator": {"pack": "flux-3-1", "pack_sha256": d, "model": "flux-3.1-quality"},
               "medium": {"name": "storybook", "sha256": d, "spec_sha256": d}}
        path = os.path.join(KINDS, "qargi-render-production.json")
        self.assertEqual(J.validate(path, dump(doc)), [])
        for key in ("receipt", "medium", "launch_sha256"):
            broken = dict(doc)
            del broken[key]
            self.assertTrue(J.validate(path, dump(broken)), key)
        self.assertTrue(J.validate(path, dump(dict(doc, output=dict(doc["output"], media_type="image/webp")))))

    def test_the_run_plan_kinds_are_drafts_of_the_release_that_adds_them(self):
        for kind in DRAFT_KINDS:
            r = registry(kind)
            self.assertEqual((r["registry"], r["schema"], r["status"], r["since"]), (2, 1, "draft", "0.3.10"), kind)

    def test_the_kinds_of_the_capability_verbs_are_drafts_of_0_3_21_with_no_fixtures_and_a_document_of_each_is_valid(self):
        """Registered as drafts ahead of their verbs: well formed, no fixture directory (fixtures come when a kind is pinned), a document of each is
        valid, and the same document with one required field removed is not. A report of research holds no text a source wrote."""
        for kind in CAPABILITY_KINDS:
            with self.subTest(kind=kind):
                r = registry(kind)
                self.assertEqual((r["registry"], r["schema"], r["status"], r["since"], r["stream"]), (2, 1, "draft", "0.3.21", "stdout"))
                self.assertEqual(r["history"], [{"schema": 1, "since": "0.3.21", "change": "first draft"}])
                self.assertEqual(J.check_registry(r), [])
                self.assertFalse(os.path.exists(os.path.join(ROOT, "tests", "fixtures", "json", kind)), "a draft has no fixtures")
                doc = CAPABILITY_DOCS[kind]()
                self.assertEqual([f.line() for f in J.validate(os.path.join(KINDS, kind + ".json"), dump(doc))], [])
                for field in r["document"]["required"]:
                    short = {k: v for k, v in doc.items() if k != field}
                    self.assertIn("required-missing" if field not in ("schema", "kind") else field + "-missing",
                                  [f.rule for f in J.validate(os.path.join(KINDS, kind + ".json"), dump(short))], field)
        names, texts = set(), set()
        def walk(node):
            for name, sub in (node.get("properties") or {}).items():
                names.add(name)
                if sub.get("x-text"):
                    texts.add(name)
                walk(sub)
            for sub in (node.get("$defs") or {}).values():
                walk(sub)
        walk(registry("qargi-research-report")["document"])
        self.assertEqual(texts, {"fetched"}, "the one text field of a research report is the time of the fetch")
        self.assertFalse(names & {"text", "summary", "title", "body", "description"}, "no field of a research report carries text a source wrote")

    def test_the_kinds_of_the_verbs_given_json_in_0_3_22_are_drafts_with_no_fixtures_and_a_document_of_each_is_valid(self):
        """discover search|show|recommend --json and the capability verbs that record, decide or brief: well formed drafts of 0.3.22 on standard output, no
        fixture directory, a document of each valid and invalid with any required field removed; every form says what it writes, and an offline form
        of discover writes nothing."""
        for kind in VERB_KINDS:
            with self.subTest(kind=kind):
                r = registry(kind)
                self.assertEqual((r["registry"], r["schema"], r["status"], r["since"], r["stream"]), (2, 1, "draft", "0.3.22", "stdout"))
                self.assertEqual(r["history"], [{"schema": 1, "since": "0.3.22", "change": "first draft"}])
                self.assertEqual(J.check_registry(r), [])
                self.assertFalse(os.path.exists(os.path.join(ROOT, "tests", "fixtures", "json", kind)), "a draft has no fixtures")
                doc = VERB_DOCS[kind]()
                self.assertEqual([f.line() for f in J.validate(os.path.join(KINDS, kind + ".json"), dump(doc))], [])
                for field in r["document"]["required"]:
                    short = {k: v for k, v in doc.items() if k != field}
                    self.assertIn("required-missing" if field not in ("schema", "kind") else field + "-missing",
                                  [f.rule for f in J.validate(os.path.join(KINDS, kind + ".json"), dump(short))], field)
        for kind, form in (("qargi-discover-search", "discover search QUERY --json"), ("qargi-discover-entry", "discover show ID --json"),
                           ("qargi-capability-brief", "capability brief CAP --json"), ("qargi-pack-manifest", "packs manifest --json"),
                           ("qargi-pack-manifest", "packs manifest PROJECT ROLE --json")):
            self.assertEqual(registry(kind)["writes"][form], [], form)
        writes = registry("qargi-capability-transition")["writes"]
        self.assertEqual({f: [w["target"] for w in t] for f, t in writes.items()},
                         {"capability need TEXT --json": ["audit-log", "capability-record", "noticed-events"],
                          "capability interpret CAP --json": ["capability-record"],
                          "capability interpret CAP --json --online": ["audit-log", "capability-record", "research-cache"],
                          "capability decide CAP --json": ["audit-log", "capability-record"],
                          "capability close CAP --json": ["audit-log", "capability-record"],
                          "capability supersede CAP --json": ["audit-log", "capability-record"]})



class CommandLine(Tmp):
    def test_check_of_the_directory(self):
        rc, out, err = run("check")
        self.assertEqual((rc, err), (0, ""), err)
        self.assertTrue(out.startswith("ok: %d registry files" % len(FIRST_KINDS + DRAFT_KINDS + CAPABILITY_KINDS + VERB_KINDS + MEDIA_KINDS + ARTIFACT_KINDS + RENDER_KINDS + MANAGED_KINDS + HISTORY_KINDS + REPORT_KINDS)), out)

    def test_check_file_and_stdin(self):
        p = os.path.join(KINDS, "qargi-handoff.json")
        self.assertEqual(run("check", p), (0, "", ""))
        with open(p, "rb") as f:
            self.assertEqual(run("check", "-", stdin=f.read()), (0, "", ""))

    def test_check_names_each_finding_on_its_own_line_of_stderr(self):
        r = registry("qargi-marshal-check")
        r["status"], r["stream"] = "released", "file"
        p = self.put("bad.json", r)
        rc, out, err = run("check", p)
        self.assertEqual((rc, out), (1, ""))
        self.assertEqual(sorted(ln.split(": ")[1].split(" ")[0] for ln in err.splitlines()), ["status-value", "stream-value"])
        for ln in err.splitlines():
            self.assertTrue(ln.startswith(p + ": "), ln)
        rc, out, err = run("check", "-", stdin=dump(r).encode())
        self.assertEqual(rc, 1)
        self.assertTrue(all(ln.startswith("-: ") for ln in err.splitlines()), err)

    def test_check_stdin_finds_a_float_a_constant_and_a_duplicate(self):
        for text, rule in (('{"registry": 1.0}', "integer-float"), ('{"registry": NaN}', "non-finite"), ('{"registry": 1, "registry": 1}', "duplicate-key"),
                           ('{"registry": 1', "truncated"), ("", "truncated")):
            rc, out, err = run("check", "-", stdin=text.encode())
            self.assertEqual(rc, 1, text)
            self.assertIn(" %s " % rule, err, text)
            self.assertNotIn("Traceback", err)

    def test_validate_on_stdin_for_each_kind(self):
        for kind in FIRST_KINDS:
            self.assertEqual(run("validate", kind, "-", stdin=dump(VALID[kind]()).encode()), (0, "", ""), kind)
            doc, rule = INVALID[kind]
            rc, out, err = run("validate", kind, "-", stdin=dump(doc).encode())
            self.assertEqual((rc, out), (1, ""), kind)
            self.assertEqual(len(err.splitlines()), 1, err)
            self.assertTrue(err.startswith("-: %s " % rule), err)

    def test_validate_on_a_file(self):
        p = self.put("doc.json", status_doc())
        self.assertEqual(run("validate", "qargi-marshal-status", p), (0, "", ""))
        q = self.put("bad.json", status_doc(project=None))
        rc, out, err = run("validate", "qargi-marshal-status", q)
        self.assertEqual(rc, 1)
        self.assertEqual(err, "%s: null-not-allowed $.project: null where string is declared\n" % q)

    def test_validate_stdin_finds_a_float_a_constant_a_duplicate_and_two_documents(self):
        good = dump(refusal_doc())
        cases = (("integer-float", good.replace('"exit": 1', '"exit": 1.0')), ("non-finite", good.replace('"exit": 1', '"exit": Infinity')),
                 ("duplicate-key", good.replace('"exit": 1,', '"exit": 1, "exit": 1,')), ("two-documents", good + "\n" + good),
                 ("schema-float", good.replace('"schema": 1', '"schema": 1.0')))
        for rule, text in cases:
            rc, out, err = run("validate", "qargi-refusal", "-", stdin=text.encode())
            self.assertEqual((rc, out), (1, ""), rule)
            self.assertIn(": %s " % rule, err, "%s: %s" % (rule, err))

    def test_a_line_of_a_refusal_is_a_document_without_its_prefix(self):
        line = 'qargi-refusal/1 ' + dump(refusal_doc())
        rc, _, err = run("validate", "qargi-refusal", "-", stdin=line.split(" ", 1)[1].encode())
        self.assertEqual(rc, 0, err)
        rc, _, err = run("validate", "qargi-refusal", "-", stdin=line.encode())
        self.assertEqual(rc, 1)
        self.assertIn(" invalid-json ", err)

    def test_usage_is_exit_2(self):
        for args in ((), ("bogus",), ("check", "a", "b"), ("validate",), ("validate", "qargi-refusal"), ("validate", "qargi-refusal", "a", "b")):
            rc, out, err = run(*args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertIn("usage:", err)

    def test_an_unknown_kind_names_the_kinds(self):
        rc, out, err = run("validate", "qargi-nothing", "-", stdin=b"{}")
        self.assertEqual((rc, out), (2, ""))
        for kind in FIRST_KINDS:
            self.assertIn(kind, err)
        rc, out, err = run("validate", "../kinds/qargi-refusal", "-", stdin=b"{}")
        self.assertEqual(rc, 2)

    def test_an_unreadable_input_is_exit_2(self):
        for args in (("check", os.path.join(self.dir, "none.json")), ("validate", "qargi-refusal", os.path.join(self.dir, "none.json"))):
            rc, out, err = run(*args)
            self.assertEqual((rc, out), (2, ""), args)
            self.assertIn("cannot read", err)
            self.assertNotIn("Traceback", err)

    def test_a_document_that_is_not_utf8_is_invalid_not_a_crash(self):
        rc, out, err = run("validate", "qargi-refusal", "-", stdin=b'{"a": "\xff"}')
        self.assertEqual(rc, 1)
        self.assertIn(" invalid-json ", err)

    def test_findings_are_capped(self):
        doc = status_doc(features=[feature_row(ttl_minutes="x") for _ in range(J.MAX_FINDINGS + 20)])
        rc, out, err = run("validate", "qargi-marshal-status", "-", stdin=dump(doc).encode())
        self.assertEqual(rc, 1)
        lines = err.splitlines()
        self.assertEqual(len(lines), J.MAX_FINDINGS + 1)
        self.assertIn("and 20 more findings", lines[-1])

    def test_the_module_runs_as_a_script_under_python_dash_i(self):
        p = subprocess.run([sys.executable, "-B", "-I", os.path.join(LIB, "jsonkind.py"), "check"], capture_output=True, cwd=self.dir)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()

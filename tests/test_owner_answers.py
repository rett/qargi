#!/usr/bin/env python3
"""The owner answers (lib/gated_answers.py OWNER_ANSWERS): owner.principal, owner.application, owner.grant_application, owner.signing,
release.tag_sign, grants.enabled and grants.epoch.

  form       project validate: a literal principal (the grammar of lib/owner_sig.py), two ssh: applications that differ, owner.signing request or
             absent (no other value), a boolean
             release.tag_sign that needs the principal and the release application, grants {enabled, epoch} with enabled needing the principal
             and the grant application; unknown keys and owner.signers (its place is fixed) are refused
  policy     the effective value is compared: an absent answer counts as its default, a holder that is not an object never equals a valid one
  set        a set of a leaf, of the object that holds it (owner, grants, release) that changes what an owner answer means takes a plan token and
             the owner's words, also when nothing was stored and when it turns release.tag_sign off; the token covers the value; a member run is
             refused; a set that changes nothing of them is plain; the audit line keeps the words
  unset      the same for a removal of a leaf or of its object; a removal that changes nothing of them is plain
  whole      init, init --force and attach --force store no file whose owner answers mean something else than the stored ones
  store      the dedicated store of lib/gated_answers.py never takes an owner answer
Offline; a scratch configuration; no key, no agent, no signers file. Run: python3 tests/test_owner_answers.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, re, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
import gated_answers as G  # noqa: E402
import release_sign  # noqa: E402

QARGI = os.path.join(ROOT, "bin", "qargi")
OWNER = {"principal": "owner@example.org", "application": "ssh:example-owner", "grant_application": "ssh:example-grant"}
TOKEN_RE = re.compile(r"^plan token: ([0-9a-f]{12})", re.M)


def problems(doc):
    """The owner and release problems of the answers DOC, as project validate collects them."""
    return G.owner_problems(doc) + release_sign.problems(doc.get("release"))


class Form(unittest.TestCase):
    def ok(self, doc):
        self.assertEqual(problems(doc), [], doc)

    def bad(self, doc, *words):
        found = problems(doc)
        self.assertTrue(found, "accepted: %r" % doc)
        for w in words:
            self.assertTrue(any(w in p for p in found), "%r not in %r" % (w, found))

    def test_the_full_set_and_none_at_all_are_valid(self):
        self.ok({})
        self.ok({"owner": dict(OWNER), "release": {"tag_sign": True}, "grants": {"enabled": True, "epoch": 3}})
        self.ok({"owner": {"principal": "o"}, "release": {"tag_sign": False}, "grants": {"enabled": False, "epoch": 0}})

    def test_the_principal_is_a_literal_principal(self):
        for p in ("owner@example.org", "a", "a.b+c_d-e@f"):
            self.ok({"owner": {"principal": p}})
        for p in ("", "*", "own*", "a,b", "!a", "a b", "-a", 3, None, "x" * 129):
            self.bad({"owner": {"principal": p}}, "owner.principal")

    def test_the_applications_start_with_ssh_and_differ(self):
        self.ok({"owner": {"application": "ssh:example-owner", "grant_application": "ssh:example-grant"}})
        for v in ("example-owner", "ssh:", "ssh:a b", "ssh:" + "x" * 61, "ssh:é", 5, None):
            self.bad({"owner": {"application": v}}, "owner.application")
            self.bad({"owner": {"grant_application": v}}, "owner.grant_application")
        self.ok({"owner": {"application": "ssh:" + "x" * 60}})
        self.bad({"owner": {"application": "ssh:same", "grant_application": "ssh:same"}}, "not the same as owner.application")

    def test_signing_is_request_or_absent(self):
        self.ok({"owner": {"signing": "request"}})
        self.ok({"owner": dict(OWNER, signing="request"), "release": {"tag_sign": True}})
        for v in ("", "key", "Request", "request ", "off", "host", True, False, 1, None, [], ["request"], {}):
            self.bad({"owner": {"signing": v}}, "owner.signing: request, or absent")

    def test_unknown_keys_and_the_signers_path_are_refused(self):
        self.bad({"owner": {"signers": "/home/x/owner_signers"}}, "owner.signers: not an answer", "/etc/qargi/owner_signers")
        self.bad({"owner": {"key": "x"}}, "owner.key: unknown key")
        self.bad({"owner": "owner@example.org"}, "owner: an object")
        self.bad({"grants": {"caps": {}}}, "grants.caps: unknown key")
        self.bad({"grants": True}, "grants: an object")

    def test_tag_sign_is_a_boolean_that_needs_the_principal_and_the_release_application(self):
        for v in ("true", 1, None, [], {}):
            self.bad({"release": {"tag_sign": v}}, "release.tag_sign: true or false")
        self.bad({"release": {"tag_sign": True}}, "needs owner.principal", "needs owner.application")
        self.bad({"owner": {"principal": "o", "grant_application": "ssh:g"}, "release": {"tag_sign": True}}, "release.tag_sign: true needs owner.application")
        self.ok({"owner": {"principal": "o", "application": "ssh:o"}, "release": {"tag_sign": True}})

    def test_grants_enabled_and_epoch(self):
        for v in ("yes", 1, None):
            self.bad({"grants": {"enabled": v}}, "grants.enabled")
        for v in (-1, 1.5, True, "1", None, G.EPOCH_MAX + 1):
            self.bad({"grants": {"epoch": v}}, "grants.epoch")
        self.ok({"grants": {"epoch": G.EPOCH_MAX}})
        self.bad({"grants": {"enabled": True}}, "grants.enabled: true needs owner.principal", "needs owner.grant_application")
        self.bad({"owner": {"principal": "o", "application": "ssh:o"}, "grants": {"enabled": True}}, "needs owner.grant_application")
        self.ok({"owner": {"principal": "o", "grant_application": "ssh:g"}, "grants": {"enabled": True}})


class Policy(unittest.TestCase):
    def test_an_absent_answer_counts_as_its_default(self):
        self.assertEqual(G.owner_changed({}, {}), [])
        self.assertEqual(G.owner_changed({"release": {"tag_sign": False}, "grants": {"enabled": False, "epoch": 0}, "owner": {}}, None), [])
        self.assertEqual(G.owner_changed({"release": {"assets": ["a"]}}, {"release": {"tag_sign": False}}), [])

    def test_every_change_of_meaning_is_named(self):
        stored = {"owner": dict(OWNER), "release": {"tag_sign": True}, "grants": {"enabled": True, "epoch": 2}}
        self.assertEqual(G.owner_changed(stored, stored), [])
        self.assertEqual(G.owner_changed({}, stored), sorted(set(G.OWNER_ANSWERS) - {"owner.signing"}))      # the stored answers have no owner.signing
        self.assertEqual(G.owner_changed(dict(stored, release={}), stored), ["release.tag_sign"])
        self.assertEqual(G.owner_changed(dict(stored, release={"tag_sign": False}), stored), ["release.tag_sign"])
        self.assertEqual(G.owner_changed(dict(stored, grants={"enabled": True, "epoch": 3}), stored), ["grants.epoch"])
        self.assertEqual(G.owner_changed(dict(stored, owner=dict(OWNER, principal="other")), stored), ["owner.principal"])

    def test_signing_is_a_change_set_changed_or_removed(self):
        off, on = {"owner": dict(OWNER)}, {"owner": dict(OWNER, signing="request")}
        self.assertEqual(G.owner_changed(on, off), ["owner.signing"])
        self.assertEqual(G.owner_changed(off, on), ["owner.signing"])
        self.assertEqual(G.owner_changed(on, on), [])
        self.assertEqual(G.owner_changed({"owner": {"signing": "request"}}, {}), ["owner.signing"])
        self.assertEqual(G.owner_changed({}, {"owner": {"signing": "request"}}), ["owner.signing"])
        self.assertEqual(G.owner_changed({"owner": {"signing": None}}, {}), [])      # not a valid answer, but it means what absent means: validate refuses it
        self.assertIsNone(G.owner_policy({})["owner.signing"])
        self.assertEqual(G.owner_policy(on)["owner.signing"], "request")

    def test_a_holder_that_is_not_an_object_never_equals(self):
        self.assertIn("release", G.owner_changed({"release": "x"}, {}))
        self.assertIn("owner", G.owner_changed({"owner": []}, {"owner": {}}))

    def test_the_command_reads_a_missing_or_empty_stored_file_as_nothing_stored(self):
        d = tempfile.mkdtemp()
        new = os.path.join(d, "n.json")
        with open(new, "w") as f:
            json.dump({"release": {"tag_sign": True}}, f)
        empty = os.path.join(d, "e.json")
        open(empty, "w").close()
        for stored in ([os.path.join(d, "missing.json")], ["/dev/null"], [empty], []):
            r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "gated_answers.py"), "owner-changed", new] + stored, capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (0, "release.tag_sign\n"), (stored, r.stderr))
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "gated_answers.py"), "owner-changed", os.path.join(d, "missing.json")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        r = subprocess.run([sys.executable, "-I", os.path.join(LIB, "gated_answers.py"), "owner-policy", new], capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)["release.tag_sign"], True)


class Verbs(unittest.TestCase):
    """qargi project set, unset and init on a scratch configuration, run from a directory outside any run (the member check reads it)."""

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.env = dict(os.environ, QARGI_CONF=os.path.join(self.t, "c"), QARGI_STATE=os.path.join(self.t, "s"), HOME=os.path.join(self.t, "h"))
        os.makedirs(self.env["HOME"])
        tpl = self.q("project", "template", "demo")
        self.assertEqual(tpl.returncode, 0, tpl.stderr)
        doc = json.loads(tpl.stdout)
        doc["repo"]["url"] = "https://github.com/example/demo"
        self.write(os.path.join(self.t, "a.json"), doc)
        r = self.q("project", "init", "demo", "--answers", os.path.join(self.t, "a.json"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.stored_path = os.path.join(self.t, "c", "projects", "demo.json")

    def q(self, *args, env=None):
        return subprocess.run([QARGI] + list(args), cwd=self.t, env=env or self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)

    @staticmethod
    def write(path, doc):
        with open(path, "w") as f:
            json.dump(doc, f, indent=2)

    def stored(self):
        with open(self.stored_path) as f:
            return json.load(f)

    def raw(self):
        with open(self.stored_path, "rb") as f:
            return f.read()

    def put(self, **answers):
        """Store ANSWERS (top-level keys) directly, as the owner's earlier approved sets would have."""
        doc = self.stored()
        doc.update(answers)
        self.write(self.stored_path, doc)

    def token(self, r):
        m = TOKEN_RE.search(r.stdout)
        self.assertTrue(m, "no plan token in %r / %r" % (r.stdout, r.stderr))
        return m.group(1)

    def refused(self, verb, *args):
        """The change is refused with the code and a token, and nothing is stored; returns the token."""
        before = self.raw()
        r = self.q("project", verb, "demo", *args)
        self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
        self.assertIn("owner-answer-unapproved", r.stderr)
        self.assertEqual(self.raw(), before)
        return self.token(r)

    def approved(self, verb, *args):
        t = self.refused(verb, *args)
        r = self.q("project", verb, "demo", *args, "--plan", t, "--approved", "the owner agreed")
        self.assertEqual(r.returncode, 0, (args, r.stdout, r.stderr))
        with open(os.path.join(self.t, "s", "audit.log")) as f:
            last = json.loads(f.read().splitlines()[-1])
        self.assertEqual((last["verb"], last["approved"]), ("project:" + verb, "the owner agreed"))
        return r

    def test_a_first_set_of_each_leaf_takes_a_token_and_the_words(self):
        for path, value in (("owner.principal", "owner@example.org"), ("owner.application", "ssh:example-owner"),
                            ("owner.grant_application", "ssh:example-grant"), ("grants.epoch", "1")):
            self.approved("set", path, value)
            self.assertEqual(G._get(self.stored(), path)[1], json.loads(value) if path == "grants.epoch" else value)
        self.approved("set", "release.tag_sign", "true")
        self.approved("set", "grants.enabled", "true")
        self.assertEqual(G.owner_policy(self.stored()), {"owner.principal": "owner@example.org", "owner.application": "ssh:example-owner",
                                                         "owner.grant_application": "ssh:example-grant", "owner.signing": None,
                                                         "release.tag_sign": True, "grants.enabled": True, "grants.epoch": 1})
        self.approved("set", "owner.signing", "request")
        self.assertEqual(G.owner_policy(self.stored())["owner.signing"], "request")

    def test_signing_takes_a_token_and_the_words_to_set_change_and_unset(self):
        self.put(owner=dict(OWNER))
        self.approved("set", "owner.signing", "request")
        self.assertEqual(self.stored()["owner"]["signing"], "request")
        r = self.q("project", "set", "demo", "owner.signing", "request")        # the same value again: nothing changes, plain
        self.assertEqual(r.returncode, 0, r.stderr)
        self.refused("set", "owner", json.dumps(OWNER))                         # the parent object without it turns it off
        self.refused("unset", "owner.signing")
        self.refused("unset", "owner")
        self.approved("unset", "owner.signing")
        self.assertNotIn("signing", self.stored()["owner"])
        r = self.q("project", "unset", "demo", "owner.signing")                 # absent already: nothing to remove, no token
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("nothing to remove", r.stderr)
        self.assertNotIn("plan token", r.stdout)
        self.approved("set", "owner", json.dumps(dict(OWNER, signing="request")))
        self.assertEqual(self.stored()["owner"]["signing"], "request")

    def test_signing_takes_only_request_and_a_member_run_cannot_set_it(self):
        self.put(owner=dict(OWNER))
        before = self.raw()
        for v in ("key", "true", "null", "1", '"Request"'):
            r = self.q("project", "set", "demo", "owner.signing", v)
            self.assertEqual(r.returncode, 1, (v, r.stderr))
            self.assertNotIn("plan token", r.stdout)
            self.assertIn("owner.signing: request, or absent", r.stderr)
        self.assertEqual(self.raw(), before)
        t = self.refused("set", "owner.signing", "request")
        member = dict(self.env, QARGI_MEMBER_RUN="1")
        r = self.q("project", "set", "demo", "owner.signing", "request", "--plan", t, "--approved", "the owner agreed", env=member)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("not available in a member run", r.stderr)
        self.assertEqual(self.raw(), before)
        self.put(owner=dict(OWNER, signing="request"))
        before = self.raw()
        r = self.q("project", "unset", "demo", "owner.signing", env=member)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(self.raw(), before)

    def test_the_token_needs_the_words_and_covers_one_value(self):
        t = self.refused("set", "owner.principal", "owner@example.org")
        before = self.raw()
        r = self.q("project", "set", "demo", "owner.principal", "owner@example.org", "--plan", t)
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not cover this change", r.stderr)
        r = self.q("project", "set", "demo", "owner.principal", "other@example.org", "--plan", t, "--approved", "the owner agreed")
        self.assertEqual(r.returncode, 1)
        r = self.q("project", "set", "demo", "owner.principal", "owner@example.org", "--plan", "000000000000", "--approved", "the owner agreed")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.raw(), before)

    def test_a_member_run_is_refused_with_a_token_and_words_too(self):
        t = self.refused("set", "owner.principal", "owner@example.org")
        member = dict(self.env, QARGI_MEMBER_RUN="1")
        before = self.raw()
        for args in (("set", "demo", "owner.principal", "owner@example.org"), ("set", "demo", "grants", '{"epoch": 1}')):
            r = self.q("project", *args, "--plan", t, "--approved", "the owner agreed", env=member)
            self.assertEqual(r.returncode, 2, (args, r.stderr))
            self.assertIn("not available in a member run", r.stderr)
        self.put(owner=dict(OWNER))
        before = self.raw()
        r = self.q("project", "set", "demo", "release.tag_sign", "true", env=member)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("not available in a member run", r.stderr)
        self.assertEqual(self.raw(), before)

    def test_a_set_that_changes_no_meaning_is_plain(self):
        self.put(owner=dict(OWNER), release={"tag_sign": True}, grants={"epoch": 2})
        for path, value in (("owner.principal", OWNER["principal"]), ("release.tag_sign", "true"), ("grants.epoch", "2"),
                            ("grants.enabled", "false"), ("release.assets", '["dist/a.tar.gz"]'),
                            ("release", '{"tag_sign": true, "assets": ["dist/b.tar.gz"]}'), ("owner", json.dumps(OWNER))):
            r = self.q("project", "set", "demo", path, value)
            self.assertEqual(r.returncode, 0, (path, r.stderr))
        self.assertEqual(self.stored()["release"], {"tag_sign": True, "assets": ["dist/b.tar.gz"]})

    def test_turning_tag_sign_off_and_a_parent_object_that_drops_it_take_a_token(self):
        self.put(owner=dict(OWNER), release={"tag_sign": True, "assets": ["a"]}, grants={"enabled": True, "epoch": 4})
        self.refused("set", "release.tag_sign", "false")
        self.refused("set", "release", '{"assets": ["a"]}')
        self.refused("set", "grants", '{"epoch": 4}')
        self.refused("set", "grants", '{"enabled": true, "epoch": 5}')
        self.refused("set", "owner", json.dumps(dict(OWNER, application="ssh:other")))
        self.approved("set", "release", '{"assets": ["a"]}')
        self.assertNotIn("tag_sign", self.stored()["release"])

    def test_an_invalid_value_is_refused_before_any_token(self):
        before = self.raw()
        for path, value in (("owner.principal", "own*"), ("owner.application", "example"), ("release.tag_sign", "true"),
                            ("grants.epoch", "-1"), ("owner.signers", "/srv/owner_signers")):
            r = self.q("project", "set", "demo", path, value)
            self.assertEqual(r.returncode, 1, (path, r.stderr))
            self.assertNotIn("plan token", r.stdout)
            self.assertIn("invalid", r.stderr)
        self.assertEqual(self.raw(), before)

    def test_unset_of_a_leaf_or_its_object_takes_a_token(self):
        self.put(owner=dict(OWNER), release={"tag_sign": True, "assets": ["a"]}, grants={"enabled": True, "epoch": 4})
        self.refused("unset", "release.tag_sign")
        self.refused("unset", "release")
        self.refused("unset", "grants.epoch")
        self.refused("unset", "grants")
        r = self.q("project", "unset", "demo", "owner.principal")      # tag_sign and grants need it: validate refuses first
        self.assertEqual(r.returncode, 1)
        self.assertIn("needs owner.principal", r.stderr)
        self.approved("unset", "release.tag_sign")
        self.assertEqual(self.stored()["release"], {"assets": ["a"]})
        r = self.q("project", "unset", "demo", "release.assets")       # no owner answer changes
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_unset_of_an_answer_that_means_its_default_is_plain(self):
        self.put(release={"tag_sign": False}, grants={"epoch": 0, "enabled": False})
        for path in ("release.tag_sign", "grants.epoch", "grants"):
            r = self.q("project", "unset", "demo", path)
            self.assertEqual(r.returncode, 0, (path, r.stderr))

    def test_plan_and_approved_stay_a_usage_error_on_other_answers(self):
        for verb, args in (("set", ("budget_cents", "5")), ("unset", ("backlog",))):
            r = self.q("project", verb, "demo", *args, "--plan", "000000000000", "--approved", "x")
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertIn("owner.*, grants.* and release.tag_sign", r.stderr)

    def test_a_whole_file_holds_the_owner_answers_as_stored(self):
        self.put(owner=dict(OWNER), release={"tag_sign": True}, grants={"epoch": 1})
        base = self.stored()
        f = os.path.join(self.t, "r.json")
        for change in (lambda d: d["release"].update(tag_sign=False), lambda d: d.pop("release"), lambda d: d.pop("grants"),
                       lambda d: d["owner"].update(signing="request"),
                       lambda d: d["grants"].update(epoch=2), lambda d: d["owner"].update(principal="other@example.org"),
                       lambda d: d["owner"].update(grant_application="ssh:example-other")):
            doc = json.loads(json.dumps(base))
            change(doc)
            self.write(f, doc)
            before = self.raw()
            r = self.q("project", "init", "demo", "--answers", f, "--force")
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("owner-answer-unapproved", r.stderr)
            self.assertIn("qargi project set|unset demo PATH", r.stderr)
            self.assertEqual(self.raw(), before)
        doc = json.loads(json.dumps(base))
        doc["budget_cents"] = 321
        doc["grants"]["enabled"] = False      # its default: the same meaning
        self.write(f, doc)
        r = self.q("project", "init", "demo", "--answers", f, "--force")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.stored()["budget_cents"], 321)

    def test_a_new_project_cannot_bring_owner_answers(self):
        doc = self.stored()
        doc.pop("id", None)
        doc["project"] = "fresh"
        f = os.path.join(self.t, "fresh.json")
        for extra in ({"grants": {"epoch": 1}}, {"owner": {"principal": "owner@example.org"}}):
            self.write(f, dict(doc, **extra))
            r = self.q("project", "init", "fresh", "--answers", f)
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("owner-answer-unapproved", r.stderr)
            self.assertFalse(os.path.exists(os.path.join(self.t, "c", "projects", "fresh.json")))
        self.write(f, dict(doc, release={"tag_sign": False}))
        r = self.q("project", "init", "fresh", "--answers", f)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_attach_force_keeps_the_stored_owner_answers(self):
        repo = os.path.join(self.t, "repo")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.net"]
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        with open(os.path.join(repo, "README"), "w") as f:
            f.write("x\n")
        subprocess.run(git + ["-C", repo, "add", "-A"], check=True)
        subprocess.run(git + ["-C", repo, "commit", "-q", "-m", "one"], check=True)
        args = ("project", "attach", repo, "--name", "afp", "--url", "https://github.com/example/afp")
        r = self.q(*args)
        r = self.q(*args, "--plan", self.token(r), "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)
        afp = os.path.join(self.t, "c", "projects", "afp.json")
        with open(afp) as f:
            doc = json.load(f)
        doc.update(owner=dict(OWNER), release={"tag_sign": True}, grants={"epoch": 7})
        self.write(afp, doc)
        r = self.q(*args, "--force")
        r = self.q(*args, "--force", "--plan", self.token(r), "--approved", "go")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(afp) as f:
            after = json.load(f)
        self.assertEqual(G.owner_policy(after), G.owner_policy(doc))


class Store(unittest.TestCase):
    def test_the_dedicated_store_never_takes_an_owner_answer(self):
        for path in list(G.OWNER_ANSWERS) + ["owner", "grants", "release"]:
            with self.assertRaises(G.Refused):
                G.check_path(path)


if __name__ == "__main__":
    unittest.main(verbosity=1)

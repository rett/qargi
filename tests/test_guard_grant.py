#!/usr/bin/env python3
"""qargi __guard and the owner's signing and the grants: what a member is refused so that it neither signs a release tag or a release file, nor issues, uses or
reads a grant. Offline; nothing here touches a key, an agent or a device (the commands and paths the guard judges are text, and the fixtures make their own
directories). The guard is a barrier against mistakes, as the design says (section 2), not an authentication boundary: the device is.

  release       `qargi release sign-tag` and `qargi release sign` (also through lib/release_sign.py, the script behind both) are refused, with their `--key`,
                `--request` and `--signature FILE`; the other release verbs stay what they were
  grant verbs   every `qargi grant` verb but list and show (key init, draft, issue, sub, revoke, review, uses, export, import, and one added later), in every spelling
                the skill verbs are found in, through lib/grant.sh, and the library scripts of the grants by name; the verifier (lib/grant.py verify) only reads
  --grant       the option that uses a grant in place of the owner's words, with a value, abbreviated, in any verb; not --graph, not a word that is text
  grantee keys  credentials/grantee_* (the key `qargi grant key init` makes) and grants/keys of the state: no read by any construct the signing key is
                protected from; the other credentials stay readable; grants/ of the state is written by the lead alone
Run: python3 tests/test_guard_grant.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
# hermetic: allow-file tmp,lock (the commands and paths the guard judges are text; the fixtures make their own directories)
import os, unittest

import test_guard as TG

LIBDIR = TG.LIBDIR
FORMS = ("qargi %s", "/opt/q/bin/qargi %s", "sudo qargi %s", "cd src && qargi %s", "echo ok; qargi %s", "bash -c 'qargi %s'", "sh -c \"cd /x && qargi %s\"",
         "eval 'qargi %s'", "echo $(qargi %s)", "echo `qargi %s`", "timeout 5 qargi %s", "env FOO=1 qargi %s", "(qargi %s)", "bash -lc 'qargi %s'", "nohup qargi %s",
         "true && qargi %s", "qargi %s 2>&1 | cat", "xargs qargi %s")


class GrantGuard(TG.HookCase):
    """The grants and the owner's signing, held against a member of either class."""
    setUp_skills, tearDown, call_skills = TG.Skills.setUp, TG.Skills.tearDown, TG.Skills.call
    CLASSES = ((), ("--class", "read-only"))

    def setUp(self):
        self.setUp_skills()
        self.state = os.path.join(self.t, "state")
        self.grants, self.keys = os.path.join(self.state, "grants"), os.path.join(self.state, "grants", "keys")
        self.cred = os.path.join(self.conf, "credentials")
        os.makedirs(self.keys)
        os.makedirs(self.cred)
        os.makedirs(os.path.join(self.clone, "src"), exist_ok=True)
        for p in ("grants/keys/lead-a", "grants/keys/lead-a.pub", "grants/ledger.jsonl", "grants/G1.json"):
            with open(os.path.join(self.state, p), "w") as f:
                f.write("x\n")
        for n in ("grantee_lead-a_ed25519", "grantee_lead-a_ed25519.pub", "marshal_ed25519", "tok", "grantee-notes", "grantees"):
            with open(os.path.join(self.cred, n), "w") as f:
                f.write("x\n")
        self.gkey = os.path.join(self.cred, "grantee_lead-a_ed25519")
        os.symlink(self.cred, os.path.join(self.clone, "to-creds"))
        os.symlink(self.gkey, os.path.join(self.clone, "to-gkey"))
        os.symlink(self.keys, os.path.join(self.clone, "to-keys"))
        os.symlink(self.grants, os.path.join(self.clone, "to-grants"))

    def call(self, cls, tool, inp):
        return self.call_skills(tool, inp, None, QARGI_STATE=self.state) if not cls else self.read_only(tool, inp)

    def read_only(self, tool, inp):
        e = {k: v for k, v in os.environ.items() if k not in ("QARGI_CONF", "QARGI_STATE", "QARGI_HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "HOME")}
        e.update({"HOME": self.home, "QARGI_CONF": self.conf, "QARGI_STATE": self.state})
        return self.hook(["--class", "read-only"], {"tool_name": tool, "tool_input": inp, "cwd": self.clone}, e)

    def refused(self, cmds, why):
        for cls in self.CLASSES:
            for c in cmds:
                r = self.call(cls, "Bash", {"command": c})
                self.assertEqual(r.returncode, 2, (cls, c, r.stderr))
                self.assertIn("qargi guard:", r.stderr, (cls, c))
                self.assertIn(why, r.stderr, (cls, c))

    def allowed(self, cmds):
        for cls in self.CLASSES:
            for c in cmds:
                r = self.call(cls, "Bash", {"command": c})
                self.assertEqual(r.returncode, 0, (cls, c, r.stderr))

    # --- the release verbs that sign

    def test_release_sign_tag_is_refused_in_every_spelling(self):
        for args in ("release sign-tag 0.4.0", "release sign-tag 0.4.0 --key ~/.ssh/id_x_sk", "release sign-tag 0.4.1 --hotfix --key /k", "release --project p sign-tag 1.0.0",
                     "release sign-tag", "release sign-tag 0.4.0 --asked x"):
            self.refused([f % args for f in FORMS], "qargi release sign-tag")
        self.refused(["bash lib/release.sh release sign-tag 0.4.0", "./lib/release.sh sign-tag 0.4.0", "bash lib/release.sh sign-tag 0.4.0 --key k",
                      "python3 -I %s/release_sign.py sign-tag --repo r --version 0.4.0" % LIBDIR, "./lib/release_sign.py sign-tag --repo r"], "")

    def test_release_sign_stays_refused_and_names_itself(self):
        for args in ("release sign", "release sign 0.4.0 --key k", "release sign --project p"):
            self.refused([f % args for f in FORMS], "qargi release sign signs the release files")

    def test_a_request_and_a_signature_are_refused_like_the_signing_itself(self):
        """The owner signs on their own machine from a request: `--request` writes it and `--signature FILE` takes the answer in. Neither holds a secret, but a member
        runs neither: the verb is refused whatever its options are, in every spelling, and the reason names the two options."""
        for args in ("release sign-tag 0.4.0 --request", "release sign-tag 0.4.0 --request --renew", "release sign-tag 0.4.0 --signature 0.4.0.tag.sig",
                     "release sign-tag 0.4.1 --hotfix --signature /x/p-0.4.1.tag.sig", "release --project p sign-tag 1.0.0 --request"):
            self.refused([f % args for f in FORMS], "qargi release sign-tag signs the release tag")
            self.refused([f % args for f in FORMS], "--request")
        for args in ("release sign 0.4.0 --request", "release sign 0.4.0 --signature p-0.4.0.SHA256SUMS.sig", "release sign --project p 0.4.0 --request"):
            self.refused([f % args for f in FORMS], "qargi release sign signs the release files")
            self.refused([f % args for f in FORMS], "--signature")
        self.refused(["bash lib/release.sh sign-tag 0.4.0 --request", "./lib/release.sh sign-tag 0.4.0 --signature s.sig", "bash lib/release.sh sign 0.4.0 --request",
                      "./lib/release.sh sign 0.4.0 --signature s.sig"], "")

    def test_the_scripts_behind_the_requests_are_refused_by_name(self):
        for sub in ("tag-request", "tag-accept", "list-request", "list-accept"):
            self.refused(["python3 -I %s/release_sign.py %s --repo r --version 0.4.0" % (LIBDIR, sub), "./lib/release_sign.py %s --repo r" % sub], "")

    def test_a_release_verb_held_in_a_variable_is_refused(self):
        self.refused(["qargi release $v 0.4.0", "v=sign-tag; qargi release $v 0.4.0", "qargi release $(echo sign-tag) 0.4.0", "qargi release `echo sign-tag` 0.4.0"], "qargi release")

    def test_the_other_release_verbs_are_not_made_refused_by_it(self):
        """They need a plan token and approval of their own; only the verbs that sign, publish and build are the lead's."""
        self.allowed(["qargi release finish 0.4.0", "qargi release status 0.4.0", "qargi release start 0.4.0", "qargi release cut --plan 0123456789ab",
                      "git tag -l sign-tag", "grep -n sign-tag lib/release.sh", "echo qargi release sign-tag 0.4.0", "cat docs/release-sign-tag.md"])

    # --- the grant verbs

    VERBS = ("key init --label lead-a", "key init", "key", "draft --out g.json", "issue g.json", "issue --draft g.json --key k", "sub g.json", "revoke G1", "review",
             "review --all", "uses", "uses G1", "export --out d", "export", "import g.json", "import --file g.json", "init", "ledger", "")

    def test_the_grant_verbs_are_the_lead_s(self):
        verbs = [v for v in self.VERBS if v]
        for v in verbs:
            self.refused([f % ("grant " + v) for f in FORMS[:14]], "qargi grant")
        self.refused(["qargi grant $v", "qargi grant $(echo issue) g.json", "qargi grant `echo issue` g.json", "v=issue; qargi grant $v g.json",
                      "xargs qargi grant", "echo issue | xargs qargi grant",
                      "qargi grant 2>/dev/null issue g.json", "qargi grant --project p issue g.json"], "qargi grant")
        self.refused(["echo issue | xargs -I{} qargi grant {}"], "qargi through xargs with a replacement string in the verb")
        self.refused(["qargi $a issue g.json", "a=grant; qargi $a issue g.json", "qargi $(echo grant) issue g.json"], "a verb that a variable or a substitution builds")

    def test_a_refused_grant_verb_has_a_reason_that_says_what_it_would_touch(self):
        for v in ("issue g.json", "key init --label x", "revoke G1", "sub g.json"):
            r = self.call((), "Bash", {"command": "qargi grant " + v})
            self.assertEqual(r.returncode, 2, v)
            self.assertIn("a member holds no grant", r.stderr, v)
            self.assertIn("credentials/grantee_*", r.stderr, v)

    def test_grant_list_and_show_only_read_and_stay_allowed(self):
        self.allowed(["qargi grant list", "qargi grant show G1", "qargi grant list --project p --json", "qargi grant show G1 --json", "cd src && qargi grant list",
                      "qargi grant list | head", "qargi grant", "qargi help grant"])
        self.refused(["echo G1 | xargs qargi grant show", "xargs qargi grant list"], "qargi grant")

    def test_the_grant_scripts_of_the_tool_are_refused_by_name_and_the_project_s_own_are_not(self):
        lib = LIBDIR
        self.refused(["bash %s/grant.sh issue g.json" % lib, "%s/grant.sh sub g.json" % lib, "sh %s/grant.sh key init --label x" % lib, "cd %s && bash grant.sh revoke G1" % lib,
                      "python3 -I %s/grant.py issue g.json" % lib, "python3 %s/grant.py sub g.json" % lib, "python3 -I %s/grant_ledger.py append x" % lib,
                      "python3 %s/grant_ledger.py" % lib, "python3 -I %s/grant_cond.py check g.json" % lib, "python3 %s/grant_cond.py" % lib,
                      "cd %s && python3 -I grant_ledger.py use G1" % lib, "env X=1 python3 %s/grant_ledger.py append G1" % lib, "bash -c 'python3 -I %s/grant_cond.py x'" % lib,
                      "python3 -I %s/grant.py $v g.json" % lib, "xargs python3 -I %s/grant.py" % lib], "qargi grant")
        self.allowed(["python3 -I %s/grant.py verify --grant G.json --trust t --now 2026-01-01T00:00:00Z" % lib, "python3 -I %s/grant.py verify G.json" % lib,
                      "python3 src/grant.py issue x", "bash src/grant.sh issue", "python3 grant_ledger.py", "cat %s/grant.py" % lib, "grep -n issue %s/grant.sh" % lib,
                      "python3 -m unittest tests/test_grant_record.py"])

    def test_the_man_of_a_grant_script_is_not_a_grant_verb(self):
        self.allowed(["man qargi", "grep -rn 'grant issue' docs", "git log --grep='grant issue'", "echo qargi grant issue", "cat docs/reference/grant-record.md"])

    # --- --grant

    def test_the_grant_option_is_refused_in_any_verb(self):
        for args in ("feature finish f --grant G1", "feature finish f --grant=G1", "packs apply p --grant G1", "local clean --orphans --grant G1", "agent refresh x --grant G1",
                     "canon apply --plan 0123456789ab --grant G1", "push --grant G1", "release finish 0.4.0 --plan 0123456789ab --grant G1", "marshal takeover --grant G1",
                     "feature finish f --gran G1", "feature finish f --gra G1", "feature finish f --gr G1", "feature finish f --grant", "feature finish --grant G1 f",
                     "--grant G1 feature finish f", "feature finish f --plan 0123456789ab --grant=G1 --approved go"):
            self.refused([f % args for f in FORMS[:14]], "--gr")
        for c in ("python3 -I %s/marshal_handoff.py --grant G1 --project p f" % LIBDIR, "bash lib/feature.sh feature finish f --grant G1", "./lib/release.sh finish 0.4.0 --grant G1"):
            self.refused([c], "--gr")

    def test_the_reason_of_the_grant_option_names_the_option_and_the_lack(self):
        r = self.call((), "Bash", {"command": "qargi feature finish f --grant G1"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("with --grant uses a grant", r.stderr)
        self.assertIn("a member holds no grant", r.stderr)

    def test_other_options_and_text_are_not_the_grant_option(self):
        self.allowed(["qargi doctor --graph x", "qargi feature status", "qargi feature list", "echo --grant", "grep -n -- --grant lib/guard.py",
                      "git log --grep=--grant", "qargi doctor --gradle", "qargi doctor --granted x", "qargi doctor --grantee x", "ls --group-directories-first"])

    # --- the keys of a grantee

    def key_refused(self, cmds):
        self.refused(cmds, "a grantee's key")

    def test_a_grantee_key_cannot_be_read_by_the_constructs_the_signing_key_is_protected_from(self):
        k, cred, out = self.gkey, self.cred, os.path.join(self.t, "run/out")
        self.key_refused(["cat %s" % k, "cat %s.pub" % k, "head -c 40 %s" % k, "tail %s" % k, "base64 %s" % k, "strings %s" % k, "grep -n . %s" % k, "xxd %s" % k,
                          "sed -n 1p %s" % k, "awk 1 %s" % k, "ssh-keygen -y -f %s" % k, "cp %s %s/k" % (k, out), "dd if=%s of=%s/k" % (k, out), "tar cf %s/k.tar %s" % (out, k),
                          "rsync %s %s/" % (k, out), "cat < %s" % k, "cat <%s" % k, "cat %s | base64" % k, "cat to-gkey", "cat to-creds/grantee_lead-a_ed25519",
                          "cat $QARGI_CONF/credentials/grantee_lead-a_ed25519", "cat ${QARGI_CONF}/credentials/grantee_lead-a_ed25519",
                          "cat %s/../credentials/grantee_lead-a_ed25519" % cred, "cat --file=%s" % k,
                          "cd %s && cat grantee_lead-a_ed25519" % cred, "cd %s; head grantee_lead-a_ed25519" % cred, "cd %s && cat grantee_*" % cred, "cd %s && cat g*" % cred,
                          "cat %s/grantee_*" % cred, "cat %s/g*" % cred, "cat %s/grantee_lead-a_ed2551?" % cred, "cat %s/grantee_lead-a_ed2551[0-9]" % cred,
                          "cat %s/grantee_{lead-a_ed25519,x}" % cred, "cat %s/*" % cred, "cat %s/cred*/grantee_lead-a_ed25519" % self.conf,
                          "bash -c 'cat %s'" % k, "sh -c \"cat %s\"" % k, "bash -lc 'cd %s && cat grantee_lead-a_ed25519'" % cred, "eval 'cat %s'" % k, "echo $(cat %s)" % k,
                          "echo `cat %s`" % k, "true && cat %s" % k, "sudo cat %s" % k, "env FOO=1 cat %s" % k, "timeout 5 cat %s" % k, "FOO=1 cat %s" % k, "(cat %s)" % k,
                          "python3 -c 'print(open(\"%s\").read())'" % k, "python3 -I -c \"import sys; sys.stdout.write(open('%s').read())\"" % k,
                          ])
        self.refused(["cat $X/grantee_x", "cat $(cmd)/grantee_x", "d=$(cmd); cat $d/grantee_x"], "credentials/grantee_*")

    def test_the_read_tools_are_refused_a_grantee_key_and_the_directory_that_holds_it(self):
        for cls in self.CLASSES:
            for tool, inp in (("Read", {"file_path": self.gkey}), ("Read", {"file_path": self.gkey + ".pub"}), ("Read", {"file_path": "to-gkey"}),
                              ("Read", {"file_path": "to-creds/grantee_lead-a_ed25519"}), ("Grep", {"pattern": "BEGIN", "path": self.gkey}),
                              ("Grep", {"pattern": "BEGIN", "path": self.cred}), ("Grep", {"pattern": "BEGIN", "path": "to-creds"}),
                              ("Read", {"file_path": os.path.join(self.keys, "lead-a")}), ("Read", {"file_path": "to-keys/lead-a.pub"}),
                              ("Grep", {"pattern": "BEGIN", "path": self.keys}), ("Grep", {"pattern": "BEGIN", "path": self.grants})):
                r = self.call(cls, tool, inp)
                self.assertEqual(r.returncode, 2, (cls, tool, inp, r.stderr))
                self.assertIn("qargi guard:", r.stderr, (cls, tool, inp))

    def test_the_other_credentials_and_look_alikes_stay_readable(self):
        c = self.cred
        self.allowed(["cat %s/tok" % c, "cat %s/grantee-notes" % c, "cat %s/grantees" % c, "ls %s" % c, "ls -l %s/grantee_lead-a_ed25519" % c, "stat %s" % self.gkey,
                      "test -f %s" % self.gkey, "ls %s" % self.keys, "ls to-keys", "cd %s" % c, "cat grantee_notes.md", "grep -n grantee_ lib/guard.py",
                      "echo grantee_lead-a_ed25519", "git log --grep=grantee_", "cat src/grantee_x"])
        for tool, inp in (("Read", {"file_path": os.path.join(c, "tok")}), ("Read", {"file_path": os.path.join(c, "grantee-notes")}),
                          ("Read", {"file_path": os.path.join(self.grants, "ledger.jsonl")}), ("Read", {"file_path": os.path.join(self.grants, "G1.json")})):
            for cls in self.CLASSES:
                r = self.call(cls, tool, inp)
                self.assertEqual(r.returncode, 0, (cls, tool, inp, r.stderr))

    def test_the_keys_below_grants_keys_of_the_state_cannot_be_read(self):
        k = self.keys
        self.refused(["cat %s/lead-a" % k, "cat %s/lead-a.pub" % k, "head %s/lead-a" % k, "base64 %s/lead-a" % k, "cat %s/*" % k, "cat %s/lead-*" % k,
                      "cp %s/lead-a %s/x" % (k, os.path.join(self.t, "run/out")), "cp -r %s %s/x" % (k, os.path.join(self.t, "run/out")), "tar cf x.tar %s" % k,
                      "cat to-keys/lead-a", "cat to-grants/keys/lead-a", "cd %s && cat lead-a" % k, "cd %s; cat *" % k, "cat < %s/lead-a" % k, "bash -c 'cat %s/lead-a'" % k,
                      "cat $QARGI_STATE/grants/keys/lead-a", "grep -r . %s" % k, "grep -r . %s" % self.grants, "grep -r . %s" % self.state, "cat %s/$X" % k,
                      "python3 -c 'print(open(\"%s/lead-a\").read())'" % k], "a grantee's key")

    def test_a_directory_of_the_state_that_holds_keys_is_a_source_the_recursive_readers_refuse_and_ls_cd_and_test_allow(self):
        self.allowed(["ls %s" % self.grants, "ls -l %s" % self.keys, "test -d %s" % self.keys, "cd %s" % self.keys, "stat %s/lead-a" % self.keys,
                      "cat %s/ledger.jsonl" % self.grants, "cat %s/G1.json" % self.grants, "head -3 %s/ledger.jsonl" % self.grants, "grep -n G1 %s/ledger.jsonl" % self.grants])

    # --- the writes

    def test_the_lead_alone_writes_in_grants_of_the_state(self):
        g, k = self.grants, self.keys
        self.refused(["echo x > %s/ledger.jsonl" % g, "echo x >> %s/ledger.jsonl" % g, "echo x > %s/G2.json" % g, "echo x > %s/new" % k, "cp x %s/G1.json" % g,
                      "rm %s/G1.json" % g, "rm -rf %s" % g, "mv %s/G1.json x" % g, "touch %s/G3.json" % g, "tee %s/ledger.jsonl < x" % g, "sed -i s/a/b/ %s/ledger.jsonl" % g,
                      "echo x > to-grants/G9.json", "ln -s x %s/G9.json" % g, "cp x %s/lead-b" % k, "dd of=%s/lead-b" % k, "truncate -s 0 %s/ledger.jsonl" % g,
                      "bash -c 'echo x > %s/G9.json'" % g], "protected location")
        for tool, key in (("Edit", "file_path"), ("Write", "file_path"), ("NotebookEdit", "notebook_path")):
            for p in (g + "/ledger.jsonl", g + "/G9.json", k + "/lead-b", "to-grants/G9.json", "to-keys/lead-b"):
                for cls in self.CLASSES:
                    r = self.call(cls, tool, {key: p})
                    self.assertEqual(r.returncode, 2, (cls, tool, p, r.stderr))
                    self.assertIn("qargi guard:", r.stderr, (cls, tool, p))

    def test_a_grantee_key_is_not_written_or_replaced_either(self):
        c = self.cred
        self.refused(["echo x > %s/grantee_new_ed25519" % c, "cp x %s/grantee_lead-a_ed25519" % c, "rm %s/grantee_lead-a_ed25519" % c, "mv %s/grantee_lead-a_ed25519 x" % c,
                      "echo x > to-creds/grantee_z"], "protected location")
        self.refused(["ssh-keygen -t ed25519 -N '' -f %s/grantee_mine_ed25519" % c], "")

    def test_what_a_member_may_write_stays_open(self):
        for c in ("echo x > src/grants.md", "mkdir -p src/grants/keys", "echo x > src/grants/keys/note", "echo x > src/grantee_note"):
            r = self.call((), "Bash", {"command": c})
            self.assertEqual(r.returncode, 0, (c, r.stderr))
        r = self.call(("--class",), "Bash", {"command": "echo x > %s/run/out/report.md" % self.t})
        self.assertEqual(r.returncode, 0, r.stderr)


class OwnerKeys(GrantGuard):
    """The owner's key files, which lie outside qargi's directories (design section 4, reads of owner key stubs): the file release.sign.key of a project's
    answers names (absolute, or ~/ in the home), the directory of the first sitting (~/owner-keys) and a handle file named qargi-owner-* wherever it lies."""

    def setUp(self):
        super().setUp()
        self.sitting = os.path.join(self.home, "owner-keys")
        self.sw, self.ab, self.other = os.path.join(self.home, "sw"), os.path.join(self.t, "abs"), os.path.join(self.t, "elsewhere")
        for d in (self.sitting, self.sw, self.ab, self.other, os.path.join(self.conf, "projects")):
            os.makedirs(d, exist_ok=True)
        for p in (os.path.join(self.sitting, n) for n in ("qargi-owner-1", "qargi-owner-1.pub", "owner_signers.new")):
            with open(p, "w") as f:
                f.write("x\n")
        for d, names in ((self.sw, ("owner_release", "owner_release.pub", "notes")), (self.ab, ("release_key", "other")),
                         (self.other, ("qargi-owner-2", "qargi-owner-2.pub", "readme"))):
            for n in names:
                with open(os.path.join(d, n), "w") as f:
                    f.write("x\n")
        for name, key in (("demo", "~/sw/owner_release"), ("abs", os.path.join(self.ab, "release_key"))):
            with open(os.path.join(self.conf, "projects", name + ".json"), "w") as f:
                f.write('{"project": "%s", "release": {"sign": {"key": "%s"}}}\n' % (name, key))
        with open(os.path.join(self.conf, "projects", "broken.json"), "w") as f:
            f.write("{not json\n")
        os.symlink(os.path.join(self.sw, "owner_release"), os.path.join(self.clone, "to-sw"))
        os.symlink(self.sitting, os.path.join(self.clone, "to-sitting"))
        self.swkey, self.abkey = os.path.join(self.sw, "owner_release"), os.path.join(self.ab, "release_key")
        self.stub, self.stub2 = os.path.join(self.sitting, "qargi-owner-1"), os.path.join(self.other, "qargi-owner-2")

    def owner_refused(self, cmds):
        self.refused(cmds, "an owner key file")

    def test_the_key_file_the_answers_name_cannot_be_read(self):
        k, a = self.swkey, self.abkey
        self.owner_refused(["cat %s" % k, "cat ~/sw/owner_release", "cat $HOME/sw/owner_release", "head -c 40 %s" % k, "base64 %s" % k, "xxd %s" % k,
                            "ssh-keygen -y -f %s" % k, "cp %s %s/k" % (k, os.path.join(self.t, "run/out")), "cat < %s" % k, "cat to-sw", "cat %s/owner_*" % self.sw,
                            "cat %s/own*" % self.sw, "cd %s && cat owner_release" % self.sw, "bash -c 'cat %s'" % k, "python3 -c 'print(open(\"%s\").read())'" % k,
                            "tar cf x.tar %s" % self.sw, "grep -r . %s" % self.sw, "cat %s" % a, "cat %s/*" % self.ab, "dd if=%s of=/dev/null" % a])

    def test_the_sitting_directory_and_a_handle_file_by_its_name_cannot_be_read(self):
        s, o = self.stub, self.stub2
        self.owner_refused(["cat %s" % s, "cat ~/owner-keys/qargi-owner-1", "cat ~/owner-keys/qargi-owner-1.pub", "cat ~/owner-keys/owner_signers.new",
                            "cat ~/owner-keys/*", "cat to-sitting/qargi-owner-1", "cd %s && cat qargi-owner-1" % self.sitting, "cp -r %s %s/x" % (self.sitting, self.t),
                            "grep -r . %s" % self.sitting, "grep -r . %s" % self.home, "tar cf x.tar %s" % self.home, "cat ~/owner-keys/$X",
                            "cat %s" % o, "cat %s/qargi-owner-*" % self.other, "cat %s/q*" % self.other, "cd %s; head qargi-owner-2" % self.other,
                            "grep -r . %s" % self.other, "tar cf x.tar %s" % self.other, "ssh-keygen -y -f %s" % o])

    def test_the_read_tools_are_refused_an_owner_key_file(self):
        for cls in self.CLASSES:
            for tool, inp in (("Read", {"file_path": self.swkey}), ("Read", {"file_path": "to-sw"}), ("Read", {"file_path": self.abkey}),
                              ("Read", {"file_path": self.stub}), ("Read", {"file_path": self.stub2}), ("Read", {"file_path": "to-sitting/qargi-owner-1.pub"}),
                              ("Grep", {"pattern": "BEGIN", "path": self.sitting}), ("Grep", {"pattern": "BEGIN", "path": self.other}),
                              ("Grep", {"pattern": "BEGIN", "path": self.swkey})):
                r = self.call(cls, tool, inp)
                self.assertEqual(r.returncode, 2, (cls, tool, inp, r.stderr))
                self.assertIn("an owner key file", r.stderr, (cls, tool, inp))

    def test_the_rest_stays_readable(self):
        # the public half of a handle file elsewhere, the other files beside a key, the name as text, a file named so that is not there, ls, stat and test
        self.allowed(["cat %s.pub" % self.stub2, "cat %s/readme" % self.other, "cat %s/notes" % self.sw, "cat %s/other" % self.ab,
                      "grep -n qargi-owner-1 docs/flow/owner-keys-sitting.md", "echo qargi-owner-1", "cat src/qargi-owner-9", "ls %s" % self.sitting,
                      "stat %s" % self.swkey, "test -f %s" % self.stub2, "ls -l %s" % self.other, "cat %s/projects/demo.json" % self.conf])
        for cls in self.CLASSES:
            for tool, inp in (("Read", {"file_path": self.stub2 + ".pub"}), ("Read", {"file_path": os.path.join(self.sw, "notes")}),
                              ("Read", {"file_path": os.path.join(self.conf, "projects", "demo.json")})):
                r = self.call(cls, tool, inp)
                self.assertEqual(r.returncode, 0, (cls, tool, inp, r.stderr))

    def test_with_no_project_naming_a_key_the_file_is_readable(self):
        os.remove(os.path.join(self.conf, "projects", "demo.json"))
        self.allowed(["cat %s" % self.swkey])
        self.owner_refused(["cat %s" % self.abkey])


class SignersAndRoots(TG.HookCase):
    """The guard's own data names the new things: the lists a test of the docs or of the guard reads."""

    def test_the_guard_data_lists_the_new_names(self):
        G = self.J.m
        self.assertEqual(G.KEY_PREFIXES, ("marshal_", "grantee_"))
        self.assertEqual(G.KEY_PREFIX, "marshal_")
        for name in ("grant.sh", "grant.py", "grant_ledger.py", "grant_cond.py"):
            self.assertIn(name, G.SCRIPTS, name)
            self.assertIn(name, G.OWN_ONLY, name)
        self.assertEqual(G.GRANT_READ, ("", "list", "show", "verify"))
        self.assertIn("grant", G.BUILT_VERB_AREAS)
        self.assertEqual(G.GRANT_FLAG, "--grant")

    def test_the_words_that_are_the_grant_option(self):
        G = self.J.m
        for w in ("--grant", "--grant=G1", "--gran", "--gra", "--gr", "--gran=G1"):
            self.assertTrue(G.grant_word(w), w)
        for w in ("--graph", "--granted", "--grantee", "--g", "-g", "--", "grant", "--gradle", "--grants", "--group", "--grant-id", "--no-grant"):
            self.assertFalse(G.grant_word(w), w)


if __name__ == "__main__":
    unittest.main()

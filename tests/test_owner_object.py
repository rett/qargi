#!/usr/bin/env python3
"""lib/owner_sig.py verify_object() and tag_state(): the owner's signature on a Git object named by its id (a signed release tag, the signed bootstrap
commit), in scratch repositories made by the real git.

  tags           a tag signed by `git tag -s` (ssh-ed25519) and tags of the two test-only sk credentials of
                 tests/conformance/check-record/skforge.py verify, in sha1 and sha256 repositories, before any ref names them; the receipt
                 carries the verified id; a missing touch or PIN is refused; the exact name, target, type commit and header shape; one SSH
                 signature, the last bytes of the object (none, two, another armour, text after it: refused)
  commits        a commit signed by `git commit -S` (gpgsig; gpgsig-sha256 in a sha256 repository) and one built by hand with an sk key
                 verify, and `git verify-commit` accepts the same payload; no signature, two, mergetag, the other format's header, an
                 unknown header, a signature block in the message: refused
  identity       a replace ref does not substitute an object (either way round); bytes that are not the object's (a swapped loose
                 object, a git that answers other bytes) are refused by the recomputed id; a grafts file refuses; the caller's GIT_*
                 variables are not read; only full ids name an object; a moved ref changes nothing; signers file, key tool and git outside
                 the subject repository; git from the fixed system list
  tag state      tag_state(): signed (the principal of the line, or the one given; an sk key's application unchecked without one),
                 unsigned (annotated, lightweight), no key in use (no signers file, a refused one, a key listed twice, no key for git), does
                 not verify (another key, a key not listed for git, an expired line, another target or name, a signature of another object,
                 a signature block that is no SSH signature; the object is judged before the signers file), not checked (usage, odd tag
                 names, git, the key tool, a failure); replace objects do not substitute; one read of the object
  commands       lib/release_sign.py tag-state and signing-state: one JSON line, exit 0 for every state and 1 for a wrong call, the owner
                 answers or the line's principal, the home and the system signers file; signing-state's lines listed for git and those
                 accepted now (no-key-accepted beside tag-state's sig-expired), and no count when it fails
  before/after   verify_object() with its object read factored out (_load_object()) gives the receipt, or the refusal code and text, that the
                 code before it gave, for a set of objects and calls that reaches every refusal of the object path (object-shape and
                 object-id among them)
Offline; needs the real git and ssh-keygen (bootstrap tools); no agent, no ~/.ssh, no device. Run: python3 tests/test_owner_object.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import datetime, json, os, shutil, stat, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
sys.path.insert(0, os.path.join(HERE, "conformance", "check-record"))
import owner_sig as O  # noqa: E402
import owner_sig_harness as H  # noqa: E402
import release_sign as RS  # noqa: E402
import skforge as F  # noqa: E402

PRINCIPAL = "owner@test.invalid"
APP = "ssh:qargi-owner"
REAL_GIT = H.REAL_GIT
KEYGEN = H.REAL_KEYGEN
TAGGER = b"Owner Test <owner@test.invalid> 1700000000 +0000"
SK = {"ske": "sk-ed25519", "skp": "sk-ecdsa"}


def sk_public(kind):
    import base64
    return "%s %s" % (F.TYPES[kind], base64.b64encode(F.key_blob(kind, APP)).decode("ascii"))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="owner-object.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.chmod(self.tmp, 0o755)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": self.home, "LANG": "C", "LC_ALL": "C", "TZ": "UTC", "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
                    "GIT_AUTHOR_NAME": "Owner Test", "GIT_AUTHOR_EMAIL": "owner@test.invalid", "GIT_AUTHOR_DATE": "1700000000 +0000",
                    "GIT_COMMITTER_NAME": "Owner Test", "GIT_COMMITTER_EMAIL": "owner@test.invalid",
                    "GIT_COMMITTER_DATE": "1700000000 +0000"}
        keys = os.path.join(self.tmp, "keys")
        os.makedirs(keys)
        self.key, self.ed_pub = H.software_key(keys, passphrase="", name="owner")
        self.lines = ['%s namespaces="git,qargi-release-file/1" %s ed' % (PRINCIPAL, self.ed_pub)]
        self.lines += ['%s namespaces="git,qargi-release-file/1" %s %s' % (PRINCIPAL, sk_public(k), n) for n, k in sorted(SK.items())]
        self.trust = os.path.join(self.tmp, "trust")
        os.makedirs(self.trust)
        self.signers = H.signers(self.trust, self.lines)
        self.allowed = os.path.join(self.tmp, "allowed_signers")       # the same keys, for git's own verify-tag and verify-commit
        with open(self.allowed, "w") as f:
            f.write("\n".join(self.lines) + "\n")

    # ---- repositories and objects (the test's own git, its own environment) ----

    def repo(self, fmt="sha1", name="repo"):
        path = os.path.join(self.tmp, name)
        subprocess.run([REAL_GIT, "init", "-q", "-b", "master", "--object-format=" + fmt, path], env=self.env, check=True)
        self.git(path, "commit", "-q", "--allow-empty", "-m", "one")
        return path

    def git(self, repo, *args, input=None, check=True, env=None):
        p = subprocess.run([REAL_GIT, "-C", repo] + list(args), input=input, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=env or self.env)
        if check and p.returncode:
            raise AssertionError("git %s: %s" % (" ".join(args), p.stderr.decode("utf-8", "replace")))
        return p.stdout.decode("utf-8", "replace").strip() if check else p

    def signing(self, repo, *args):
        return self.git(repo, "-c", "gpg.format=ssh", "-c", "user.signingKey=" + self.key, "-c", "gpg.ssh.program=" + KEYGEN, *args)

    def git_verifies(self, repo, what, oid):
        p = self.git(repo, "-c", "gpg.format=ssh", "-c", "gpg.ssh.allowedSignersFile=" + self.allowed, "-c",
                     "gpg.ssh.program=" + KEYGEN, what, oid, check=False)
        return p.returncode == 0

    def write(self, repo, otype, content):
        return self.git(repo, "hash-object", "-t", otype, "-w", "--literally", "--stdin", input=content)

    def head(self, repo):
        return self.git(repo, "rev-parse", "HEAD")

    def commit(self, repo, msg="two"):
        self.git(repo, "commit", "-q", "--allow-empty", "-m", msg)
        return self.head(repo)

    # ---- signatures ----

    def sign_ed(self, payload, ns="git"):
        p = subprocess.run([KEYGEN, "-Y", "sign", "-f", self.key, "-n", ns], input=payload, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, env=dict(H.KEYGEN_ENV, HOME=self.home), check=True)
        return p.stdout

    def signer(self, kind="ed", flags=0x05, ns="git"):
        if kind == "ed":
            return lambda payload: self.sign_ed(payload, ns)
        return lambda payload: F.sign(SK[kind], APP, ns, flags, 7, payload).encode("ascii")

    def tag_bytes(self, target, name="1.0", message=b"release 1.0\n", signer=None, header=None, sign=True):
        hdr = header if header is not None else b"object %s\ntype commit\ntag %s\ntagger %s" % (target.encode(), name.encode(), TAGGER)
        payload = hdr + b"\n\n" + message
        return payload + ((signer or self.signer())(payload) if sign else b"")

    def tag(self, repo, target, **kw):
        return self.write(repo, "tag", self.tag_bytes(target, **kw))

    def commit_bytes(self, repo, signer=None, sig_header=b"gpgsig", extra=b"", message=b"bootstrap\n", sign=True, parents=None):
        tree = self.git(repo, "rev-parse", "HEAD^{tree}").encode()
        parents = [self.head(repo)] if parents is None else parents
        hdr = b"tree " + tree + b"\n" + b"".join(b"parent %s\n" % p.encode() for p in parents)
        hdr += b"author " + TAGGER + b"\ncommitter " + TAGGER + b"\n" + extra
        payload = hdr + b"\n" + message
        if not sign:
            return payload
        sig = (signer or self.signer())(payload).rstrip(b"\n").split(b"\n")
        return hdr + sig_header + b" " + b"\n ".join(sig) + b"\n\n" + message

    # ---- the code under test ----

    def verify(self, repo, oid, kind="tag", **kw):
        kw.setdefault("signers", self.signers)
        kw.setdefault("principal", PRINCIPAL)
        kw.setdefault("application", APP)
        if kind == "tag":
            kw.setdefault("tag_name", "1.0")
        git_dir = kw.pop("git_dir", None) or os.path.join(repo, ".git")
        return O.verify_object(git_dir, oid, kind, **kw)

    def refused(self, code, fn, *a, **kw):
        with self.assertRaises(O.OwnerSigError) as cm:
            fn(*a, **kw)
        self.assertEqual(cm.exception.code, code, str(cm.exception))
        return str(cm.exception)


# ---- tags ------------------------------------------------------------------------------------------------------------

class Tags(Base):
    @H.needs_owner_tools
    def test_a_tag_signed_by_git_verifies_and_the_receipt_carries_its_id(self):
        repo = self.repo()
        c = self.head(repo)
        self.signing(repo, "tag", "-s", "-m", "release 1.0", "1.0", c)
        t = self.git(repo, "rev-parse", "refs/tags/1.0")
        self.assertTrue(self.git_verifies(repo, "verify-tag", t))
        r = self.verify(repo, t, target=c)
        self.assertEqual((r["object_id"], r["object_type"], r["object_format"], r["tag_name"], r["target"]), (t, "tag", "sha1", "1.0", c))
        self.assertEqual((r["namespace"], r["key_type"], r["principal"], r["note"]), ("git", O.ED, PRINCIPAL, O.SOFTWARE_NOTE))
        self.assertIsNone(r["tree"])
        self.assertEqual(r["signers_sha256"], self.signers.sha256)

    @H.needs_owner_tools
    def test_sk_tags_need_touch_and_pin(self):
        repo = self.repo()
        c = self.head(repo)
        for kind in ("ske", "skp"):
            with self.subTest(kind=kind):
                ok = self.tag(repo, c, signer=self.signer(kind, 0x05))
                self.assertTrue(self.git_verifies(repo, "verify-tag", ok))
                r = self.verify(repo, ok, target=c)
                self.assertEqual((r["object_id"], r["flags"], r["flags_required"], r["application"]), (ok, 0x05, 0x05, APP))
                for flags in (0x01, 0x04, 0x00):
                    t = self.tag(repo, c, signer=self.signer(kind, flags))
                    self.assertTrue(self.git_verifies(repo, "verify-tag", t))           # OpenSSH and git do not look at the flags
                    self.refused("sig-flags", self.verify, repo, t, target=c)

    @H.needs_owner_tools
    def test_a_sha256_repository(self):
        repo = self.repo("sha256")
        c = self.head(repo)
        self.assertEqual(len(c), 64)
        self.signing(repo, "tag", "-s", "-m", "release 1.0", "1.0", c)
        t = self.git(repo, "rev-parse", "refs/tags/1.0")
        r = self.verify(repo, t, target=c)
        self.assertEqual((r["object_id"], r["object_format"]), (t, "sha256"))
        sk = self.tag(repo, c, signer=self.signer("ske"))
        self.assertEqual(self.verify(repo, sk, target=c)["object_id"], sk)

    @H.needs_owner_tools
    def test_verified_before_any_ref_names_it(self):
        repo = self.repo()
        c = self.head(repo)
        t = self.tag(repo, c)
        self.assertEqual(self.git(repo, "for-each-ref", "refs/tags"), "")
        self.assertEqual(self.verify(repo, t, target=c)["object_id"], t)

    @H.needs_owner_tools
    def test_exact_name_target_and_type(self):
        repo = self.repo()
        c = self.head(repo)
        other = self.commit(repo)
        t = self.tag(repo, c)
        self.refused("object-tag-name", self.verify, repo, t, target=c, tag_name="1.0.1")
        self.refused("object-tag-name", self.verify, repo, t, target=c, tag_name="1")
        self.refused("object-target", self.verify, repo, t, target=other)
        tree = self.git(repo, "rev-parse", "HEAD^{tree}")
        of_tree = self.write(repo, "tag", self.tag_bytes(tree, header=b"object %s\ntype tree\ntag 1.0\ntagger %s" % (tree.encode(), TAGGER)))
        self.assertIn("not commit", self.refused("object-target", self.verify, repo, of_tree, target=tree))
        of_tag = self.write(repo, "tag", self.tag_bytes(t, header=b"object %s\ntype tag\ntag 1.0\ntagger %s" % (t.encode(), TAGGER)))
        self.refused("object-target", self.verify, repo, of_tag, target=t)

    @H.needs_owner_tools
    def test_the_kind_is_the_object_type(self):
        repo = self.repo()
        c = self.head(repo)
        t = self.tag(repo, c)
        self.assertIn("annotated tag", self.refused("object-type", self.verify, repo, c, target=c))      # a lightweight tag's commit
        self.refused("object-type", self.verify, repo, t, kind="commit")
        blob = self.write(repo, "blob", b"data\n")
        self.refused("object-type", self.verify, repo, blob, target=c)

    @H.needs_owner_tools
    def test_the_header_shape(self):
        repo = self.repo()
        c = self.head(repo).encode()
        good = b"object %s\ntype commit\ntag 1.0\ntagger %s" % (c, TAGGER)
        for name, hdr in (("extra field", good + b"\nencoding UTF-8"),
                          ("reordered", b"type commit\nobject %s\ntag 1.0\ntagger %s" % (c, TAGGER)),
                          ("no tagger", b"object %s\ntype commit\ntag 1.0" % c),
                          ("bad tagger", b"object %s\ntype commit\ntag 1.0\ntagger someone" % c),
                          ("abbreviated object", b"object %s\ntype commit\ntag 1.0\ntagger %s" % (c[:12], TAGGER)),
                          ("gpgsig header", good + b"\ngpgsig x")):
            with self.subTest(name=name):
                t = self.write(repo, "tag", self.tag_bytes(c.decode(), header=hdr))
                self.refused("object-shape", self.verify, repo, t, target=c.decode())

    @H.needs_owner_tools
    def test_one_terminal_ssh_signature(self):
        repo = self.repo()
        c = self.head(repo)
        good = self.tag_bytes(c)
        payload = good[:good.index(b"-----BEGIN")]
        sig = good[len(payload):]
        pgp = b"-----BEGIN PGP SIGNATURE-----\n\nAAAA\n-----END PGP SIGNATURE-----\n"
        cases = {"unsigned": self.tag_bytes(c, sign=False),
                 "two ssh signatures": good + sig,
                 "a pgp block first": payload + pgp + sig,
                 "a pgp block only": payload + pgp,
                 "text after it": good + b"more\n",
                 "no final newline": good.rstrip(b"\n"),
                 "an armour in the message": self.tag_bytes(c, message=b"see\n-----BEGIN SSH SIGNATURE-----\n")}
        for name, content in cases.items():
            with self.subTest(name=name):
                self.refused("object-sig", self.verify, repo, self.write(repo, "tag", content), target=c)

    @H.needs_owner_tools
    def test_the_signature_is_over_this_tag_in_namespace_git(self):
        repo = self.repo()
        c = self.head(repo)
        t = self.tag_bytes(c, message=b"release 1.0\n")
        forged = self.tag_bytes(c, message=b"another message\n", sign=False) + t[t.index(b"-----BEGIN"):]
        self.refused("sig-invalid", self.verify, repo, self.write(repo, "tag", forged), target=c)
        self.refused("sig-namespace", self.verify, repo, self.tag(repo, c, signer=self.signer(ns=O.NS_FILE)), target=c)

    @H.needs_owner_tools
    def test_the_signer_is_the_callers(self):
        repo = self.repo()
        c = self.head(repo)
        t = self.tag(repo, c)
        self.refused("sig-principal", self.verify, repo, t, target=c, principal="someone@test.invalid")
        others = H.signers(os.path.join(self.tmp, "trust2"), self.lines[1:])
        self.refused("sig-key", self.verify, repo, t, target=c, signers=others)
        sk = self.tag(repo, c, signer=self.signer("ske"))
        self.refused("sig-application", self.verify, repo, sk, target=c, application="ssh:qargi-grant")


# ---- commits ---------------------------------------------------------------------------------------------------------

class Commits(Base):
    @H.needs_owner_tools
    def test_a_commit_signed_by_git_verifies(self):
        for fmt, header in (("sha1", "gpgsig"), ("sha256", "gpgsig-sha256")):
            with self.subTest(fmt=fmt):
                repo = self.repo(fmt, name="repo-" + fmt)
                parent = self.head(repo)
                self.signing(repo, "commit", "-q", "-S", "--allow-empty", "-m", "bootstrap")
                c = self.head(repo)
                self.assertIn("\n%s -----BEGIN SSH SIGNATURE-----\n" % header, self.git(repo, "cat-file", "commit", c))
                self.assertTrue(self.git_verifies(repo, "verify-commit", c))
                r = self.verify(repo, c, kind="commit")
                tree = self.git(repo, "rev-parse", c + "^{tree}")
                self.assertEqual((r["object_id"], r["object_type"], r["object_format"], r["tree"], r["parents"], r["tag_name"], r["target"]),
                                 (c, "commit", fmt, tree, [parent], None, None))

    @H.needs_owner_tools
    def test_an_sk_commit_and_the_payload_git_defines(self):
        repo = self.repo()
        for kind in ("ske", "skp"):
            with self.subTest(kind=kind):
                c = self.write(repo, "commit", self.commit_bytes(repo, signer=self.signer(kind), extra=b"encoding ISO-8859-1\n"))
                self.assertTrue(self.git_verifies(repo, "verify-commit", c))      # git reads the same payload
                self.assertEqual(self.verify(repo, c, kind="commit")["flags"], 0x05)
                weak = self.write(repo, "commit", self.commit_bytes(repo, signer=self.signer(kind, 0x01)))
                self.refused("sig-flags", self.verify, repo, weak, kind="commit")
        root = self.write(repo, "commit", self.commit_bytes(repo, parents=[]))
        self.assertEqual(self.verify(repo, root, kind="commit")["parents"], [])

    @H.needs_owner_tools
    def test_refusals(self):
        repo = self.repo()
        good = self.commit_bytes(repo)
        hdr, _, msg = good.partition(b"\n\n")
        sig_lines = hdr[hdr.index(b"gpgsig "):]
        base = hdr[:hdr.index(b"gpgsig ")]
        cases = {
            "unsigned": ("object-sig", self.commit_bytes(repo, sign=False)),
            "two gpgsig": ("object-sig", hdr + b"\n" + sig_lines + b"\n\n" + msg),
            "pgp gpgsig": ("object-sig", base + b"gpgsig -----BEGIN PGP SIGNATURE-----\n AAAA\n -----END PGP SIGNATURE-----\n\n" + msg),
            "mergetag": ("object-shape", base + b"mergetag object 0\n type commit\n" + sig_lines + b"\n\n" + msg),
            "gpgsig-sha256 in sha1": ("object-shape", self.commit_bytes(repo, sig_header=b"gpgsig-sha256")),
            "both signature headers": ("object-shape", hdr + b"\ngpgsig-sha256 " + sig_lines[len(b"gpgsig "):] + b"\n\n" + msg),
            "unknown header": ("object-shape", self.commit_bytes(repo, extra=b"x-note hello\n")),
            "encoding twice": ("object-shape", self.commit_bytes(repo, extra=b"encoding UTF-8\nencoding UTF-8\n")),
            "armour in message": ("object-sig", self.commit_bytes(repo, message=b"boot\n-----BEGIN SSH SIGNATURE-----\n")),
            "author first": ("object-shape", b"author " + TAGGER + b"\n" + good),
            "no committer": ("object-shape", good.replace(b"committer " + TAGGER + b"\n", b"")),
        }
        for name, (code, content) in cases.items():
            with self.subTest(name=name):
                self.refused(code, self.verify, repo, self.write(repo, "commit", content), kind="commit")
        c = self.write(repo, "commit", good)
        self.refused("usage", self.verify, repo, c, kind="commit", tag_name="1.0")
        self.refused("usage", self.verify, repo, c, kind="commit", target=c)


# ---- identity -------------------------------------------------------------------------------------------------------

class Identity(Base):
    def setUp(self):
        super().setUp()
        self.r = self.repo()
        self.c = self.head(self.r)
        self.genuine = self.tag(self.r, self.c)
        self.forged = self.tag(self.r, self.c, message=b"a forged release\n", sign=False)

    @H.needs_owner_tools
    def test_a_replace_ref_does_not_substitute(self):
        self.git(self.r, "replace", self.forged, self.genuine)
        self.assertIn(b"release 1.0", self.git(self.r, "cat-file", "tag", self.forged).encode())   # plain git reads the replacement
        self.git(self.r, "config", "core.useReplaceRefs", "true")
        self.refused("object-sig", self.verify, self.r, self.forged, target=self.c)
        self.git(self.r, "replace", "-d", self.forged)
        self.git(self.r, "replace", self.genuine, self.forged)
        self.assertEqual(self.verify(self.r, self.genuine, target=self.c)["object_id"], self.genuine)

    @H.needs_owner_tools
    def test_bytes_that_are_not_the_object_are_refused(self):
        objects = os.path.join(self.r, ".git", "objects")
        to = os.path.join(objects, self.forged[:2], self.forged[2:])
        os.chmod(to, 0o644)
        shutil.copyfile(os.path.join(objects, self.genuine[:2], self.genuine[2:]), to)
        self.assertIn(b"release 1.0", self.git(self.r, "cat-file", "tag", self.forged).encode())   # git does not check the id
        msg = self.refused("object-id", self.verify, self.r, self.forged, target=self.c)
        self.assertIn(self.genuine, msg)

    @H.needs_owner_tools
    def test_a_git_that_answers_other_bytes_is_refused(self):
        content = self.git(self.r, "cat-file", "tag", self.genuine).encode() + b"\n"
        tools = os.path.join(self.tmp, "tools")
        os.makedirs(tools)
        fake = os.path.join(tools, "git")
        with open(fake, "w") as f:
            f.write("#!%s -I\nimport os, sys\nREAL = %r\nCONTENT = bytes.fromhex(%r)\nargs = sys.argv[1:]\n"
                    "if 'cat-file' not in args:\n    os.execv(REAL, [REAL] + args)\n"
                    "oid = sys.stdin.read().strip().encode()\nhead = b'%%s tag %%d\\n' %% (oid, len(CONTENT))\n"
                    "sys.stdout.buffer.write(head if '--batch-check' in args else head + CONTENT + b'\\n')\n"
                    % (sys.executable, REAL_GIT, content.hex()))
        os.chmod(fake, 0o755)
        self.assertEqual(self.verify(self.r, self.genuine, target=self.c, git=fake)["object_id"], self.genuine)
        self.refused("object-id", self.verify, self.r, self.forged, target=self.c, git=fake)

    @H.needs_owner_tools
    def test_a_grafts_file_refuses(self):
        info = os.path.join(self.r, ".git", "info")
        os.makedirs(info, exist_ok=True)
        grafts = os.path.join(info, "grafts")
        open(grafts, "w").close()
        self.assertEqual(self.verify(self.r, self.genuine, target=self.c)["object_id"], self.genuine)     # an empty one is no graft
        with open(grafts, "w") as f:
            f.write(self.c + "\n")
        self.refused("object-grafts", self.verify, self.r, self.genuine, target=self.c)
        os.unlink(grafts)
        os.mkdir(grafts)
        self.refused("object-grafts", self.verify, self.r, self.genuine, target=self.c)

    @H.needs_owner_tools
    def test_the_callers_git_variables_are_not_read(self):
        other = self.repo(name="other")
        elsewhere = self.tag(other, self.c, message=b"only elsewhere\n")     # a signed tag object only the other repository has
        self.refused("object-read", self.verify, self.r, elsewhere, target=self.c)
        extra = os.path.join(self.tmp, "extra.gitconfig")
        with open(extra, "w") as f:
            f.write("[core]\n\tuseReplaceRefs = true\n")
        self.git(self.r, "replace", self.forged, self.genuine)
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        objects = os.path.join(other, ".git", "objects")
        os.environ.update(GIT_DIR=os.path.join(other, ".git"), GIT_OBJECT_DIRECTORY=objects, GIT_ALTERNATE_OBJECT_DIRECTORIES=objects,
                          GIT_REPLACE_REF_BASE="refs/replace/", GIT_CONFIG_GLOBAL=extra, GIT_GRAFT_FILE=os.devnull,
                          GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.useReplaceRefs", GIT_CONFIG_VALUE_0="true")
        os.environ.pop("GIT_NO_REPLACE_OBJECTS", None)
        self.refused("object-read", self.verify, self.r, elsewhere, target=self.c)
        self.refused("object-sig", self.verify, self.r, self.forged, target=self.c)
        self.assertEqual(self.verify(self.r, self.genuine, target=self.c)["object_id"], self.genuine)

    @H.needs_owner_tools
    def test_only_a_full_id_names_the_object(self):
        self.git(self.r, "tag", "-f", "1.0", self.genuine)
        for oid in ("HEAD", "refs/tags/1.0", "1.0", self.genuine[:12], self.genuine.upper(), self.genuine + "\n", " " + self.genuine, None):
            with self.subTest(oid=oid):
                self.refused("usage", self.verify, self.r, oid, target=self.c)
        for target in ("HEAD", self.c[:12], None):
            with self.subTest(target=target):
                self.refused("usage", self.verify, self.r, self.genuine, target=target)
        sha256 = self.repo("sha256", name="r256")
        self.refused("object-id", self.verify, sha256, self.genuine, target=self.c)        # 40 digits in a sha256 repository
        for bad in ({"kind": "blob"}, {"tag_name": "a..b"}, {"tag_name": "1.0\n"}, {"git_dir": "relative/.git"}):
            with self.subTest(bad=bad):
                kw = dict(target=self.c)
                kw.update(bad)
                self.refused("usage", self.verify, self.r, self.genuine, **kw)

    @H.needs_owner_tools
    def test_a_moved_ref_changes_nothing(self):
        self.git(self.r, "update-ref", "refs/tags/1.0", self.genuine)
        r = self.verify(self.r, self.genuine, target=self.c)
        self.git(self.r, "update-ref", "refs/tags/1.0", self.forged)
        again = self.verify(self.r, self.genuine, target=self.c)
        self.assertEqual(again, dict(r, verified_at=again["verified_at"]))
        self.refused("object-sig", self.verify, self.r, self.git(self.r, "rev-parse", "refs/tags/1.0"), target=self.c)

    @H.needs_owner_tools
    def test_trust_inputs_are_outside_the_subject_repository(self):
        inside = H.signers(os.path.join(self.r, "trust"), self.lines)
        self.refused("object-trust", self.verify, self.r, self.genuine, target=self.c, signers=inside)
        self.refused("object-trust", self.verify, self.r, self.genuine, target=self.c, git=os.path.join(self.r, ".git", "git"))
        self.refused("object-trust", self.verify, self.r, self.genuine, target=self.c, keygen=os.path.join(self.r, "ssh-keygen"))
        bare = os.path.join(self.tmp, "bare.git")
        subprocess.run([REAL_GIT, "clone", "-q", "--bare", self.r, bare], env=self.env, check=True)
        self.refused("object-trust", self.verify, None, self.c, kind="commit", git_dir=bare, git=os.path.join(bare, "hooks", "git"))

    @H.needs_owner_tools
    def test_an_object_over_the_bound(self):
        big = self.tag(self.r, self.c, message=b"x" * 4096 + b"\n")
        saved = O.MAX_OBJECT
        self.addCleanup(setattr, O, "MAX_OBJECT", saved)
        O.MAX_OBJECT = 1024
        self.refused("object-shape", self.verify, self.r, big, target=self.c)

    def test_git_comes_from_the_fixed_system_list(self):
        self.assertEqual(REAL_GIT, os.path.realpath(next(p for p in O.SYSTEM_GIT if os.path.lexists(p))))
        self.assertIn("never from PATH", self.refused("git-missing", O.system_git, (os.path.join(self.tmp, "none"),)))
        mine = os.path.join(self.tmp, "git")
        shutil.copyfile(REAL_GIT, mine)
        os.chmod(mine, 0o755)
        if os.geteuid() != 0:
            self.refused("git-unsafe", O.system_git, (mine,))
        os.chmod(mine, 0o775)
        self.refused("git-unsafe", O.system_git, (mine,), root_uid=os.geteuid())
        self.assertFalse(stat.S_IMODE(os.stat(REAL_GIT).st_mode) & 0o022)


# ---- the object read factored out: verify_object() answers as before -------------------------------------------------

# verify_object() of lib/owner_sig.py as it was before its argument checks, trust checks and object read moved into _load_object() (develop
# 25b67cf4), run in a copy of the module's namespace: the same helpers, the old order of the code.
BEFORE = r'''
def verify_object(git_dir, oid, kind, *, signers, principal, application, tag_name=None, target=None, now=None, keygen=None, git=None):
    """The receipt (dict) of the owner's signature on the Git object OID of the repository GIT_DIR, KIND "tag" (a signed release tag) or
    "commit" (the signed bootstrap commit), as the module's header says; OwnerSigError otherwise. TAG_NAME and TARGET (a full commit id)
    are required for a tag and refused for a commit. SIGNERS (Signers), PRINCIPAL and APPLICATION are the caller's, never the subject
    repository's (a signers file, key tool or git below it is refused, object-trust). NOW is the verification time (verify()'s). KEYGEN
    and GIT: absolute paths for tests; the defaults are the key tool found at import and system_git()."""
    if not isinstance(git_dir, str) or not os.path.isabs(git_dir) or os.path.normpath(git_dir) != git_dir:
        raise OwnerSigError("usage", "the git directory is an absolute normal path, not %r" % (git_dir,))
    if not isinstance(oid, str) or not _OID_TEXT.match(oid):
        raise OwnerSigError("usage", "the object is named by its full object id (40 or 64 lower-case hexadecimal digits), never by a ref, "
                            "a name or an abbreviation: %r" % (oid,))
    if kind not in OBJECT_KINDS:
        raise OwnerSigError("usage", "kind is tag or commit, not %r" % (kind,))
    if kind == "tag":
        if not isinstance(tag_name, str) or not _TAG_NAME.match(tag_name) or ".." in tag_name:
            raise OwnerSigError("usage", "a tag is verified with its exact name (tag_name=), not %r" % (tag_name,))
        if not isinstance(target, str) or not _OID_TEXT.match(target):
            raise OwnerSigError("usage", "a tag is verified with the full id of the commit it must point at (target=), not %r" % (target,))
    elif tag_name is not None or target is not None:
        raise OwnerSigError("usage", "tag_name and target are for a tag, not for a commit")
    if not isinstance(signers, Signers):
        raise OwnerSigError("usage", "signers is a snapshot from read_signers()")
    keygen = KEYGEN if keygen is None else keygen
    git = system_git() if git is None else git
    if not isinstance(git, str) or not os.path.isabs(git):
        raise OwnerSigError("usage", "the git tool is an absolute path, not %r" % (git,))
    subject = [os.path.realpath(git_dir)]
    if os.path.basename(subject[0]) == ".git":
        subject.append(os.path.dirname(subject[0]))            # the work tree of a repository's .git directory
    for what, path in (("the owner signers file", signers.path), ("the key tool", keygen), ("the git tool", git)):
        if isinstance(path, str) and os.path.isabs(path) and _inside(path, subject):
            raise OwnerSigError("object-trust", "%s %s is inside the repository being verified: signers, principal, application and "
                                "executables never come from it" % (what, path))

    home = tempfile.mkdtemp(prefix="owner-object.")
    try:
        os.chmod(home, 0o700)
        fmt, otype, content = _read_object(git, git_dir, oid, home)
    finally:
        shutil.rmtree(home, ignore_errors=True)
    if otype != kind:
        _object_error("object-type", oid, "a %s object, not a %s%s" % (otype, kind, " (an annotated tag is required)" if kind == "tag" else ""))
    if kind == "tag":
        if len(target) != _HASHES[fmt]:
            raise OwnerSigError("usage", "the target %s is not a full %s object id" % (target, fmt))
        payload, sig = _tag_parts(content, oid, fmt, tag_name, target)
        tree, parents = None, None
    else:
        payload, sig, tree, parents = _commit_parts(content, oid, fmt)
    receipt = verify(payload, sig, signers=signers, principal=principal, namespace=NS_GIT, application=application, now=now,
                     keygen=keygen, git_object=True)
    receipt.update(object_id=oid, object_type=otype, object_format=fmt, tag_name=tag_name, target=target, tree=tree, parents=parents)
    return receipt
'''


class BeforeAfter(Base):
    """verify_object() gives the same receipt, or the same refusal code and text, as the code before _load_object() was factored out, for a set of
    objects and calls: tags and commits that verify, every kind of refusal of the object, of the signature, of the signer and of the call."""

    def setUp(self):
        super().setUp()
        ns = dict(vars(O))
        exec(BEFORE, ns)
        self.before = ns["verify_object"]
        self.now = datetime.datetime(2026, 1, 2, 3, 4, 5, tzinfo=datetime.timezone.utc)

    def outcome(self, fn, git_dir, oid, kind, kw):
        try:
            return ("receipt", fn(git_dir, oid, kind, now=self.now, **kw))
        except O.OwnerSigError as e:
            return ("refused", e.code, str(e))

    @H.needs_owner_tools
    def test_the_same_answer_for_a_set_of_objects(self):
        repo = self.repo()
        gd = os.path.join(repo, ".git")
        c = self.head(repo)
        other = self.commit(repo)
        self.signing(repo, "tag", "-s", "-m", "release 1.0", "1.0", c)
        by_git = self.git(repo, "rev-parse", "refs/tags/1.0")
        sk = self.tag(repo, c, signer=self.signer("ske"))
        weak = self.tag(repo, c, signer=self.signer("skp", 0x01))
        unsigned = self.tag(repo, c, sign=False)
        pgp = self.write(repo, "tag", self.tag_bytes(c, sign=False) + b"-----BEGIN PGP SIGNATURE-----\n\nAAAA\n-----END PGP SIGNATURE-----\n")
        good = self.tag_bytes(c)
        forged = self.write(repo, "tag", self.tag_bytes(c, message=b"another\n", sign=False) + good[good.index(b"-----BEGIN"):])
        of_file = self.tag(repo, c, signer=self.signer(ns=O.NS_FILE))
        blob = self.write(repo, "blob", b"data\n")
        signed_commit = self.write(repo, "commit", self.commit_bytes(repo))
        sk_commit = self.write(repo, "commit", self.commit_bytes(repo, signer=self.signer("ske")))
        bare_commit = self.write(repo, "commit", self.commit_bytes(repo, sign=False))
        shaped = self.tag(repo, c, header=b"type commit\nobject %s\ntag 1.0\ntagger %s" % (c.encode(), TAGGER))
        absent = "0" * 40
        others = H.signers(os.path.join(self.tmp, "trust2"), self.lines[1:])
        inside = H.signers(os.path.join(repo, "trust"), self.lines)
        tag = dict(signers=self.signers, principal=PRINCIPAL, application=APP, tag_name="1.0", target=c)
        com = dict(signers=self.signers, principal=PRINCIPAL, application=APP)
        cases = [(by_git, "tag", tag), (sk, "tag", tag), (weak, "tag", tag), (unsigned, "tag", tag), (pgp, "tag", tag), (forged, "tag", tag),
                 (of_file, "tag", tag), (blob, "tag", tag), (c, "tag", tag), (absent, "tag", tag), (by_git, "tag", dict(tag, target=other)),
                 (by_git, "tag", dict(tag, tag_name="1.0.1")), (by_git, "tag", dict(tag, tag_name="_1")), (by_git, "tag", dict(tag, tag_name="a..b")),
                 (by_git, "tag", dict(tag, target=c[:12])), (by_git[:12], "tag", tag), (by_git, "commit", com), (by_git, "blob", com),
                 (by_git, "tag", dict(tag, principal="someone@test.invalid")), (by_git, "tag", dict(tag, signers=others)),
                 (sk, "tag", dict(tag, application="ssh:other")), (sk, "tag", dict(tag, application=None)),
                 (by_git, "tag", dict(tag, signers=inside)), (by_git, "tag", dict(tag, git=os.path.join(repo, "git"))),
                 (by_git, "tag", dict(tag, keygen=os.path.join(repo, "ssh-keygen"))), (by_git, "tag", dict(tag, signers=None)),
                 (by_git, "tag", dict(tag, git="git")), (signed_commit, "commit", com), (sk_commit, "commit", com), (bare_commit, "commit", com),
                 (signed_commit, "commit", dict(com, tag_name="1.0")), (signed_commit, "tag", tag), (shaped, "tag", tag)]
        cases = [(oid, kind, kw, git_dir) for oid, kind, kw in cases for git_dir in (gd, "relative/.git")]
        # bytes that are not the object's id: 40 digits in a sha256 repository, and a loose object swapped for another one's bytes
        sha256 = self.repo("sha256", name="r256")
        swap = self.repo(name="swap")
        genuine, forged = self.tag(swap, c), self.tag(swap, c, message=b"a forged release\n", sign=False)
        objects = os.path.join(swap, ".git", "objects")
        os.chmod(os.path.join(objects, forged[:2], forged[2:]), 0o644)
        shutil.copyfile(os.path.join(objects, genuine[:2], genuine[2:]), os.path.join(objects, forged[:2], forged[2:]))
        cases += [(by_git, "tag", tag, os.path.join(sha256, ".git")), (forged, "tag", tag, os.path.join(swap, ".git"))]
        seen = set()
        for i, (oid, kind, kw, git_dir) in enumerate(cases):
            with self.subTest(case=i, git_dir=git_dir):
                before = self.outcome(self.before, git_dir, oid, kind, kw)
                self.assertEqual(self.outcome(O.verify_object, git_dir, oid, kind, kw), before)
                seen.add(before[1] if before[0] == "refused" else "receipt")
        # the set reaches a receipt and every refusal of the object path (object-grafts below)
        self.assertLessEqual({"receipt", "usage", "object-read", "object-type", "object-shape", "object-target", "object-tag-name", "object-sig",
                              "object-id", "object-trust", "sig-invalid", "sig-namespace", "sig-flags", "sig-principal", "sig-key",
                              "sig-application"}, seen)
        os.makedirs(os.path.join(gd, "info"), exist_ok=True)
        with open(os.path.join(gd, "info", "grafts"), "w") as f:
            f.write(c + "\n")
        self.assertEqual(self.outcome(O.verify_object, gd, by_git, "tag", tag), self.outcome(self.before, gd, by_git, "tag", tag))
        self.assertEqual(self.outcome(O.verify_object, gd, by_git, "tag", tag)[1], "object-grafts")


# ---- the state of a release tag's signature: tag_state() ---------------------------------------------------------------

KEYS = {"state", "code", "why", "oid", "object_type", "receipt", "signers_path", "unprotected", "application_checked", "principal_from"}


class TagState(Base):
    """tag_state(): signed only when the tag object verifies by its id in namespace git by a key the signers file lists now; unsigned for a lightweight
    tag and an annotated tag with no signature block; no key in use when the signers file is missing or refused or lists no key for git; does not verify
    with the code; not checked when the helper cannot answer. No crafted object, signers file or argument reads as signed."""

    def setUp(self):
        super().setUp()
        self.r = self.repo()
        self.gd = os.path.join(self.r, ".git")
        self.c = self.head(self.r)
        self.signing(self.r, "tag", "-s", "-m", "release 1.0", "1.0", self.c)
        self.genuine = self.git(self.r, "rev-parse", "refs/tags/1.0")

    def state(self, oid, tag_name="1.0", target=None, **kw):
        kw.setdefault("signers", self.signers)
        git_dir = kw.pop("git_dir", self.gd)
        r = O.tag_state(git_dir, oid, tag_name, self.c if target is None else target, **kw)
        self.assertEqual(set(r), KEYS)
        self.assertIn(r["state"], O.TAG_STATES)
        self.assertEqual(json.loads(json.dumps(r)), r)
        if r["state"] == "signed":                               # signed is verify_object()'s receipt of this very object, and nothing else
            self.assertEqual((r["code"], r["receipt"]["object_id"], r["receipt"]["namespace"], r["receipt"]["tag_name"]), (None, oid, "git", tag_name))
            again = self.verify(self.r, oid, target=self.c if target is None else target, tag_name=tag_name, signers=kw["signers"],
                                principal=r["receipt"]["principal"], application=r["receipt"]["application"])
            self.assertEqual(again["key_fingerprint"], r["receipt"]["key_fingerprint"])
        else:
            self.assertIsNone(r["receipt"])
            self.assertIsNone(r["application_checked"])
            self.assertTrue(r["code"] and r["why"], r)
        return r

    def expect(self, state, code, oid, **kw):
        r = self.state(oid, **kw)
        self.assertEqual((r["state"], r["code"]), (state, code), r["why"])
        return r

    def refusal(self, lines, name):
        try:
            H.signers(os.path.join(self.tmp, name), lines)
        except O.OwnerSigError as e:
            return e
        self.fail("the signers file was read")

    def other_key(self, name="other"):
        keys = os.path.join(self.tmp, "keys-" + name)
        os.makedirs(keys)
        return H.software_key(keys, passphrase="", name=name)

    def sign_with(self, key, payload, ns="git"):
        p = subprocess.run([KEYGEN, "-Y", "sign", "-f", key, "-n", ns], input=payload, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(H.KEYGEN_ENV, HOME=self.home), check=True)
        return p.stdout

    @H.needs_owner_tools
    def test_signed_with_the_principal_of_the_line(self):
        r = self.expect("signed", None, self.genuine)
        self.assertEqual((r["oid"], r["object_type"], r["principal_from"], r["application_checked"]), (self.genuine, "tag", "line", None))
        self.assertEqual((r["receipt"]["principal"], r["receipt"]["line"], r["receipt"]["key_type"]), (PRINCIPAL, 1, O.ED))
        self.assertEqual((r["signers_path"], r["unprotected"]), (self.signers.path, True))
        self.assertIn("listed for git as %s (line 1 of %s; not protected" % (PRINCIPAL, self.signers.path), r["why"])
        given = self.expect("signed", None, self.genuine, principal=PRINCIPAL, application=APP)
        self.assertEqual((given["principal_from"], given["application_checked"]), ("given", None))

    @H.needs_owner_tools
    def test_an_sk_key_without_a_principal_has_its_application_unchecked(self):
        for kind in ("ske", "skp"):
            with self.subTest(kind=kind):
                t = self.tag(self.r, self.c, signer=self.signer(kind))
                r = self.expect("signed", None, t)
                self.assertEqual((r["principal_from"], r["application_checked"], r["receipt"]["application"]), ("line", False, APP))
                self.assertIn("application %s, not compared" % APP, r["why"])
                r = self.expect("signed", None, t, principal=PRINCIPAL, application=APP)
                self.assertEqual((r["principal_from"], r["application_checked"]), ("given", True))
                self.assertNotIn("not compared", r["why"])
                self.expect("not-verified", "sig-application", t, principal=PRINCIPAL, application="ssh:qargi-grant")
                self.expect("not-verified", "sig-flags", self.tag(self.r, self.c, signer=self.signer(kind, 0x01)))

    @H.needs_owner_tools
    def test_whose_key(self):
        key, pub = self.other_key()
        lines = self.lines + ['other@test.invalid namespaces="git" %s' % pub]
        signers = H.signers(os.path.join(self.tmp, "trust-other"), lines)
        t = self.tag(self.r, self.c, signer=lambda payload: self.sign_with(key, payload))
        r = self.expect("signed", None, t, signers=signers)                       # the installed tool: any principal the file lists for git
        self.assertEqual((r["receipt"]["principal"], r["receipt"]["line"]), ("other@test.invalid", 4))
        self.expect("not-verified", "sig-key", t, signers=signers, principal=PRINCIPAL, application=APP)   # a project: its owner.principal
        self.expect("no-key", "no-git-key", self.genuine, signers=signers, principal="someone@test.invalid", application=APP)
        self.expect("no-key", "no-git-key", t, signers=signers, principal="someone@test.invalid", application=APP)

    @H.needs_owner_tools
    def test_unsigned(self):
        r = self.expect("unsigned", "annotated", self.tag(self.r, self.c, sign=False))
        self.assertEqual(r["object_type"], "tag")
        self.git(self.r, "tag", "light", self.c)
        r = self.expect("unsigned", "lightweight", self.git(self.r, "rev-parse", "refs/tags/light"), tag_name="light")
        self.assertEqual((r["object_type"], r["oid"]), ("commit", self.c))
        missing = self.refusal([], "none")                                      # an unsigned tag is unsigned on a host without keys too
        self.expect("unsigned", "annotated", self.tag(self.r, self.c, sign=False), signers=None, signers_refusal=missing)
        self.expect("unsigned", "lightweight", self.c, signers=None, signers_refusal=missing)

    def missing(self):
        """The refusal read_signers() gives on a host with no owner signers file (signers-missing)."""
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(os.path.join(empty, "qargi-home"), exist_ok=True)
        try:
            O.read_signers(automated=(), root=empty, home=os.path.join(empty, "qargi-home"), root_uid=os.geteuid())
        except O.OwnerSigError as e:
            self.assertEqual(e.code, "signers-missing")
            return e
        self.fail("an owner signers file was found")

    @H.needs_owner_tools
    def test_no_key_in_use(self):
        missing = self.missing()
        r = self.expect("no-key", "signers-missing", self.genuine, signers=None, signers_refusal=missing)
        self.assertEqual((r["signers_path"], r["unprotected"]), (None, None))
        twice = self.refusal(self.lines + [self.lines[0].replace(PRINCIPAL, "again@test.invalid")], "twice")     # a key listed twice
        self.assertEqual(twice.code, "signers-grammar")
        self.expect("no-key", "signers-grammar", self.genuine, signers=None, signers_refusal=twice)
        not_git = [ln.replace('namespaces="git,', 'namespaces="') for ln in self.lines]
        r = self.expect("no-key", "no-git-key", self.genuine, signers=H.signers(os.path.join(self.tmp, "nogit"), not_git))
        self.assertIn("lists no key for git", r["why"])
        for code in ("signers-unsafe", "signers-not-distinct"):
            self.expect("no-key", code, self.genuine, signers=None, signers_refusal=O.OwnerSigError(code, "refused"))
        self.expect("not-checked", "usage", self.genuine, signers=None, signers_refusal=O.OwnerSigError("usage", "a root that is not normal"))

    @H.needs_owner_tools
    def test_sig_principal_is_not_no_key(self):
        # verify()'s sig-principal is not reached (a given principal passed the no-git-key check; otherwise it is a line's own); if it were, it
        # would not read "no key in use"
        self.expect("no-key", "no-git-key", self.genuine, principal="someone@test.invalid", application=APP)
        saved = O._object_receipt
        self.addCleanup(setattr, O, "_object_receipt", saved)
        def refuse(*a, **kw):
            raise O.OwnerSigError("sig-principal", "the signers file lists no key for %s" % kw["principal"])
        O._object_receipt = refuse
        for kw in ({}, {"principal": PRINCIPAL, "application": APP}):
            with self.subTest(kw=kw):
                self.expect("not-verified", "sig-principal", self.genuine, **kw)

    @H.needs_owner_tools
    def test_a_key_not_listed_for_git_and_an_expired_key(self):
        only_sk = H.signers(os.path.join(self.tmp, "sk"), self.lines[1:])
        r = self.expect("not-verified", "sig-key", self.genuine, signers=only_sk)
        self.assertIn("not listed for git", r["why"])
        self.expect("not-verified", "sig-key", self.genuine, signers=only_sk, principal=PRINCIPAL, application=APP)
        file_only = [self.lines[0].replace('namespaces="git,', 'namespaces="')] + self.lines[1:]
        self.expect("not-verified", "sig-key", self.genuine, signers=H.signers(os.path.join(self.tmp, "fileonly"), file_only))
        self.expect("not-verified", "sig-namespace", self.genuine, signers=H.signers(os.path.join(self.tmp, "fileonly2"), file_only),
                    principal=PRINCIPAL, application=APP)
        expired = [self.lines[0].replace('namespaces="git,qargi-release-file/1"', 'namespaces="git",valid-before="20200101"')] + self.lines[1:]
        for kw in ({}, {"principal": PRINCIPAL, "application": APP}):
            with self.subTest(kw=kw):
                self.expect("not-verified", "sig-expired", self.genuine, signers=H.signers(os.path.join(self.tmp, "exp%d" % len(kw)), expired), **kw)
        self.expect("not-verified", "sig-namespace", self.tag(self.r, self.c, signer=self.signer(ns=O.NS_FILE)))

    @H.needs_owner_tools
    def test_the_object_is_the_tag_asked_for(self):
        other = self.commit(self.r)
        self.expect("not-verified", "object-target", self.genuine, target=other)
        self.expect("not-verified", "object-target", self.c, target=other)                 # a commit that is not the target
        self.expect("not-verified", "object-tag-name", self.genuine, tag_name="1.0.1")
        self.expect("not-verified", "object-target", self.tag(self.r, other), target=self.c)
        unsigned_elsewhere = self.tag(self.r, other, sign=False)
        self.expect("not-verified", "object-target", unsigned_elsewhere)                   # unsigned, but not a tag of the target either
        self.expect("not-verified", "object-type", self.write(self.r, "blob", b"data\n"))
        tree = self.git(self.r, "rev-parse", "HEAD^{tree}")
        self.expect("not-verified", "object-type", tree)
        of_tag = self.write(self.r, "tag", self.tag_bytes(self.genuine, header=b"object %s\ntype tag\ntag 1.0\ntagger %s" % (self.genuine.encode(), TAGGER)))
        self.expect("not-verified", "object-target", of_tag, target=self.genuine)

    @H.needs_owner_tools
    def test_a_signature_block_of_another_object(self):
        t = self.tag_bytes(self.c, name="2.0", message=b"release 2.0\n")
        borrowed = self.tag_bytes(self.c, sign=False) + t[t.index(b"-----BEGIN"):]          # a good signature, over another tag object
        self.expect("not-verified", "sig-invalid", self.write(self.r, "tag", borrowed))
        self.expect("not-verified", "sig-invalid", self.write(self.r, "tag", borrowed), principal=PRINCIPAL, application=APP)
        genuine = self.git(self.r, "cat-file", "tag", self.genuine).encode() + b"\n"
        sig = genuine[genuine.index(b"-----BEGIN"):]
        self.expect("not-verified", "sig-invalid", self.write(self.r, "tag", self.tag_bytes(self.c, message=b"another\n", sign=False) + sig))
        pgp = self.tag_bytes(self.c, sign=False) + b"-----BEGIN PGP SIGNATURE-----\n\nAAAA\n-----END PGP SIGNATURE-----\n"
        self.expect("not-verified", "object-sig", self.write(self.r, "tag", pgp))           # a signature block that is no SSH signature
        self.expect("not-verified", "object-sig", self.write(self.r, "tag", self.tag_bytes(self.c, message=b"see\n-----BEGIN SSH SIGNATURE-----\n")))
        self.expect("not-verified", "object-sig", self.write(self.r, "tag", genuine + sig[:-1]))
        garbled = self.tag_bytes(self.c, sign=False) + b"-----BEGIN SSH SIGNATURE-----\nAAAA\n-----END SSH SIGNATURE-----\n"
        r = self.state(self.write(self.r, "tag", garbled))
        self.assertEqual(r["state"], "not-verified")
        self.assertTrue(r["code"].startswith("sig-"), r)

    @H.needs_owner_tools
    def test_the_object_is_judged_before_the_signers_file(self):
        # a signature block on a host with no owner signers file: an object that is not the tag asked for, or a block that is no SSH signature,
        # does not verify (its exact code), never "no key in use"
        none = dict(signers=None, signers_refusal=self.missing())
        self.expect("no-key", "signers-missing", self.genuine, **none)                      # the genuine tag itself: no key in use
        self.expect("not-verified", "object-target", self.genuine, target=self.commit(self.r), **none)
        self.expect("not-verified", "object-tag-name", self.genuine, tag_name="2.0", **none)
        pgp = self.tag_bytes(self.c, sign=False) + b"-----BEGIN PGP SIGNATURE-----\n\nAAAA\n-----END PGP SIGNATURE-----\n"
        self.expect("not-verified", "object-sig", self.write(self.r, "tag", pgp), **none)
        garbled = self.tag_bytes(self.c, sign=False) + b"-----BEGIN SSH SIGNATURE-----\nAAAA\n-----END SSH SIGNATURE-----\n"
        self.expect("not-verified", "sig-malformed", self.write(self.r, "tag", garbled), **none)    # the parser's code

    @H.needs_owner_tools
    def test_replace_objects_do_not_substitute(self):
        forged = self.tag(self.r, self.c, message=b"a forged release\n", sign=False)
        self.git(self.r, "replace", forged, self.genuine)
        self.git(self.r, "config", "core.useReplaceRefs", "true")
        self.git(self.r, "update-ref", "refs/replace/" + self.c, self.genuine)              # a commit replaced by a signed tag object
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.pop("GIT_NO_REPLACE_OBJECTS", None)
        os.environ.update(GIT_DIR=self.gd, GIT_REPLACE_REF_BASE="refs/replace/", GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.useReplaceRefs",
                          GIT_CONFIG_VALUE_0="true")
        self.assertIn(b"release 1.0", self.git(self.r, "cat-file", "tag", forged).encode())    # plain git reads the replacement
        self.expect("unsigned", "annotated", forged)
        self.expect("unsigned", "lightweight", self.c)
        self.git(self.r, "replace", "-d", forged)
        self.git(self.r, "replace", self.genuine, forged)
        self.expect("signed", None, self.genuine)

    @H.needs_owner_tools
    def test_odd_tag_names(self):
        for name in (".1", "_1", "-1", "a..b", "1.0\n", "1.0 ", "1.0\x00", "\x1b[31m1.0", "", "x" * 300, "1.0/../x", None, 1):
            with self.subTest(name=name):
                r = self.expect("not-checked", "usage", self.genuine, tag_name=name)
                self.assertIsNone(r["object_type"])                                    # refused before any read
        odd = b"1.0\x1b[31m"
        t = self.write(self.r, "tag", self.tag_bytes(self.c, header=b"object %s\ntype commit\ntag %s\ntagger %s" % (self.c.encode(), odd, TAGGER)))
        r = self.expect("not-verified", "object-tag-name", t)
        self.assertNotIn("\x1b", r["why"])
        self.expect("not-checked", "usage", self.c, tag_name="_light")                       # the rule holds for a lightweight tag too

    @H.needs_owner_tools
    def test_not_checked(self):
        for oid in ("HEAD", "refs/tags/1.0", self.genuine[:12], self.genuine.upper(), None):
            with self.subTest(oid=oid):
                self.assertIsNone(self.expect("not-checked", "usage", oid)["oid"])
        self.expect("not-checked", "usage", self.genuine, target=self.c[:12])
        self.expect("not-checked", "usage", self.genuine, git_dir="relative/.git")
        self.expect("not-checked", "usage", self.genuine, signers=None)
        self.expect("not-checked", "usage", self.genuine, signers_refusal=O.OwnerSigError("signers-missing", "none"))
        self.expect("not-checked", "usage", self.genuine, application=APP)
        self.expect("not-checked", "usage", self.genuine, principal="*")
        self.expect("not-checked", "usage", self.genuine, signers="a file")
        self.expect("not-checked", "object-read", "0" * 40)
        self.expect("not-checked", "object-read", self.genuine, git_dir=os.path.join(self.tmp, "nowhere", ".git"))
        self.expect("not-checked", "object-trust", self.genuine, signers=H.signers(os.path.join(self.r, "trust"), self.lines))
        self.expect("not-checked", "object-trust", self.genuine, keygen=os.path.join(self.r, "ssh-keygen"))
        self.expect("not-checked", "keygen-missing", self.genuine, keygen=os.path.join(self.tmp, "no-keygen"))
        sha256 = self.repo("sha256", name="r256")
        t256 = self.tag(sha256, self.head(sha256))
        self.expect("not-checked", "usage", t256, git_dir=os.path.join(sha256, ".git"))                       # a 40-digit target in sha256
        saved = O._read_object
        self.addCleanup(setattr, O, "_read_object", saved)
        O._read_object = lambda *a: 1 / 0
        r = self.expect("not-checked", "error", self.genuine)
        self.assertIn("ZeroDivisionError", r["why"])

    @H.needs_owner_tools
    def test_one_read_of_the_object(self):
        calls = []
        saved = O._read_object
        self.addCleanup(setattr, O, "_read_object", saved)
        O._read_object = lambda *a: calls.append(a[2]) or saved(*a)
        self.assertEqual(O.tag_state(self.gd, self.genuine, "1.0", self.c, signers=self.signers)["state"], "signed")
        self.assertEqual(calls, [self.genuine])



class Commands(Base):
    """lib/release_sign.py tag-state and signing-state through main(argv, trust=...): one JSON line, exit 0 for every state, 1 for a wrong call; the
    owner signers file read at the scratch root the test gives by function argument; owner_of()'s ValueError caught."""

    def setUp(self):
        super().setUp()
        self.r = self.repo()
        self.gd = os.path.join(self.r, ".git")
        self.c = self.head(self.r)
        self.signing(self.r, "tag", "-s", "-m", "release 1.0", "1.0", self.c)
        self.genuine = self.git(self.r, "rev-parse", "refs/tags/1.0")
        self.n = 0
        self.home_dir = os.path.join(self.trust, "qargi-home")

    def run_main(self, argv, root=None, home=None):
        import contextlib, io
        out, err = io.StringIO(), io.StringIO()
        root = root or self.trust
        trust = {"root": root, "home": home or os.path.join(root, "qargi-home"), "root_uid": os.geteuid()}
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = RS.main(argv, trust=trust)
        lines = out.getvalue().splitlines()
        if rc == 0:
            self.assertEqual(len(lines), 1, out.getvalue())
            return rc, json.loads(lines[0]), err.getvalue()
        self.assertEqual(out.getvalue(), "")
        return rc, None, err.getvalue()

    def answers(self, **doc):
        self.n += 1
        af = os.path.join(self.tmp, "answers-%d.json" % self.n)
        with open(af, "w") as f:
            json.dump(doc, f)
        return af

    def tag_state(self, oid, tag="1.0", target=None, af=None, **kw):
        argv = ["tag-state", "--repo", self.r, "--git-dir", self.gd, "--oid", oid, "--tag", tag, "--target", target or self.c]
        rc, doc, err = self.run_main(argv + (["--af", af] if af else []), **kw)
        self.assertEqual(rc, 0, err)
        return doc

    @H.needs_owner_tools
    def test_tag_state(self):
        doc = self.tag_state(self.genuine)
        self.assertEqual((doc["state"], doc["principal_from"], doc["receipt"]["principal"], doc["signers_path"], doc["unprotected"]),
                         ("signed", "line", PRINCIPAL, os.path.join(self.home_dir, "owner_signers"), True))
        owner = {"principal": PRINCIPAL, "application": APP}
        self.assertEqual(self.tag_state(self.genuine, af=self.answers(owner=owner))["principal_from"], "given")
        self.assertEqual(self.tag_state(self.genuine, af=self.answers(owner=owner, release={"tag_sign": False}))["principal_from"], "given")
        for af in (self.answers(owner={"principal": PRINCIPAL}), self.answers(release={}), os.path.join(self.tmp, "absent.json")):
            with self.subTest(af=af):                                               # owner_of() refuses: the principal of the line
                self.assertEqual(self.tag_state(self.genuine, af=af)["principal_from"], "line")
        doc = self.tag_state(self.genuine, af=self.answers(owner={"principal": "someone@test.invalid", "application": APP}))
        self.assertEqual((doc["state"], doc["code"]), ("no-key", "no-git-key"))
        sk = self.tag(self.r, self.c, signer=self.signer("ske"))
        self.assertEqual(self.tag_state(sk)["application_checked"], False)
        self.assertEqual(self.tag_state(sk, af=self.answers(owner=owner))["application_checked"], True)
        doc = self.tag_state(sk, af=self.answers(owner={"principal": PRINCIPAL, "application": "ssh:other"}))
        self.assertEqual((doc["state"], doc["code"]), ("not-verified", "sig-application"))
        self.assertEqual((self.tag_state(self.c)["state"], self.tag_state(self.c)["code"]), ("unsigned", "lightweight"))
        doc = self.tag_state(self.genuine, target=self.commit(self.r))
        self.assertEqual((doc["state"], doc["code"]), ("not-verified", "object-target"))
        doc = self.tag_state(self.genuine, tag="_1.0")
        self.assertEqual((doc["state"], doc["code"]), ("not-checked", "usage"))

    @H.needs_owner_tools
    def test_tag_state_and_the_signers_file(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(os.path.join(empty, "qargi-home"))
        os.chmod(empty, 0o755)
        doc = self.tag_state(self.genuine, root=empty)
        self.assertEqual((doc["state"], doc["code"], doc["signers_path"]), ("no-key", "signers-missing", None))
        self.assertEqual(self.tag_state(self.tag(self.r, self.c, sign=False), root=empty)["state"], "unsigned")
        doc = self.tag_state(self.genuine, target=self.commit(self.r), root=empty)         # the object is judged before the signers file
        self.assertEqual((doc["state"], doc["code"]), ("not-verified", "object-target"))
        twice = os.path.join(self.tmp, "twice")
        try:
            H.signers(twice, self.lines + [self.lines[0].replace(PRINCIPAL, "again@test.invalid")])
        except O.OwnerSigError:
            pass
        doc = self.tag_state(self.genuine, root=twice)
        self.assertEqual((doc["state"], doc["code"]), ("no-key", "signers-grammar"))
        system = os.path.join(self.tmp, "system")
        etc = os.path.join(system, "etc", "qargi")
        os.makedirs(etc)
        for d in (system, os.path.join(system, "etc"), etc):
            os.chmod(d, 0o755)
        with open(os.path.join(etc, "owner_signers"), "w") as f:
            f.write("\n".join(self.lines) + "\n")
        os.chmod(os.path.join(etc, "owner_signers"), 0o644)
        doc = self.tag_state(self.genuine, root=system)
        self.assertEqual((doc["state"], doc["signers_path"], doc["unprotected"]), ("signed", os.path.join(etc, "owner_signers"), False))
        self.assertNotIn("not protected", doc["why"])

    def test_a_wrong_call_exits_1(self):
        base = ["tag-state", "--repo", self.r, "--git-dir", self.gd, "--oid", self.genuine, "--tag", "1.0", "--target", self.c]
        for argv in (base[:-2], base + ["--extra", "x"], base + ["--af"], ["tag-state"], ["signing-state", "--repo", self.r],
                     ["signing-state", "--af", self.answers(), "--repo", self.r, "--json"],
                     ["signing-state", "--af", os.path.join(self.tmp, "absent.json"), "--repo", self.r]):
            with self.subTest(argv=argv[:1] + argv[-2:]):
                rc, _, err = self.run_main(argv)
                self.assertEqual(rc, 1)
                self.assertTrue(err.startswith("qargi: "), err)

    def test_a_failure_of_the_helper_is_not_checked(self):
        saved = O.tag_state
        self.addCleanup(setattr, O, "tag_state", saved)
        O.tag_state = lambda *a, **kw: 1 / 0
        doc = self.tag_state(self.genuine)
        self.assertEqual((doc["state"], doc["code"], doc["receipt"]), ("not-checked", "error", None))
        self.assertEqual(set(doc), KEYS)

    def signing_state(self, af, **kw):
        rc, doc, err = self.run_main(["signing-state", "--af", af, "--repo", self.r], **kw)
        self.assertEqual(rc, 0, err)
        self.assertEqual(set(doc), {"tag_sign", "principal", "signers_path", "unprotected", "listed", "keys", "code", "why"})
        return doc

    def counts(self, doc):
        return doc["listed"], doc["keys"], doc["code"]

    def test_signing_state(self):
        owner = {"principal": PRINCIPAL, "application": APP}
        doc = self.signing_state(self.answers(owner=owner, release={"tag_sign": True}))
        self.assertEqual((doc["tag_sign"], doc["principal"], doc["unprotected"]) + self.counts(doc), (True, PRINCIPAL, True, 3, 3, None))
        self.assertIn("lists 3 keys for git for %s accepted now" % PRINCIPAL, doc["why"])
        self.assertNotIn("listed", doc["why"])
        doc = self.signing_state(self.answers(owner={"principal": PRINCIPAL, "application": "ssh:other"}, release={"tag_sign": True}))
        self.assertEqual(self.counts(doc), (3, 1, None))                            # only the software key: the sk keys are of another application
        self.assertIn("lists 1 key for git for %s accepted now, of 3 listed" % PRINCIPAL, doc["why"])
        doc = self.signing_state(self.answers(owner={"principal": "someone@test.invalid", "application": APP}, release={"tag_sign": True}))
        self.assertEqual(self.counts(doc), (0, 0, "no-git-key"))
        doc = self.signing_state(self.answers(release={"tag_sign": "true"}))
        self.assertEqual((doc["tag_sign"], doc["principal"]) + self.counts(doc), (False, None, 3, 3, None))
        self.assertIn("for any principal", doc["why"])
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(os.path.join(empty, "qargi-home"))
        os.chmod(empty, 0o755)
        doc = self.signing_state(self.answers(owner=owner, release={"tag_sign": True}), root=empty)
        self.assertEqual((doc["tag_sign"], doc["signers_path"]) + self.counts(doc), (True, None, 0, 0, "signers-missing"))
        files_only = [ln.replace('namespaces="git,qargi-release-file/1"', 'namespaces="qargi-release-file/1"') for ln in self.lines]
        H.signers(os.path.join(self.tmp, "files-only"), files_only)                  # keys for release files only: none for git
        for af in (self.answers(owner=owner), self.answers()):
            with self.subTest(af=af):
                doc = self.signing_state(af, root=os.path.join(self.tmp, "files-only"))
                self.assertEqual(self.counts(doc), (0, 0, "no-git-key"))

    @H.needs_owner_tools
    def test_lines_for_git_that_are_not_accepted_now(self):
        # listed for git, none accepted now: no-key-accepted, where tag-state reads an existing tag on such lines as does not verify
        owner = {"principal": PRINCIPAL, "application": APP}
        later = [ln.replace('namespaces="git,qargi-release-file/1"', 'namespaces="git",valid-before="20200101"') for ln in self.lines]
        expired = os.path.join(self.tmp, "expired")
        H.signers(expired, later)
        for af in (self.answers(owner=owner), self.answers()):
            with self.subTest(af=af):
                doc = self.signing_state(af, root=expired)
                self.assertEqual(self.counts(doc), (3, 0, "no-key-accepted"))
                self.assertIn("lists 3 keys for git", doc["why"])
                self.assertIn("none accepted now (line 1: valid-before 20200101 has passed; line 2: ", doc["why"])
                state = self.tag_state(self.genuine, af=af, root=expired)
                self.assertEqual((state["state"], state["code"]), ("not-verified", "sig-expired"))
        doc = self.signing_state(self.answers(owner={"principal": PRINCIPAL, "application": "ssh:other"}), root=self.sk_only())
        self.assertEqual(self.counts(doc), (2, 0, "no-key-accepted"))                # sk keys of another application
        self.assertIn("is not owner.application (ssh:other)", doc["why"])
        doc = self.signing_state(self.answers(owner={"principal": "someone@test.invalid", "application": APP}), root=expired)
        self.assertEqual(self.counts(doc), (0, 0, "no-git-key"))                     # tag-state's no-git-key too
        state = self.tag_state(self.genuine, af=self.answers(owner={"principal": "someone@test.invalid", "application": APP}), root=expired)
        self.assertEqual((state["state"], state["code"]), ("no-key", "no-git-key"))

    def sk_only(self):
        root = os.path.join(self.tmp, "sk-only")
        H.signers(root, self.lines[1:])
        return root

    def test_a_failure_of_signing_state_gives_no_count(self):
        saved = O.signers_status
        self.addCleanup(setattr, O, "signers_status", saved)
        O.signers_status = lambda *a, **kw: 1 / 0
        doc = self.signing_state(self.answers(owner={"principal": PRINCIPAL, "application": APP}))
        self.assertEqual((doc["signers_path"], doc["unprotected"]) + self.counts(doc), (None, None, None, None, "error"))
        self.assertIn("ZeroDivisionError", doc["why"])


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""lib/owner_sig.py sign(): the owner signing helper of release sign-tag, release file signing and grant issue (design section 4), and
accept(): the same checks without the terminal and the key file, for a signature the owner made elsewhere from a request.

  keytool        ssh-keygen only from the fixed system list, root's file in root's directories, never from PATH or a variable; the first
                 that exists is the one (no fallback past an unsafe one)
  context        refused in a member run, under QARGI_NESTED or QARGI_ACTOR, outside the installed tool root (a checkout under test never
                 signs, with the live context too) and without a terminal; nothing is shown or run before these hold
  environment    the key tool runs with an environment built from nothing (no agent, askpass, provider, helper, LD_* or GIT_* variable),
                 on private copies of the key file and the payload, after the display was written
  software       a software key is passphrase-encrypted, mode 0600, one link, outside work trees, run directories and qargi directories,
                 not an automated key, listed and live, never for a grant
  display        what is signed, from the exact bytes: tag and commit headers, file name and digest, grant record, the caller's context,
                 control characters escaped; a payload that is not what the namespace signs is refused
  outcomes       a failing tool, no signature, another key's signature, a signature over other bytes
  sk             sk-ed25519 and sk-ecdsa key files (the fixed vectors of tests/sk_forge.py answered by a stand-in: no device), the flags of
                 the namespace required after signing, the grant application, distinctness
  accept         a signature made by plain `ssh-keygen -Y sign` on the payload file is taken in and is the very signature and receipt
                 sign() gives (origin request), and the tag object of payload and armour verifies by its id; CRLF and blank lines are
                 armoured again; wrong namespace, unlisted key, sk signatures without the PIN or touch flag (the forged vectors), other
                 bytes, an oversized file and two armours refused; a member run, a nested call, a coordinator and a checkout refused
                 before the signature is read; no terminal, no key file, no environment of the module's own; describe() with no key
  sign-on-host   lib/release_sign.py sign-tag and sign-list under the owner answer owner.signing request: sign-on-host-off before the key,
                 the display or the key tool; absent, they go on; one reader of the answer (gated_answers owner_policy)
 with the real ssh-keygen and an encrypted test key: the display comes before the passphrase prompt,
                 the passphrase is typed at the terminal, a wrong one signs nothing; a fake ssh-keygen first on PATH and the agent and
                 askpass variables of the caller are not used
The seam is tests/owner_sig_harness.py (an owner_sig.SignContext passed as an argument). Offline; needs the real ssh-keygen (a bootstrap
tool); no agent, ~/.ssh or device is used. Run: python3 tests/test_owner_sign.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import datetime, hashlib, json, os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import owner_sig_harness as H  # noqa: E402
import release_sign as RS  # noqa: E402  (lib/, on the path through the harness)

O = H.O
with open(os.path.join(HERE, "fixtures", "owner-sig", "vectors.json")) as _f:
    VEC = json.load(_f)
MESSAGE = VEC["message"].encode("ascii")
PRINCIPAL = VEC["principal"]
APP = VEC["applications"]
VKEYS = VEC["keys"]
V = {v["name"]: v for v in VEC["vectors"]}
UID = os.geteuid()
NOW = datetime.datetime(2026, 12, 12, 12, 0, 0, tzinfo=datetime.timezone.utc)
SW_NS = "git,qargi-release-file/1"
SK_NS = "git,qargi-release-file/1,qargi-grant/1"
FILE_PAYLOAD = b"the bytes of a release file\n"
OID = "0123456789abcdef0123456789abcdef01234567"

# the test keys, made once (each encrypted key costs a bcrypt round): an encrypted owner key and its unencrypted twin (the stand-in signs
# with it), an unencrypted key, another encrypted key and its twin
FIX = tempfile.mkdtemp(prefix="owner-sign-keys.")
KEY, KEY_PUB = H.software_key(FIX)
TWIN = H.decrypted_copy(KEY, os.path.join(FIX, "owner.twin"))
PLAIN, PLAIN_PUB = H.software_key(FIX, passphrase="", name="plain")
OTHER, OTHER_PUB = H.software_key(FIX, name="other")
OTHER_TWIN = H.decrypted_copy(OTHER, os.path.join(FIX, "other.twin"))


def sw_line(pub=KEY_PUB, ns=SW_NS, principal=PRINCIPAL, extra=""):
    return '%s namespaces="%s"%s %s owner' % (principal, ns, extra, pub)


def sk_line(name, ns=SK_NS):
    return '%s namespaces="%s" %s %s' % (PRINCIPAL, ns, VKEYS[name]["public"], name)


def tag(target=OID, name="1.2.3", tagger="Owner <owner@test.invalid> 1765540800 +0000", message="1.2.3\n\nthe release\n"):
    return ("object %s\ntype commit\ntag %s\ntagger %s\n\n%s" % (target, name, tagger, message)).encode("utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="owner-sign.")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.keys = self.mkdir("keys")
        self.key = self.copy_key(KEY, os.path.join(self.keys, "owner"))
        self.display = os.path.join(self.root, "display")
        self.out = open(self.display, "w")
        self.addCleanup(self.out.close)
        self.tool = H.StandIn(self.mkdir("tool"), display=self.display).twin(TWIN)
        self.n = 0

    def mkdir(self, *parts, mode=0o700):
        p = os.path.join(self.root, *parts)
        os.makedirs(p, exist_ok=True)
        os.chmod(p, mode)
        return p

    def copy_key(self, src, dest, mode=0o600):
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(src, dest)
        os.chmod(dest, mode)
        return dest

    def signers(self, lines=None):
        self.n += 1
        return H.signers(self.mkdir("signers-%d" % self.n, mode=0o755), lines or [sw_line()])

    def ctx(self, **kv):
        kv.setdefault("keygen", self.tool.path)
        kv.setdefault("out", self.out)
        return H.context(**kv)

    def sign(self, key=None, namespace=O.NS_FILE, payload=FILE_PAYLOAD, lines=None, ctx=None, **kw):
        kw.setdefault("automated", ())
        kw.setdefault("environ", {})
        kw.setdefault("now", NOW)
        if namespace == O.NS_FILE:
            kw.setdefault("name", "release-1.2.3.tar.gz")
        s = kw.pop("signers", None) or self.signers(lines)
        return O.sign(self.key if key is None else key, namespace, payload, signers=s, principal=kw.pop("principal", PRINCIPAL),
                      context=ctx or self.ctx(), **kw)

    def refused(self, code, fn, *a, **kw):
        with self.assertRaises(O.OwnerSigError) as cm:
            fn(*a, **kw)
        self.assertEqual(cm.exception.code, code, str(cm.exception))
        return str(cm.exception)

    def nothing_signed(self):
        self.assertIsNone(self.tool.record(), "the key tool was asked to sign")

    def nothing_shown(self):
        self.out.flush()
        with open(self.display) as f:
            self.assertEqual(f.read(), "", "the display was written")

    def shown(self):
        self.out.flush()
        with open(self.display) as f:
            return f.read()


# ---- the key tool -------------------------------------------------------------------------------------------------

class KeyTool(Base):
    def first_system(self):
        found = [c for c in O.SYSTEM_KEYGEN if os.path.lexists(c)]
        self.assertTrue(found, "no ssh-keygen in %s" % (O.SYSTEM_KEYGEN,))
        return found[0]

    @H.needs_owner_tools
    def test_the_system_tool(self):
        p = O.system_keygen()
        self.assertEqual(p, os.path.realpath(self.first_system()))
        st = os.stat(p)
        self.assertEqual(st.st_uid, 0)
        self.assertFalse(st.st_mode & 0o022)
        self.assertEqual(O.KEYGEN, p)
        self.assertIsNone(O.KEYGEN_REFUSAL)

    @H.needs_owner_tools
    def test_not_from_path_or_a_variable(self):
        d = self.mkdir("bin", mode=0o755)
        fake = os.path.join(d, "ssh-keygen")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        os.chmod(fake, 0o755)
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
        os.environ["QARGI_OWNER_KEYGEN"] = fake
        self.assertEqual(shutil.which("ssh-keygen"), fake)
        self.assertEqual(O.system_keygen(), os.path.realpath(self.first_system()))
        self.assertEqual(O._resolve_keygen()[0], os.path.realpath(self.first_system()))

    def test_no_environment_seam_in_the_code(self):
        root = os.path.dirname(HERE)
        for top in ("lib", "bin"):
            for dirpath, _, files in os.walk(os.path.join(root, top)):
                for n in files:
                    with open(os.path.join(dirpath, n), "rb") as f:
                        self.assertNotIn(b"QARGI_OWNER_KEYGEN", f.read(), os.path.join(dirpath, n))
        with open(O.__file__) as f:
            src = f.read()
        # the module reads no environment of its own: the caller's is sign()'s argument environ (QARGI_NESTED, QARGI_ACTOR, TERM)
        self.assertNotIn("os.environ", src)
        self.assertNotIn("getenv", src)
        self.assertNotIn("shutil.which", src)

    def test_missing(self):
        msg = self.refused("keygen-missing", O.system_keygen, (os.path.join(self.root, "a"), os.path.join(self.root, "b")))
        self.assertIn("never from PATH", msg)

    @H.needs_owner_tools
    def test_a_missing_candidate_is_skipped(self):
        self.assertEqual(O.system_keygen((os.path.join(self.root, "none"), self.first_system())), os.path.realpath(self.first_system()))

    def test_no_fallback_past_an_unsafe_one(self):
        fake = os.path.join(self.mkdir("bin", mode=0o755), "ssh-keygen")
        shutil.copyfile(self.first_system(), fake)
        os.chmod(fake, 0o755)
        msg = self.refused("keygen-unsafe", O.system_keygen, (fake, self.first_system()))
        self.assertIn("owned by uid %d" % UID, msg)

    def test_a_link_from_a_user_directory(self):
        link = os.path.join(self.mkdir("bin", mode=0o755), "ssh-keygen")
        os.symlink(self.first_system(), link)
        self.refused("keygen-unsafe", O.system_keygen, (link,))

    def test_the_owner_is_checked(self):
        if UID == 0:
            self.skipTest("runs as root")
        self.refused("keygen-unsafe", O.system_keygen, (self.first_system(),), root_uid=UID)

    def test_modes(self):
        p = os.path.join(self.root, "tool-file")
        with open(p, "w") as f:
            f.write("x")
        for mode, ok in ((0o755, True), (0o775, False), (0o757, False), (0o700, True)):
            os.chmod(p, mode)
            if ok:
                O._root_owned(p, "the key tool", UID)
            else:
                self.refused("keygen-unsafe", O._root_owned, p, "the key tool", UID)
        self.refused("keygen-unsafe", O._root_owned, os.path.join(self.root, "none"), "the key tool", UID)

    def test_usage(self):
        self.refused("usage", O.system_keygen, ("ssh-keygen",))
        self.refused("usage", O.system_keygen, ("/usr/bin/../bin/ssh-keygen",))

    def test_verify_reports_the_refusal_of_import(self):
        s = self.signers([sk_line("ske-owner")])
        saved = O.KEYGEN, O.KEYGEN_REFUSAL
        self.addCleanup(lambda: setattr(O, "KEYGEN", saved[0]) or setattr(O, "KEYGEN_REFUSAL", saved[1]))
        O.KEYGEN, O.KEYGEN_REFUSAL = None, O.OwnerSigError("keygen-unsafe", "the key tool /x is owned by uid 5, not 0")
        msg = self.refused("keygen-unsafe", O.verify, MESSAGE, V["ske-owner-file-05"]["armored"], signers=s, principal=PRINCIPAL,
                           namespace=O.NS_FILE, application=APP["owner"], now=NOW)
        self.assertIn("at import", msg)


# ---- the context ---------------------------------------------------------------------------------------------------

class Context(Base):
    def test_each_refusal_before_anything_is_shown_or_run(self):
        elsewhere = self.mkdir("elsewhere")
        cases = [({"member_run": True}, {}, "sign-context", "member run"),
                 ({}, {"QARGI_NESTED": "1"}, "sign-context", "QARGI_NESTED"),
                 ({}, {"QARGI_ACTOR": "lead-a"}, "sign-context", "QARGI_ACTOR"),
                 ({"installed_root": None}, {}, "sign-checkout", "no installed tool root"),
                 ({"installed_root": elsewhere}, {}, "sign-checkout", "never runs from a checkout"),
                 ({"tool_root": elsewhere}, {}, "sign-checkout", "never runs from a checkout"),
                 ({"terminal": False}, {}, "sign-terminal", "not a terminal"),
                 ({"member_run": True, "terminal": False, "installed_root": None}, {"QARGI_NESTED": "1"}, "sign-context", "member run"),
                 ({"terminal": False, "installed_root": None}, {"QARGI_ACTOR": "lead-a"}, "sign-context", "QARGI_ACTOR")]
        for fields, environ, code, words in cases:
            with self.subTest(fields=fields, environ=environ):
                msg = self.refused(code, self.sign, ctx=self.ctx(**fields), environ=environ)
                self.assertIn(words, msg)
                self.nothing_signed()
                self.nothing_shown()

    def test_a_linked_tool_root_is_the_same_root(self):
        link = os.path.join(self.root, "tool-link")
        os.symlink(H.REPO, link)
        _, receipt = self.sign(ctx=self.ctx(tool_root=link))
        self.assertTrue(receipt["software_key"])

    def test_the_live_context_of_a_checkout_never_signs(self):
        # this test runs from a checkout (no install record in the hermetic configuration, or a member run): refused, whatever the key
        s = self.signers()
        msg = self.refused_any(("sign-context", "sign-checkout"), O.sign, self.key, O.NS_FILE, FILE_PAYLOAD, signers=s, principal=PRINCIPAL,
                               automated=(), environ=os.environ, name="f")
        self.assertTrue(msg)

    def refused_any(self, codes, fn, *a, **kw):
        with self.assertRaises(O.OwnerSigError) as cm:
            fn(*a, **kw)
        self.assertIn(cm.exception.code, codes, str(cm.exception))
        return str(cm.exception)

    def test_the_live_context(self):
        c = O.SignContext.live()
        self.assertEqual(c.tool_root, H.REPO)
        self.assertIsNone(c.keygen)
        self.assertFalse(hasattr(c, "environ"))
        self.assertEqual(c.uid, os.geteuid())
        self.assertIs(c.out, sys.stderr)
        self.assertEqual(c.terminal, O._has_terminal())
        for k in ("QARGI_CONF", "QARGI_STATE"):
            self.assertIn(os.environ[k], c.qargi_dirs)
        self.assertIn(H.REPO, c.qargi_dirs)

    def test_no_terminal_is_seen(self):
        code = "import sys; sys.path.insert(0, sys.argv[1]); import owner_sig as O; print(O._has_terminal())"
        out = subprocess.run([sys.executable, "-I", "-c", code, os.path.join(H.REPO, "lib")], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, start_new_session=True, check=True).stdout.strip()
        self.assertEqual(out, "False")

    def test_fields(self):
        self.refused("usage", O.SignContext, tool_root=H.REPO)
        fields = {k: None for k in O.SignContext.FIELDS}
        fields["extra"] = 1
        self.refused("usage", O.SignContext, **fields)
        self.refused("usage", self.sign, ctx="a context")
        self.refused("usage", self.sign, environ=None)
        with self.assertRaises(TypeError):
            O.sign(self.key, O.NS_FILE, FILE_PAYLOAD, signers=self.signers(), principal=PRINCIPAL, automated=(), name="f",
                   context=self.ctx())                                          # the caller's environment is never left out by accident


# ---- the environment and the arguments of the key tool --------------------------------------------------------------

class Environment(Base):
    def test_minimal_environment_and_private_copies(self):
        dirty = {"SSH_AUTH_SOCK": "/nonexistent/agent", "SSH_ASKPASS": "/nonexistent/askpass", "SSH_ASKPASS_REQUIRE": "force",
                 "SSH_SK_PROVIDER": "/nonexistent/provider.so", "SSH_SK_HELPER": "/nonexistent/helper", "LD_PRELOAD": "/nonexistent/x.so",
                 "LD_LIBRARY_PATH": "/nonexistent", "GIT_DIR": "/nonexistent", "DISPLAY": ":0", "QARGI_OWNER_KEYGEN": "/nonexistent/k",
                 "PATH": "/nonexistent/bin:/usr/bin:/bin", "HOME": "/nonexistent/home", "TERM": "xterm-256color"}
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.update(dirty)
        armored, receipt = self.sign(environ=os.environ)
        rec = self.tool.record()
        env = rec["env"]
        self.assertEqual(sorted(env), ["HOME", "LANG", "LC_ALL", "PATH", "TERM", "TZ"])
        self.assertEqual(env["PATH"], "/usr/bin:/bin")
        self.assertEqual((env["LANG"], env["LC_ALL"], env["TZ"], env["TERM"]), ("C", "C", "UTC", "xterm-256color"))
        self.assertEqual(env["HOME"], rec["cwd"])
        self.assertEqual(rec["cwd_mode"], 0o700)
        self.assertEqual(rec["argv"], ["-Y", "sign", "-f", os.path.join(rec["cwd"], "key"), "-n", O.NS_FILE,
                                       os.path.join(rec["cwd"], "payload")])
        with open(self.key, "rb") as f:
            self.assertEqual(rec["key"].encode("latin-1"), f.read())
        self.assertEqual(rec["key_mode"], 0o600)
        self.assertEqual(rec["payload"].encode("latin-1"), FILE_PAYLOAD)
        self.assertFalse(os.path.exists(rec["cwd"]), "the private directory is removed")
        self.assertTrue(armored.startswith(O.BEGIN.encode("ascii")))
        self.assertEqual(receipt["message_sha256"], hashlib.sha256(FILE_PAYLOAD).hexdigest())

    def test_a_term_that_is_not_a_name(self):
        for environ in ({"TERM": "xterm\x1b]0;title\x07"}, {"TERM": ""}, {}):
            with self.subTest(environ=environ):
                self.sign(environ=environ)
                self.assertEqual(self.tool.record()["env"]["TERM"], "dumb")

    def test_the_display_is_written_before_the_tool_runs(self):
        self.sign(lines=None, name="release-1.2.3.tar.gz")
        before = self.tool.record()["display"]
        self.assertIn("qargi: an owner signature is asked for", before)
        self.assertIn("file        release-1.2.3.tar.gz", before)
        self.assertIn(hashlib.sha256(FILE_PAYLOAD).hexdigest(), before)
        self.assertIn("key file    %s" % self.key, before)
        self.assertIn(O.SOFTWARE_NOTE, before)


# ---- software owner keys (R13) --------------------------------------------------------------------------------------

class SoftwareKey(Base):
    def test_signs_and_the_signature_verifies(self):
        s = self.signers()
        armored, receipt = self.sign(signers=s)
        self.assertTrue(receipt["software_key"])
        self.assertEqual(receipt["note"], O.SOFTWARE_NOTE)
        self.assertEqual(receipt["namespace"], O.NS_FILE)
        self.assertEqual(receipt["signers_sha256"], s.sha256)
        again = O.verify(FILE_PAYLOAD, armored, signers=s, principal=PRINCIPAL, namespace=O.NS_FILE, now=NOW, keygen=H.REAL_KEYGEN)
        self.assertEqual(again["key_fingerprint"], receipt["key_fingerprint"])
        self.refused("sig-invalid", O.verify, FILE_PAYLOAD + b"x", armored, signers=s, principal=PRINCIPAL, namespace=O.NS_FILE, now=NOW,
                     keygen=H.REAL_KEYGEN)

    def test_a_tag_object(self):
        payload = tag()
        armored, receipt = self.sign(namespace=O.NS_GIT, payload=payload, git_object=True,
                                     lines=None, name=None)
        self.assertEqual(receipt["namespace"], O.NS_GIT)
        shown = self.shown()
        for words in ("tag object", "object    " + OID, "type      commit", "tag       1.2.3", "tagger    Owner <owner@test.invalid>",
                      "message   1.2.3 (3 lines)"):
            self.assertIn(words, shown)
        self.tool.clear()
        self.refused("sig-reserved", self.sign, namespace=O.NS_GIT, payload=payload)
        self.nothing_signed()

    def test_not_passphrase_encrypted(self):
        key = self.copy_key(PLAIN, os.path.join(self.keys, "plain"))
        msg = self.refused("owner-key-unprotected", self.sign, key=key, lines=[sw_line(PLAIN_PUB)])
        self.assertIn("not passphrase-encrypted", msg)
        self.nothing_signed()
        self.nothing_shown()

    def test_modes(self):
        for mode, ok in ((0o600, True), (0o400, True), (0o640, False), (0o604, False), (0o620, False)):
            with self.subTest(mode=oct(mode)):
                os.chmod(self.key, mode)
                self.tool.clear()
                if ok:
                    self.assertTrue(self.sign()[1]["software_key"])
                else:
                    self.refused("owner-key-unprotected", self.sign)
                    self.nothing_signed()

    def test_a_second_link(self):
        os.link(self.key, os.path.join(self.root, "second"))
        msg = self.refused("owner-key-unprotected", self.sign)
        self.assertIn("2 links", msg)
        self.nothing_signed()

    def git_init(self, path, *args):
        subprocess.run(["git", "init", "-q"] + list(args) + [path], check=True, stdin=subprocess.DEVNULL)
        return os.path.realpath(path)

    def test_inside_a_work_tree(self):
        repo = self.git_init(os.path.join(self.root, "repo"))
        linked = self.mkdir("linked")
        with open(os.path.join(linked, ".git"), "w") as f:
            f.write("gitdir: %s/.git/worktrees/linked\n" % repo)
        bare = self.git_init(os.path.join(self.root, "bare.git"), "--bare")
        cases = [(os.path.join(repo, "deep", "dir", "owner"), "git work tree %s" % repo),
                 (os.path.join(repo, ".git", "owner"), "git repository %s/.git" % repo),
                 (os.path.join(linked, "owner"), "git work tree %s" % os.path.realpath(linked)),
                 (os.path.join(bare, "owner"), "git repository %s" % bare)]
        for path, words in cases:
            with self.subTest(path=path):
                key = self.copy_key(KEY, path)
                msg = self.refused("owner-key-unprotected", self.sign, key=key)
                self.assertIn(words, msg)
                self.nothing_signed()

    def test_an_empty_dot_git_directory_is_no_work_tree(self):
        d = self.mkdir("not-a-repo")
        os.mkdir(os.path.join(d, ".git"))
        key = self.copy_key(KEY, os.path.join(d, "owner"))
        self.assertTrue(self.sign(key=key)[1]["software_key"])

    def test_a_link_to_a_key_inside_a_work_tree(self):
        repo = self.git_init(os.path.join(self.root, "repo"))
        inside = self.copy_key(KEY, os.path.join(repo, "owner"))
        link = os.path.join(self.keys, "link")
        os.symlink(inside, link)
        self.refused("owner-key-unprotected", self.sign, key=link)
        self.nothing_signed()

    def test_inside_a_run_directory(self):
        run = self.mkdir("run")
        for n in ("ability", "refs.before"):
            with open(os.path.join(run, n), "w") as f:
                f.write("x\n")
        key = self.copy_key(KEY, os.path.join(run, "clone", "owner"))
        msg = self.refused("owner-key-unprotected", self.sign, key=key)
        self.assertIn("member run directory", msg)
        self.nothing_signed()

    def test_inside_a_qargi_directory(self):
        msg = self.refused("owner-key-unprotected", self.sign, ctx=self.ctx(qargi_dirs=[self.keys]))
        self.assertIn("qargi directory", msg)
        self.nothing_signed()
        self.refused("owner-key-unprotected", self.sign, ctx=self.ctx(qargi_dirs=[self.root]))
        # a directory whose name only starts the same is not above the key
        self.assertTrue(self.sign(ctx=self.ctx(qargi_dirs=[self.keys[:-1], os.path.join(self.root, "keys-other")]))[1])

    def test_an_automated_key(self):
        msg = self.refused("owner-key-unprotected", self.sign, automated=[("the marshal's key", KEY_PUB + " marshal")])
        self.assertIn("the marshal's key", msg)
        self.nothing_signed()

    def test_never_a_grant(self):
        self.refused("sig-type", self.sign, namespace=O.NS_GRANT, payload=b'{"grant": 1}\n', application=APP["grant"])
        self.nothing_signed()

    def test_listed_and_live(self):
        cases = [([sw_line(OTHER_PUB)], "sig-key"),
                 ([sw_line(principal="someone@test.invalid")], "sig-principal"),
                 ([sw_line(ns="git")], "sig-namespace"),
                 ([sw_line(extra=',valid-before="20261212"')], "sig-expired")]
        for lines, code in cases:
            with self.subTest(code=code):
                self.refused(code, self.sign, lines=lines)
                self.nothing_signed()
        self.assertTrue(self.sign(lines=[sw_line(extra=',valid-before="20261213"')])[1])

    def test_not_an_owner_key_file(self):
        d = self.keys
        cases = {}
        cases["public key"] = self.copy_key(KEY + ".pub", os.path.join(d, "pub"))
        cases["directory"] = self.mkdir("keys", "dir")
        cases["missing"] = os.path.join(d, "missing")
        armour = os.path.join(d, "armour")
        with open(armour, "w") as f:
            f.write("-----BEGIN OPENSSH PRIVATE KEY-----\nnot base64!\n-----END OPENSSH PRIVATE KEY-----\n")
        cases["armour"] = armour
        ecdsa, _ = H.software_key(self.mkdir("ecdsa"), passphrase="", name="ecdsa", kind="ecdsa")
        cases["ecdsa"] = ecdsa
        with open(KEY) as f:
            lines = f.read().split("\n")
        raw = O.base64.b64decode("".join(lines[1:-2]))
        two = raw.replace(b"\x00\x00\x00\x01\x00\x00\x00\x33", b"\x00\x00\x00\x02\x00\x00\x00\x33", 1)
        self.assertNotEqual(two, raw)
        twofile = os.path.join(d, "two")
        with open(twofile, "w") as f:
            f.write(O.PRIVATE_BEGIN + "\n" + O.base64.b64encode(two).decode() + "\n" + O.PRIVATE_END + "\n")
        os.chmod(twofile, 0o600)
        cases["two keys"] = twofile
        for what, path in cases.items():
            with self.subTest(what=what):
                self.refused("owner-key", self.sign, key=path)
                self.nothing_signed()
        self.refused("usage", self.sign, key="relative/owner")

    def test_payloads_and_usage(self):
        self.refused("sign-payload", self.sign, name=None)
        self.refused("sign-payload", self.sign, name="")
        bad = [b"no header and message", b"object %s\ntype commit\ntag 1\n\nno tagger\n" % OID.encode(),
               b"type commit\nobject %s\ntag 1\ntagger x 1 +0000\n\nm\n" % OID.encode(),
               b"object 0123\ntype commit\ntag 1\ntagger x 1 +0000\n\nm\n",
               b"tree %s\nauthor a 1 +0000\n\nno committer\n" % OID.encode(), b"blob\n\nneither\n"]
        for payload in bad:
            with self.subTest(payload=payload):
                self.refused("sign-payload", self.sign, namespace=O.NS_GIT, payload=payload, git_object=True, name=None)
                self.nothing_signed()
        self.refused("usage", self.sign, payload="text")
        self.refused("usage", O.sign, self.key, O.NS_FILE, FILE_PAYLOAD, signers=b"x", principal=PRINCIPAL, automated=(), environ={},
                     name="f", context=self.ctx())
        self.refused("usage", self.sign, principal="owner*")
        self.refused("sig-namespace", self.sign, namespace="file")
        self.nothing_signed()

    def test_a_commit_object(self):
        payload = ("tree %s\nparent %s\nparent %s\nauthor A <a@test.invalid> 1 +0000\ncommitter C <c@test.invalid> 1 +0000\n"
                   "encoding UTF-8\n\nbootstrap\n" % (OID, OID[::-1], "f" * 40)).encode("ascii")
        with open(self.key, "rb") as f:
            key = O.parse_private_key(f.read())[1]
        shown = "\n".join(O.describe(O.NS_GIT, payload, key=key, principal=PRINCIPAL))
        for words in ("commit object", "tree      " + OID, "parent    " + OID[::-1], "parent    " + "f" * 40, "committer C",
                      "other     encoding"):
            self.assertIn(words, shown)

    def test_the_display_escapes_control_characters(self):
        payload = tag(tagger="Owner \x1b[2J <owner@test.invalid> 1 +0000", message="1.2.3 \x1b]0;x\x07\n")
        s = self.signers()
        O.sign(self.key, O.NS_GIT, payload, signers=s, principal=PRINCIPAL, automated=(), environ={}, git_object=True, now=NOW,
               context=self.ctx(),
               lines=["project p", "push to \x1b[1morigin\x1b[0m", "back\\slash"])
        shown = self.shown()
        self.assertNotIn("\x1b", shown)
        self.assertNotIn("\x07", shown)
        self.assertIn("Owner \\x1b[2J <owner@test.invalid>", shown)
        self.assertIn("push to \\x1b[1morigin\\x1b[0m", shown)
        self.assertIn("back\\x5cslash", shown)
        self.assertIn("  context\n    project p", shown)
        name = "a\nb\x1b"
        self.sign(name=name)
        self.assertIn("file        a\\x0ab\\x1b", self.shown())


# ---- what the key tool gives back ------------------------------------------------------------------------------------

class Outcomes(Base):
    def test_the_tool_fails(self):
        self.tool.fail(255)
        msg = self.refused("sign-failed", self.sign)
        self.assertIn("exited 255", msg)
        self.tool.nothing()
        self.refused("sign-failed", self.sign)

    def test_another_keys_signature(self):
        self.tool.answer(V["ed-owner-file"]["armored"])
        msg = self.refused("sign-failed", self.sign)
        self.assertIn("is by the key", msg)

    def test_a_signature_over_other_bytes(self):
        d = self.mkdir("other-bytes")
        p = os.path.join(d, "msg")
        with open(p, "wb") as f:
            f.write(b"other bytes\n")
        subprocess.run([H.REAL_KEYGEN, "-Y", "sign", "-f", TWIN, "-n", O.NS_FILE, p], env=dict(H.KEYGEN_ENV, HOME=d), check=True,
                       stdin=subprocess.DEVNULL, capture_output=True)
        with open(p + ".sig") as f:
            self.tool.answer(f.read())
        self.refused("sig-invalid", self.sign)

    def test_not_a_signature(self):
        self.tool.answer("not a signature\n")
        self.refused("sig-armor", self.sign)


# ---- security key files (sk), answered from the fixed vectors ---------------------------------------------------------

class SecurityKey(Base):
    def stub(self, name):
        return H.sk_stub(self.keys, name, VKEYS[name])

    def sk_sign(self, name, vector, namespace=O.NS_FILE, application=None, **kw):
        self.tool.answer(V[vector]["armored"])
        lines = kw.pop("lines", [sk_line(k) for k in sorted(VKEYS) if k != "ed-owner"])
        return self.sign(key=kw.pop("key", None) or self.stub(name), namespace=namespace, payload=MESSAGE, lines=lines,
                         application=self.app(namespace) if application is None else application, **kw)

    @staticmethod
    def app(namespace):
        return APP["grant"] if namespace == O.NS_GRANT else APP["owner"]

    def test_sk_ed25519_release_file(self):
        _, receipt = self.sk_sign("ske-owner", "ske-owner-file-05")
        self.assertEqual((receipt["flags"], receipt["flags_required"], receipt["software_key"]), (5, 5, False))
        self.assertEqual(receipt["application"], APP["owner"])
        shown = self.shown()
        self.assertIn("application %s; the device asks for touch and PIN" % APP["owner"], shown)
        self.assertNotIn(O.SOFTWARE_NOTE, shown)
        with open(os.path.join(self.keys, "ske-owner")) as f:
            self.assertEqual(self.tool.record()["key"], f.read())

    def test_sk_ecdsa_release_file(self):
        for vector in ("skp-owner-file-05", "skp-owner-file-05-r-short", "skp-owner-file-05-s-short"):
            with self.subTest(vector=vector):
                key = H.sk_stub(self.mkdir(vector), "skp-owner", VKEYS["skp-owner"])
                self.assertEqual(self.sk_sign("skp-owner", vector, key=key)[1]["flags"], 5)

    def test_a_signature_without_the_flags_is_never_returned(self):
        for name, vector in (("ske-owner", "ske-owner-file-01"), ("ske-owner", "ske-owner-file-04"), ("skp-owner", "skp-owner-file-00")):
            with self.subTest(vector=vector):
                key = H.sk_stub(self.mkdir(vector), name, VKEYS[name])
                self.refused("sig-flags", self.sk_sign, name, vector, key=key)

    def test_a_grant(self):
        _, receipt = self.sk_sign("ske-grant", "ske-grant-grant-01", namespace=O.NS_GRANT)
        self.assertEqual(receipt["namespace"], O.NS_GRANT)
        shown = self.shown()
        self.assertIn("the device asks for touch", shown)
        self.assertIn("  record\n    qargi owner signature test vector\n    the bytes every vector signs", shown)

    def test_the_grant_credential_never_signs_a_release_file(self):
        self.refused("sig-application", self.sk_sign, "ske-grant", "ske-grant-file-05", application=APP["owner"])
        self.nothing_signed()
        self.refused("sig-application", self.sk_sign, "ske-owner", "ske-owner-file-05", application="")
        self.nothing_signed()

    def test_an_automated_sk_key(self):
        self.refused("signers-not-distinct", self.sk_sign, "ske-owner", "ske-owner-file-05",
                     automated=[("a grantee key", VKEYS["ske-owner"]["public"])])
        self.nothing_signed()

    def test_the_software_rules_are_for_software_keys(self):
        # an sk key file is a handle the device needs: where it lies does not make a signature without a touch
        repo = os.path.join(self.root, "repo")
        subprocess.run(["git", "init", "-q", repo], check=True, stdin=subprocess.DEVNULL)
        key = H.sk_stub(repo, "ske-owner", VKEYS["ske-owner"])
        self.assertEqual(self.sk_sign("ske-owner", "ske-owner-file-05", key=key)[1]["flags"], 5)


# ---- a signature made elsewhere: accept() -----------------------------------------------------------------------------

class Accept(Base):
    """The owner signs on the laptop with plain `ssh-keygen -Y sign` over the payload file (TWIN stands in for the laptop's key: the
    same key as KEY, unencrypted, in a scratch directory); the lead or the owner takes the .sig in with accept()."""

    def laptop(self, payload, namespace=O.NS_FILE, key=TWIN):
        return H.plain_sign(self.mkdir("laptop-%d" % len(os.listdir(self.root))), key, namespace, payload)

    def accept(self, payload, armored, namespace=O.NS_FILE, ctx=None, **kw):
        kw.setdefault("environ", {})
        kw.setdefault("now", NOW)
        kw.setdefault("git_object", namespace == O.NS_GIT)
        s = kw.pop("signers", None) or self.signers(kw.pop("lines", None))
        return O.accept(namespace, payload, armored, signers=s, principal=kw.pop("principal", PRINCIPAL),
                        context=ctx or self.ctx(terminal=False), **kw)

    def nothing_asked(self):
        self.nothing_signed()
        self.nothing_shown()

    def test_a_plain_ssh_keygen_signature_is_what_sign_would_verify(self):
        for namespace, payload in ((O.NS_FILE, FILE_PAYLOAD), (O.NS_GIT, tag())):
            with self.subTest(namespace=namespace):
                s = self.signers()
                sig = self.laptop(payload, namespace)
                self.tool.clear()
                before = self.shown()
                armored, receipt = self.accept(payload, sig, namespace, signers=s)
                self.assertEqual(armored, sig, "ssh-keygen writes the canonical armour")
                self.assertEqual(receipt["origin"], "request")
                self.assertEqual(receipt["note"], O.SOFTWARE_NOTE + "; signed elsewhere")
                self.assertEqual((receipt["namespace"], receipt["message_sha256"], receipt["signers_sha256"]),
                                 (namespace, hashlib.sha256(payload).hexdigest(), s.sha256))
                self.nothing_signed()
                self.assertEqual(self.shown(), before, "accept() shows nothing")
                # sign() with the same key over the same bytes: Ed25519 is deterministic, so the very same signature and receipt
                signed, sign_receipt = self.sign(namespace=namespace, payload=payload, signers=s, git_object=namespace == O.NS_GIT,
                                                 name="release-1.2.3.tar.gz" if namespace == O.NS_FILE else None)
                self.assertEqual(signed, armored)
                self.assertEqual({k: v for k, v in receipt.items() if k not in ("origin", "note")},
                                 {k: v for k, v in sign_receipt.items() if k != "note"})
                self.assertNotIn("origin", sign_receipt)
                O.verify(payload, armored, signers=s, principal=PRINCIPAL, namespace=namespace, now=NOW, keygen=H.REAL_KEYGEN,
                         git_object=namespace == O.NS_GIT)

    @H.needs_owner_tools
    def test_the_tag_object_of_payload_and_armour_verifies_by_its_id(self):
        repo = os.path.join(self.root, "repo")
        git = ["git", "-c", "user.name=Owner", "-c", "user.email=owner@test.invalid", "-C", repo]
        subprocess.run(["git", "init", "-q", repo], check=True, stdin=subprocess.DEVNULL)
        subprocess.run(git + ["commit", "-q", "--allow-empty", "-m", "release"], check=True, stdin=subprocess.DEVNULL)
        target = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        payload = tag(target=target, message="1.2.3\n")
        crlf = self.laptop(payload, O.NS_GIT).replace(b"\n", b"\r\n")
        s = self.signers()
        armored, _ = self.accept(payload, crlf, O.NS_GIT, signers=s)
        oid = subprocess.run(git + ["mktag"], input=payload + armored, check=True, capture_output=True).stdout.decode("ascii").strip()
        receipt = O.verify_object(os.path.join(repo, ".git"), oid, "tag", signers=s, principal=PRINCIPAL, application=APP["owner"],
                                  tag_name="1.2.3", target=target, now=NOW)
        self.assertEqual((receipt["object_id"], receipt["target"]), (oid, target))

    def test_crlf_and_blank_lines_are_armoured_again(self):
        sig = self.laptop(FILE_PAYLOAD)
        for what, sent in (("crlf", sig.replace(b"\n", b"\r\n")),
                           ("crlf without the last line end", sig.replace(b"\n", b"\r\n")[:-2]),
                           ("blank lines around", b"\r\n\n \t\r\n" + sig.replace(b"\n", b"\r\n") + b"\r\n\r\n  \n"),
                           ("text", sig.decode("ascii").replace("\n", "\r\n"))):
            with self.subTest(what=what):
                armored, receipt = self.accept(FILE_PAYLOAD, sent)
                self.assertEqual(armored, sig)
                self.assertNotIn(b"\r", armored)
                self.assertEqual(receipt["origin"], "request")

    def test_an_sk_signature(self):
        lines = [sk_line(k) for k in sorted(VKEYS) if k != "ed-owner"]
        for vector in ("ske-owner-file-05", "skp-owner-file-05"):
            with self.subTest(vector=vector):
                armored, receipt = self.accept(MESSAGE, V[vector]["armored"].replace("\n", "\r\n"), lines=lines, application=APP["owner"])
                self.assertEqual(armored, V[vector]["armored"].encode("ascii"))
                self.assertEqual((receipt["flags"], receipt["flags_required"], receipt["note"], receipt["origin"]), (5, 5, "touch and PIN", "request"))

    def test_an_sk_signature_without_the_pin_flag(self):
        # authentic signatures of the forged sk keys (tests/sk_forge.py) whose flags lack PIN (0x01), touch (0x04) or both
        lines = [sk_line(k) for k in sorted(VKEYS) if k != "ed-owner"]
        for vector in ("ske-owner-file-01", "skp-owner-file-01", "ske-owner-file-04", "skp-owner-file-00"):
            with self.subTest(vector=vector):
                self.refused("sig-flags", self.accept, MESSAGE, V[vector]["armored"], lines=lines, application=APP["owner"])

    def test_the_refusals_of_the_signature(self):
        sig = self.laptop(FILE_PAYLOAD)
        cases = [("sig-namespace", "a scratch signature", FILE_PAYLOAD, self.laptop(FILE_PAYLOAD, "qargi-scratch"), {}),
                 ("sig-namespace", "signed as a tag object", tag(), self.laptop(tag(), O.NS_GIT), {}),
                 ("sig-key", "an unlisted key", FILE_PAYLOAD, self.laptop(FILE_PAYLOAD, key=OTHER_TWIN), {}),
                 ("sig-invalid", "other bytes", FILE_PAYLOAD + b"x", sig, {}),
                 ("sig-expired", "a line that has ended", FILE_PAYLOAD, sig, {"lines": [sw_line(extra=',valid-before="20261212"')]}),
                 ("sig-armor", "two armours", FILE_PAYLOAD, sig + sig, {}),
                 ("sig-armor", "two armours apart", FILE_PAYLOAD, sig + b"\r\n\r\n" + sig, {}),
                 ("sig-armor", "an oversized file", FILE_PAYLOAD, sig + b"\n" * (O.MAX_ARMOR + 1 - len(sig)), {}),
                 ("sig-armor", "an oversized text", FILE_PAYLOAD, sig.decode("ascii") + " " * (O.MAX_ARMOR + 1 - len(sig)), {}),
                 ("sig-armor", "a blank line inside", FILE_PAYLOAD, sig.replace(b"\n", b"\n\n", 1), {}),
                 ("sig-armor", "a CR inside a line", FILE_PAYLOAD, sig.replace(b"SSH SIGNATURE-----\n", b"SSH SIGNATURE-----\rx\n", 1), {}),
                 ("sig-armor", "not ASCII", FILE_PAYLOAD, b"\xef\xbb\xbf" + sig, {}),
                 ("sig-armor", "not a signature", FILE_PAYLOAD, b"\r\n\r\n", {})]
        for code, what, payload, sent, kw in cases:
            with self.subTest(what=what):
                self.refused(code, self.accept, payload, sent, **kw)
                self.nothing_asked()
        # the size bound is on the file as it came, before anything is removed: one byte under it is taken in
        armored, _ = self.accept(FILE_PAYLOAD, sig + b"\n" * (O.MAX_ARMOR - len(sig)))
        self.assertEqual(armored, sig)

    def test_member_run_nested_coordinator_and_checkout_are_refused_first(self):
        sig = self.laptop(FILE_PAYLOAD)
        elsewhere = self.mkdir("elsewhere")
        cases = [({"member_run": True}, {}, "sign-context", "a member run cannot take in an owner signature"),
                 ({}, {"QARGI_NESTED": "1"}, "sign-context", "QARGI_NESTED"),
                 ({}, {"QARGI_ACTOR": "lead-a:coord:f:1"}, "sign-context", "QARGI_ACTOR"),
                 ({"installed_root": None}, {}, "sign-checkout", "no installed tool root"),
                 ({"installed_root": elsewhere}, {}, "sign-checkout", "never runs from a checkout"),
                 ({"tool_root": elsewhere}, {}, "sign-checkout", "never runs from a checkout")]
        for fields, environ, code, words in cases:
            for sent in (sig, b"not a signature"):              # refused before the signature is read at all
                with self.subTest(fields=fields, environ=environ, sent=sent[:3]):
                    msg = self.refused(code, self.accept, FILE_PAYLOAD, sent, ctx=self.ctx(terminal=False, **fields), environ=environ)
                    self.assertIn(words, msg)
                    self.nothing_asked()

    def test_the_live_context_of_a_checkout_never_takes_one_in(self):
        with self.assertRaises(O.OwnerSigError) as cm:
            O.accept(O.NS_FILE, FILE_PAYLOAD, self.laptop(FILE_PAYLOAD), signers=self.signers(), principal=PRINCIPAL, environ=os.environ,
                     now=NOW)
        self.assertIn(cm.exception.code, ("sign-context", "sign-checkout"), str(cm.exception))

    def test_no_terminal_no_key_file_and_no_environment_of_its_own(self):
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.update(QARGI_NESTED="1", QARGI_ACTOR="lead-a:coord:f:1", SSH_AUTH_SOCK=os.path.join(self.root, "no-agent"))
        # the process environment says nested and coordinator; the module reads only its argument ENVIRON, which says neither
        armored, receipt = self.accept(FILE_PAYLOAD, self.laptop(FILE_PAYLOAD), ctx=self.ctx(terminal=False, qargi_dirs=[self.root]))
        self.assertEqual(receipt["origin"], "request")
        self.nothing_asked()
        with open(O.__file__) as f:
            src = f.read()
        for word in ("os.environ", "getenv", "shutil.which"):
            self.assertNotIn(word, src)
        with self.assertRaises(TypeError):
            O.accept(O.NS_FILE, FILE_PAYLOAD, armored, signers=self.signers(), principal=PRINCIPAL, context=self.ctx())

    def test_payloads_and_usage(self):
        sig = self.laptop(FILE_PAYLOAD)
        self.refused("sig-reserved", self.accept, tag(), self.laptop(tag(), O.NS_GIT), O.NS_GIT, git_object=False)
        for payload in (b"no header and message", b"blob\n\nneither\n"):
            with self.subTest(payload=payload):
                self.refused("sign-payload", self.accept, payload, self.laptop(payload, O.NS_GIT), O.NS_GIT)
        self.refused("sig-namespace", self.accept, FILE_PAYLOAD, sig, "file")
        self.refused("usage", self.accept, "text", sig)
        self.refused("usage", self.accept, FILE_PAYLOAD, sig, principal="owner*")
        self.refused("usage", self.accept, FILE_PAYLOAD, sig, environ=None)
        self.refused("usage", self.accept, FILE_PAYLOAD, sig, ctx="a context")
        self.refused("usage", O.accept, O.NS_FILE, FILE_PAYLOAD, sig, signers=b"x", principal=PRINCIPAL, environ={}, context=self.ctx())
        self.refused("usage", self.accept, FILE_PAYLOAD, sig, ctx=self.ctx(terminal=False, keygen="ssh-keygen"))

    def test_a_grant_needs_an_sk_key(self):
        lines = [sk_line(k) for k in sorted(VKEYS) if k != "ed-owner"]
        armored, receipt = self.accept(MESSAGE, V["ske-grant-grant-01"]["armored"], O.NS_GRANT, lines=lines, application=APP["grant"])
        self.assertEqual((receipt["flags_required"], receipt["origin"]), (1, "request"))
        self.refused("sig-type", self.accept, MESSAGE, V["ed-owner-grant"]["armored"], O.NS_GRANT, application=APP["grant"],
                     lines=lines + [sw_line(VKEYS["ed-owner"]["public"])])

    def test_the_display_of_a_request_has_no_key(self):
        for namespace, payload, words in ((O.NS_GIT, tag(), "an sk key must show touch and PIN or a listed software key"),
                                          (O.NS_FILE, FILE_PAYLOAD, "an sk key must show touch and PIN or a listed software key"),
                                          (O.NS_GRANT, b'{"grant": 1}\n', "an sk key must show touch\n")):
            with self.subTest(namespace=namespace):
                shown = "\n".join(O.describe(namespace, payload, principal=PRINCIPAL, name="release-1.2.3.tar.gz", lines=["project p"])) + "\n"
                self.assertIn("before you sign it on the signing machine", shown)
                self.assertIn("  key         none here: signed elsewhere", shown)
                self.assertIn(words, shown)
                self.assertIn("sha256 %s" % hashlib.sha256(payload).hexdigest(), shown)
                self.assertIn("  context\n    project p", shown)
                self.assertNotIn("SHA256:", shown)
        self.assertIn("tagger    Owner <owner@test.invalid>", "\n".join(O.describe(O.NS_GIT, tag(), principal=PRINCIPAL)))
        self.refused("sign-payload", O.describe, O.NS_GIT, b"neither\n\nx\n", principal=PRINCIPAL)
        self.refused("usage", O.describe, O.NS_FILE, FILE_PAYLOAD, principal=PRINCIPAL, name="f", key_file="/k")


# ---- the owner answer owner.signing request, in lib/release_sign.py itself --------------------------------------------------

class SignOnHostOff(Base):
    """sign-tag and sign-list of lib/release_sign.py refuse a key on this host under owner.signing request (sign-on-host-off), first: before the
    answers' owner, the key file, the display or the key tool are looked at, whatever lib/release.sh did before calling them."""

    def answers(self, **owner):
        self.n += 1
        af = os.path.join(self.root, "answers-%d.json" % self.n)
        with open(af, "w") as f:
            json.dump({"owner": owner, "release": {}}, f)
        return af

    def run_main(self, argv):
        import contextlib, io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = RS.main(argv, trust={"root": self.root}, sign_context=self.ctx())
        return rc, err.getvalue()

    def argv(self, cmd, af):
        out = os.path.join(self.root, "out-%d" % self.n)
        if cmd == "sign-tag":
            return [cmd, "--af", af, "--repo", self.root, "--key", "/nonexistent/key", "--target", OID, "--tag", "1.2.3",
                    "--tagger", "Owner <owner@test.invalid> 1765540800 +0000", "--lines", "/nonexistent/lines", "--out", out]
        return [cmd, "--af", af, "--repo", self.root, "--root", self.root, "--key", "/nonexistent/key", "--lines", "/nonexistent/lines", "--out", out,
                "--project", "p", "--version", "1.2.3", "--tag-oid", OID, "--commit", OID]

    def test_a_key_on_this_host_is_refused_first(self):
        af = self.answers(signing="request")
        for cmd, verb in (("sign-tag", "release sign-tag"), ("sign-list", "release sign")):
            with self.subTest(cmd=cmd):
                rc, err = self.run_main(self.argv(cmd, af))
                self.assertEqual(rc, 1, err)
                self.assertIn("qargi: the owner signature is refused [sign-on-host-off]: %s does not sign with a key on this host: owner.signing is "
                              "request" % verb, err)
                self.assertIn("--request", err)
                self.assertIn("--signature FILE", err)
                self.assertFalse(os.path.exists(os.path.join(self.root, "out-%d" % self.n)))
                self.nothing_signed()
                self.nothing_shown()

    def test_absent_the_key_path_goes_on(self):
        af = self.answers(principal=PRINCIPAL)
        self.assertFalse(RS.sign_on_host_off(af))
        rc, err = self.run_main(self.argv("sign-tag", af))
        self.assertEqual(rc, 1, err)
        self.assertNotIn("sign-on-host-off", err)
        self.assertIn("release.tag_sign is not true", err)               # past the gate, at the owner answers of the tag
        rc, err = self.run_main(self.argv("sign-list", af))
        self.assertNotIn("sign-on-host-off", err)
        self.nothing_signed()

    def test_one_reader_of_the_answer(self):
        import gated_answers
        for owner, off in (({"signing": "request"}, True), ({}, False), ({"signing": "other"}, False)):
            af = self.answers(**owner)
            with open(af) as f:
                doc = json.load(f)
            self.assertEqual(RS.sign_on_host_off(af), off)
            self.assertEqual(gated_answers.owner_policy(doc)["owner.signing"] == "request", off)
        with self.assertRaises(ValueError):
            RS.sign_on_host_off(os.path.join(self.root, "missing.json"))


# ---- at a terminal, with the real ssh-keygen ---------------------------------------------------------------------------

class Terminal(Base):
    def setUp(self):
        super().setUp()
        d = self.mkdir("path-first", mode=0o755)
        self.marker = os.path.join(self.root, "a fake ran")
        for n in ("ssh-keygen", "askpass"):
            p = os.path.join(d, n)
            with open(p, "w") as f:
                f.write("#!/bin/sh\necho %s >> '%s'\nexit 1\n" % (n, self.marker))
            os.chmod(p, 0o755)
        saved = dict(os.environ)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(saved)))
        os.environ.update(PATH=d + os.pathsep + os.environ["PATH"], QARGI_OWNER_KEYGEN=os.path.join(d, "ssh-keygen"),
                          SSH_AUTH_SOCK=os.path.join(self.root, "no-agent"), SSH_ASKPASS=os.path.join(d, "askpass"),
                          SSH_ASKPASS_REQUIRE="force", DISPLAY=":0", TERM="xterm")
        self.s = self.signers()

    def child(self):
        ctx = H.context(keygen=None, terminal=O._has_terminal(), out=sys.stderr)
        armored, receipt = O.sign(self.key, O.NS_FILE, FILE_PAYLOAD, signers=self.s, principal=PRINCIPAL, automated=(), environ=os.environ,
                                  name="release-1.2.3.tar.gz", context=ctx)
        return {"terminal": ctx.terminal, "receipt": receipt, "armored": armored.decode("ascii")}

    @H.needs_owner_tools
    def test_the_passphrase_is_typed_at_the_terminal(self):
        result, shown = H.in_pty(self.child, typed=[("Enter passphrase", H.PASSPHRASE + "\n")])
        self.assertIn("ok", result, "%s\n%s" % (result, shown))
        self.assertTrue(result["ok"]["terminal"])
        self.assertTrue(result["ok"]["receipt"]["software_key"])
        self.assertLess(shown.index("qargi: an owner signature is asked for"), shown.index("Enter passphrase"))
        self.assertIn("file        release-1.2.3.tar.gz", shown[:shown.index("Enter passphrase")])
        self.assertFalse(os.path.exists(self.marker), "a fake key tool or askpass ran")
        O.verify(FILE_PAYLOAD, result["ok"]["armored"], signers=self.s, principal=PRINCIPAL, namespace=O.NS_FILE, keygen=H.REAL_KEYGEN)

    @H.needs_owner_tools
    def test_a_wrong_passphrase_signs_nothing(self):
        result, shown = H.in_pty(self.child, typed=[("Enter passphrase", "not the passphrase\n")])
        self.assertEqual(result.get("code"), "sign-failed", "%s\n%s" % (result, shown))
        self.assertFalse(os.path.exists(self.marker), "a fake key tool or askpass ran")


if __name__ == "__main__":
    unittest.main()

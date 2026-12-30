#!/usr/bin/env python3
"""lib/secret_scan.py, qargi secret-scan: gitleaks over a range, a commit or a tree, its findings filtered through an allowlist kept outside
the repository. A missing gitleaks fails; a planted key fails; a key entry allows exactly its path and its bytes (sha256 and ssh-keygen -lf
fingerprint); a pinned finding passes and an unpinned one fails; a malformed allowlist fails; --redact is always given and no secret reaches
the output; the repository's own gitleaks files, inline allows and a .gitleaksignore of a tree allow nothing; a member's guard refuses
a write in CONF/secret-scan and lets the verb through.

Every key and token is made at test time (ssh-keygen, random characters): this file holds no secret, so a scan of the repository does not
find one here. The scans need gitleaks on PATH: test_gitleaks_is_installed fails without it (a missing scanner is a failure, never a
pass), and the tests that need it are skipped with that reason.
Run: python3 tests/test_secret_scan.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
from unittest import mock
import collections, functools, hashlib, json, math, os, random, re, shutil, string, subprocess, sys, tempfile, unittest  # noqa: E401

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIB = os.path.join(ROOT, "lib")
BIN = os.path.join(ROOT, "bin", "qargi")
sys.path.insert(0, LIB)
import secret_scan as S  # noqa: E402

VERSIONED = '[ "$1" = version ] && { echo 8.30.1; exit 0; }\n'    # for a fake scanner the version check accepts
GITLEAKS = shutil.which("gitleaks")
NEEDS = unittest.skipUnless(GITLEAKS, "gitleaks is not on PATH (test_gitleaks_is_installed fails for it)")
IDENT = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]


def token():
    """An AWS-style access key id made now (the rule aws-access-token), different on every call, that the rule reports (reported). About one in 6000
    of AKIA and 16 random characters has an entropy at or under the rule's bound of 3 (a character repeated often), and gitleaks drops it."""
    return made("aws-access-token", lambda: "AKIA" + "".join(random.SystemRandom().choice(string.ascii_uppercase + "234567") for _ in range(16)))


@functools.lru_cache(maxsize=None)
def _rule(rule_id):
    """What the rule rule_id of RULES drops a finding for: its entropy bound (0: none), its stopwords (lower case) and the regexes of its allowlists
    that are bound to no path, compiled for Python's re (the scoped flag (?-i:...) reads the same; Go's \\z is Python's \\Z)."""
    import tomllib
    with open(S.RULES, "rb") as f:
        rule = [r for r in tomllib.load(f)["rules"] if r["id"] == rule_id][0]
    words = tuple(w.lower() for a in rule.get("allowlists", []) for w in a.get("stopwords", []))
    regexes = tuple(re.compile(x.replace(r"\z", r"\Z")) for a in rule.get("allowlists", []) if not a.get("paths") for x in a.get("regexes", []))
    return rule.get("entropy", 0), words, regexes


def _generic_rule():
    return _rule("generic-api-key")


def entropy(value):
    """The Shannon entropy of value in bits per character, as gitleaks computes it for the secret of a finding."""
    return -sum(c / len(value) * math.log2(c / len(value)) for c in collections.Counter(value).values())


def reported(value, rule_id="generic-api-key"):
    """Does the rule rule_id (generic-api-key unless named) report value as the secret of a finding, by the rule's own criteria? The value starts with
    a letter or a digit (the values of generic-api-key and of aws-access-token do); gitleaks drops a finding whose entropy is not above the rule's bound
    when it has one; the rule's allowlists drop a secret that holds a stopword or that a regex of theirs matches (generic-api-key: ^[a-zA-Z_.-]+$,
    letters only; aws-access-token: an id that ends in EXAMPLE), and a match in which one of their regexes finds a word (rapid, author, keyup, ...
    inside a random value). Each regex is tried on the value alone: the key names the tests write match none of them."""
    bound, words, regexes = _rule(rule_id)
    low = value.lower()
    return (value[:1].isalnum() and (not bound or entropy(value) > bound) and not any(w in low for w in words)
            and not any(r.search(value) for r in regexes))


def made(rule_id, make):
    """A value made now by make() that the rule rule_id reports wherever it stands (reported): one that it would not is made again."""
    while True:
        v = make()
        if reported(v, rule_id):
            return v


def generic(make):
    """A value made now by make() that generic-api-key reports wherever it stands (reported). Checking the stopwords alone let through a value of
    letters only, about one in 280 of 32 random letters and digits, which the rule's allowlist regex ^[a-zA-Z_.-]+$ drops: a test that expected its
    finding failed now and then."""
    return made("generic-api-key", make)


def h1():
    """The h1: field of a Go checksum line made now: the base64 of 32 random bytes (44 characters, its last the one = of padding)."""
    import base64
    return "h1:" + generic(lambda: base64.b64encode(os.urandom(32)).decode())


def api_value():
    """A generic secret value made now: 32 random letters and digits."""
    return generic(lambda: "".join(random.SystemRandom().choice(string.ascii_letters + string.digits) for _ in range(32)))


class Base(unittest.TestCase):
    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp())
        self.repo = os.path.join(self.t, "proj")
        os.makedirs(self.repo)
        self.git("init", "-q")
        self.put("README", b"hello\n")
        self.base = self.commit("base")
        self.conf = os.environ["QARGI_CONF"]

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)
        shutil.rmtree(os.path.join(self.conf, "secret-scan"), ignore_errors=True)
        shutil.rmtree(os.path.join(self.conf, "projects"), ignore_errors=True)

    def git(self, *args):
        r = subprocess.run(["git"] + IDENT + ["-C", self.repo] + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def git_replacing(self, *args):
        """git as a plain user runs it, with replace refs on whatever the caller's environment says: GIT_NO_REPLACE_OBJECTS dropped (qargi
        feature verify sets it for the whole suite, and git cannot turn it back on from the command line) and core.useReplaceRefs=true."""
        env = {k: v for k, v in os.environ.items() if k != "GIT_NO_REPLACE_OBJECTS"}
        r = subprocess.run(["git", "-c", "core.useReplaceRefs=true"] + IDENT + ["-C", self.repo] + list(args), capture_output=True, text=True,
                           env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def put(self, path, data, where=None):
        full = os.path.join(where or self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(data)
        return full

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", msg)
        return self.git("rev-parse", "HEAD")

    def keypair(self):
        """A fresh ed25519 key with no passphrase: (private bytes, SHA256 fingerprint)."""
        d = tempfile.mkdtemp(dir=self.t)
        k = os.path.join(d, "k")
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", k], check=True, stdin=subprocess.DEVNULL)
        fp = subprocess.run(["ssh-keygen", "-lf", k], capture_output=True, text=True, check=True).stdout.split()[1]
        with open(k, "rb") as f:
            return f.read(), fp

    def allow(self, text, name="allow.txt"):
        return self.put(name, text.encode(), where=self.t)

    def run_cli(self, *args, env=None, cwd=None, drop=()):
        e = {k: v for k, v in dict(os.environ, **(env or {})).items() if k not in drop}
        return subprocess.run([BIN, "secret-scan"] + list(args), capture_output=True, text=True, cwd=cwd or self.repo, env=e,
                              stdin=subprocess.DEVNULL)

    def scan(self, **kw):
        return S.scan(self.repo, **kw)


class Guard(Base):
    """A member's guard refuses a write in CONF/secret-scan (an entry there would let a member's own finding pass) and lets the verb and a
    read of the allowlist through."""
    def guard(self, tool, inp):
        payload = json.dumps({"tool_name": tool, "tool_input": inp, "cwd": self.repo})
        return subprocess.run([BIN, "__guard"], input=payload, capture_output=True, text=True, cwd=self.repo)

    def test_the_allowlists_are_protected_and_the_verb_is_open(self):
        d = os.path.join(self.conf, "secret-scan")
        target = self.put("proj.allow", b"", where=d)
        for tool, inp in (("Write", {"file_path": target, "content": "finding x"}), ("Write", {"file_path": os.path.join(d, "new.allow"), "content": ""}),
                          ("Edit", {"file_path": target, "old_string": "", "new_string": "x"})):
            r = self.guard(tool, inp)
            self.assertEqual(r.returncode, 2, (tool, inp, r.stderr))
            self.assertIn("protected location", r.stderr)
        for c in ("echo finding x >> %s" % target, "cp /dev/null %s/other.allow" % d, "rm -rf %s" % d, "sed -i s/a/b/ %s" % target, "mkdir -p %s/x" % d):
            r = self.guard("Bash", {"command": c})
            self.assertEqual(r.returncode, 2, (c, r.stderr))
        for c in ("qargi secret-scan --range HEAD~1..HEAD", "qargi secret-scan --commit HEAD --json", "cat %s" % target,
                  "python3 lib/secret_scan.py --tree . --allow %s" % target, "echo x > %s/notes.txt" % self.repo):
            r = self.guard("Bash", {"command": c})
            self.assertEqual(r.returncode, 0, (c, r.stderr))


class Installed(unittest.TestCase):
    def test_gitleaks_is_installed(self):
        self.assertTrue(GITLEAKS, "gitleaks is not on PATH: qargi secret-scan fails without it, and these tests cannot scan")


class Missing(Base):
    def test_a_missing_gitleaks_fails_and_is_never_a_pass(self):
        tools = os.path.join(self.t, "tools")
        os.makedirs(tools)
        for name in ("git", "ssh-keygen", "python3", "bash", "dirname", "readlink"):
            os.symlink(shutil.which(name), os.path.join(tools, name))
        head = self.commit("empty")
        r = self.run_cli("--range", "%s..%s" % (self.base, head), env={"PATH": tools})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail: gitleaks is not on PATH, so nothing was scanned (a scan that did not run fails)")
        old = os.environ["PATH"]
        os.environ["PATH"] = tools
        try:
            res = self.scan(range="%s..%s" % (self.base, head))
        finally:
            os.environ["PATH"] = old
        self.assertFalse(res.ok)
        self.assertEqual(res.status, "fail")
        self.assertIn("gitleaks is not on PATH", res.reason)


@NEEDS
class Scan(Base):
    def test_no_private_directory_fails_with_a_verdict(self):
        with mock.patch.object(S.tempfile, "mkdtemp", side_effect=PermissionError("read-only")):
            result = self.scan(range=self.base + "..HEAD")
        self.assertEqual(result.exit_code(), 1)
        self.assertEqual(result.line(), "secret-scan fail: no private directory for the scan could be made (read-only); nothing was scanned")

    def test_a_clean_range_passes_and_counts_its_commits(self):
        self.put("a.txt", b"nothing here\n")
        self.commit("one")
        self.put("b.txt", b"nor here\n")
        head = self.commit("two")
        r = self.run_cli("--range", "%s..%s" % (self.base, head))
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass 2 commits, 0 allowed"), r.stderr)
        r = self.run_cli("--commit", "HEAD")
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass 1 commits, 0 allowed"), r.stderr)

    def test_a_planted_key_fails_and_its_bytes_are_never_printed(self):
        key, _ = self.keypair()
        self.put("deploy/id_ed25519", key)
        head = self.commit("key")
        r = self.run_cli("--range", "%s..%s" % (self.base, head))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail 1 commits, 0 allowed, 1 not allowed: private-key deploy/id_ed25519 %s 1" % head)
        body = key.decode().splitlines()[1]
        j = self.run_cli("--range", "%s..%s" % (self.base, head), "--json")
        for out in (r.stdout, r.stderr, j.stdout, j.stderr):
            self.assertNotIn(body, out)
        doc = json.loads(j.stdout)
        self.assertEqual((j.returncode, doc["verdict"], doc["kind"]), (1, "fail", "qargi-secret-scan"))
        self.assertEqual(doc["findings"][0]["fingerprint"], "%s:deploy/id_ed25519:private-key:1" % head)
        self.assertEqual(doc["line"], r.stdout.splitlines()[-1])

    def test_an_allowlisted_test_key_passes_only_for_its_path_and_its_bytes(self):
        key, fp = self.keypair()
        sha = hashlib.sha256(key).hexdigest()
        self.put("tests/keys/k", key)
        first = self.commit("key")
        al = self.allow("# a known test key\nkey tests/keys/k %s %s\n" % (fp, sha))
        r = self.run_cli("--range", "%s..%s" % (self.base, first), "--allow", al)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass 1 commits, 1 allowed"), r.stderr)
        res = self.scan(range="%s..%s" % (self.base, first), allow_path=al)
        self.assertTrue(res.ok)
        self.assertEqual([(f.file, f.by) for f in res.allowed], [("tests/keys/k", "key")])
        # the same bytes at another path: not allowed
        self.put("tests/keys/copy", key)
        second = self.commit("copy")
        r = self.run_cli("--commit", second, "--allow", al)
        self.assertEqual(r.returncode, 1)
        self.assertIn("private-key tests/keys/copy %s 1" % second, r.stdout)
        # the same path with other bytes: the sha256 no longer matches. Changed in place, gitleaks sees only the changed lines and finds
        # nothing; the key entry is checked against the blob of every scanned commit that changes its path all the same
        other, other_fp = self.keypair()
        self.put("tests/keys/k", other)
        third = self.commit("replaced")
        for args in (["--commit", third], ["--range", "%s..%s" % (self.base, third)]):
            r = self.run_cli(*args, "--allow", al)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("note: the key entry for tests/keys/k: the sha256 of the file does not match", r.stdout)
            self.assertIn("key-entry-mismatch tests/keys/k %s 0" % third, r.stdout.splitlines()[-1])
            self.assertIn("1 allowed" if args[0] == "--range" else "0 allowed", r.stdout.splitlines()[-1])
        # added whole with other bytes (on a branch of its own): the private-key finding itself is not allowed, and listed once
        self.git("checkout", "-q", "-b", "elsewhere", self.base)
        self.put("tests/keys/k", other)
        fresh = self.commit("other key")
        r = self.run_cli("--commit", fresh, "--allow", al)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail 1 commits, 0 allowed, 1 not allowed: private-key tests/keys/k %s 1" % fresh)
        self.assertIn("note: the key entry for tests/keys/k: the sha256 of the file does not match", r.stdout)
        # a commit that deletes the path has no blob to check
        self.git("rm", "-q", "tests/keys/k")
        gone = self.commit("removed")
        self.assertEqual(self.run_cli("--commit", gone, "--allow", al).returncode, 0)
        self.git("checkout", "-q", "master")
        # the right bytes and a fingerprint that is not theirs: ssh-keygen -lf decides too
        al2 = self.allow("key tests/keys/k %s %s\n" % (other_fp, sha), "allow2.txt")
        r = self.run_cli("--commit", first, "--allow", al2)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("ssh-keygen -lf gives another fingerprint", r.stdout)
        # a key entry allows only the private-key rule: a token in the same file is not allowed by it
        self.put("tests/keys/k", key + ("aws = %s\n" % token()).encode())
        fourth = self.commit("token beside the key")
        al3 = self.allow("key tests/keys/k %s %s\n" % (fp, hashlib.sha256(key + b"x").hexdigest()), "allow3.txt")
        r = self.run_cli("--commit", fourth, "--allow", al3)
        self.assertEqual(r.returncode, 1)
        self.assertIn("aws-access-token tests/keys/k", r.stdout)

    def test_a_pinned_finding_passes_and_an_unpinned_one_fails(self):
        self.put("conf.py", ("aws_key = '%s'\n" % token()).encode())
        first = self.commit("token")
        doc = json.loads(self.run_cli("--commit", first, "--json").stdout)
        pin = doc["findings"][0]["fingerprint"]
        self.assertEqual(pin, "%s:conf.py:aws-access-token:1" % first)
        al = self.allow("finding %s\n" % pin)
        r = self.run_cli("--commit", first, "--allow", al)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass 1 commits, 1 allowed"), r.stderr)
        self.put("conf.py", ("aws_key = '%s'\nother = '%s'\n" % (token(), token())).encode())
        second = self.commit("two more")
        r = self.run_cli("--range", "%s..%s" % (self.base, second), "--allow", al)
        self.assertEqual(r.returncode, 1)
        self.assertTrue(r.stdout.splitlines()[-1].startswith("secret-scan fail 2 commits, 1 allowed, 2 not allowed: "), r.stdout)
        self.assertNotIn(first, r.stdout.splitlines()[-1])
        res = self.scan(range="%s..%s" % (self.base, second), allow_path=al)
        self.assertEqual([f.fingerprint for f in res.allowed], [pin])
        self.assertEqual(sorted(f.line for f in res.findings), [1, 2])

    def test_a_malformed_or_unreadable_allowlist_fails_even_with_nothing_found(self):
        head = self.commit("empty")
        key, fp = self.keypair()
        sha = hashlib.sha256(key).hexdigest()
        bad = ["rule generic-api-key",                                  # no rule disables
               "path tests/*",                                          # no path globs
               "key tests/keys/* %s %s" % (fp, sha),
               "key /abs/k %s %s" % (fp, sha),
               "key ../k %s %s" % (fp, sha),
               "key tests/k %s" % fp,
               "key tests/k MD5:aa %s" % sha,
               "key tests/k %s %s" % (fp, sha[:-1]),
               "key tests/k %s %s\nkey tests/k %s %s" % (fp, sha, fp, sha),
               "finding conf.py:aws-access-token:1",                    # a pin names its commit
               "finding %s:conf.py:aws-access-token" % head,
               "finding",
               "gitleaks:allow"]
        for i, text in enumerate(bad):
            al = self.allow(text + "\n", "bad%d.txt" % i)
            r = self.run_cli("--commit", head, "--allow", al)
            self.assertEqual(r.returncode, 1, text)
            self.assertTrue(r.stdout.splitlines()[-1].startswith("secret-scan fail: allowlist: "), (text, r.stdout))
            self.assertFalse(self.scan(commit=head, allow_path=al).ok, text)
        r = self.run_cli("--commit", head, "--allow", os.path.join(self.t, "none.txt"))
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not exist", r.stdout)
        unreadable = self.allow("", "unreadable.txt")
        os.chmod(unreadable, 0)
        if not os.access(unreadable, os.R_OK):                          # root reads it anyway
            r = self.run_cli("--commit", head, "--allow", unreadable)
            self.assertEqual(r.returncode, 1)
            self.assertIn("cannot be read", r.stdout)
        ok = self.allow("\n# comment\n   # indented comment\nfinding %s:conf.py:aws-access-token:1\n" % head, "ok.txt")
        self.assertEqual(self.run_cli("--commit", head, "--allow", ok).returncode, 0)

    def test_the_default_allowlist_is_outside_the_repository_and_named_by_the_project(self):
        """Without --project the allowlist is the stored project's (CONF/projects/NAME.json whose repo.path is the repository, a linked worktree of
        it too), never the one the directory's name gives; with no stored project it is empty (fail closed) and a note on standard error says so."""
        self.put("conf.py", ("aws_key = '%s'\n" % token()).encode())
        head = self.commit("token")
        pin = "finding %s:conf.py:aws-access-token:1\n" % head
        allows = os.path.join(self.conf, "secret-scan")
        self.put("proj.allow", pin.encode(), where=allows)           # the directory's name: never read without --project
        r = self.run_cli("--commit", head)                              # no stored project: an empty allowlist, and a note
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("secret-scan: note: no stored project has the repository of %s, so the allowlist is empty and allows nothing" % self.repo, r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail 1 commits, 0 allowed, 1 not allowed: aws-access-token conf.py %s 1" % head)
        r = self.run_cli("--commit", head, "--json")
        self.assertIsNone(json.loads(r.stdout)["allowlist"])
        self.assertIn("secret-scan: note: no stored project", r.stderr)
        self.assertIsNone(S.project_of(self.repo))
        self.put("acme.json", json.dumps({"schema": 1, "project": "acme", "repo": {"path": self.repo}}).encode(), where=os.path.join(self.conf, "projects"))
        self.put("other.json", json.dumps({"schema": 1, "project": "other", "repo": {"path": self.t}}).encode(), where=os.path.join(self.conf, "projects"))
        self.assertEqual(S.project_of(self.repo), "acme")
        r = self.run_cli("--commit", head)                              # the stored project acme, whose allowlist does not exist yet: empty
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertEqual(r.stderr, "")
        self.put("acme.allow", pin.encode(), where=allows)
        r = self.run_cli("--commit", head)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass 1 commits, 1 allowed"), r.stdout)
        r = self.run_cli("--commit", head, "--json")
        self.assertEqual(json.loads(r.stdout)["allowlist"], os.path.join(allows, "acme.allow"))
        wt = os.path.join(self.t, "clone")                              # a linked worktree named clone: still acme's repository
        self.git("worktree", "add", "-q", "--detach", wt, head)
        r = self.run_cli("--commit", head, cwd=wt)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass 1 commits, 1 allowed"), r.stdout)
        r = self.run_cli("--tree", wt)                                  # a tree in it: acme's allowlist, whose pin never matches in tree mode
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stderr, "")
        r = self.run_cli("--commit", head, "--project", "other")
        self.assertEqual(r.returncode, 1)
        self.put("other.allow", b"nonsense\n", where=allows)
        r = self.run_cli("--commit", head, "--project", "other")
        self.assertIn("secret-scan fail: allowlist: ", r.stdout)
        self.assertEqual(self.run_cli("--commit", head, "--project", "../x").returncode, 2)
        self.assertEqual(S.default_allow_path("p"), os.path.join(self.conf, "secret-scan", "p.allow"))
        # two stored projects that name the repository: no allowlist is guessed
        self.put("twin.json", json.dumps({"repo": {"path": wt}}).encode(), where=os.path.join(self.conf, "projects"))
        self.assertIsNone(S.project_of(self.repo))
        r = self.run_cli("--commit", head)
        self.assertEqual(r.returncode, 1)
        self.assertIn("secret-scan: note: no stored project", r.stderr)

    def test_the_repositorys_gitleaks_files_and_inline_allows_allow_nothing(self):
        self.put("conf.py", ("aws_key = '%s'  # gitleaks:allow\n" % token()).encode())
        first = self.commit("inline allow")
        self.put(".gitleaksignore", ("%s:conf.py:aws-access-token:1\n" % first).encode())
        self.put(".gitleaks.toml", b'[allowlist]\npaths = ["conf.py"]\nregexes = ["AKIA"]\n')
        head = self.commit("ignore files")
        r = self.run_cli("--range", "%s..%s" % (self.base, head))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("aws-access-token conf.py %s 1" % first, r.stdout)
        r = self.run_cli("--tree", self.repo)                           # a tree with a .gitleaksignore is not scanned
        self.assertEqual(r.returncode, 1)
        self.assertIn(".gitleaksignore, which gitleaks would honour", r.stdout)
        os.unlink(os.path.join(self.repo, ".gitleaksignore"))
        r = self.run_cli("--tree", self.repo)                           # the tree's .gitleaks.toml is not read
        self.assertEqual(r.returncode, 1)
        self.assertIn("aws-access-token conf.py - 1", r.stdout)

    def test_a_tree_is_scanned_and_its_key_entries_are_checked_against_the_files(self):
        key, fp = self.keypair()
        tree = os.path.join(self.t, "tree")
        self.put("keys/k", key, where=tree)
        self.put("notes.txt", b"plain\n", where=tree)
        al = self.allow("key keys/k %s %s\n" % (fp, hashlib.sha256(key).hexdigest()))
        r = self.run_cli("--tree", tree, "--allow", al)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass tree, 1 allowed"), r.stderr)
        self.put("keys/k", key + b"\n", where=tree)
        r = self.run_cli("--tree", tree, "--allow", al)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail tree, 0 allowed, 1 not allowed: private-key keys/k - 1")
        self.assertTrue(S.scan(self.repo, tree=tree, allow_path=al).findings)

    @unittest.skipIf(os.geteuid() == 0, "root reads a file of mode 000")
    def test_a_tree_with_a_path_that_cannot_be_read_fails(self):
        """The case of the third sign-off review (R2): gitleaks dir passes over a file or a directory it cannot open with a warning, which
        --log-level=error hides, and exits 0, so a key in a mode-000 file and one in a mode-000 directory gave a pass. The scan now fails
        without one and names the path; with the modes back the two keys are found. A broken symbolic link and a fifo are not read by gitleaks
        and do not fail the scan."""
        key, _ = self.keypair()
        tree = os.path.join(self.t, "tree")
        self.put("plain.txt", b"plain\n", where=tree)
        locked_file = self.put("locked", key, where=tree)
        locked_dir = os.path.join(tree, "closed")
        self.put("closed/id_key", key, where=tree)
        os.symlink(os.path.join(self.t, "no-such-file"), os.path.join(tree, "dangling"))
        os.mkfifo(os.path.join(tree, "fifo"))
        r = self.run_cli("--tree", tree)
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn(" 2 not allowed: ", r.stdout.splitlines()[-1])
        try:
            for path, mode in ((locked_file, 0o000), (locked_dir, 0o000), (locked_dir, 0o300)):
                os.chmod(path, mode)
                r = self.run_cli("--tree", tree)
                self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (1, "secret-scan fail: %s cannot be read (Permission denied), and gitleaks "
                                 "passes over a file or directory it cannot open with no error, so the tree would not be scanned whole; nothing was "
                                 "scanned" % path), (oct(mode), r.stdout))
                res = S.scan(self.repo, tree=tree)
                self.assertEqual((res.status, res.findings), ("fail", []))
                os.chmod(path, 0o755 if path == locked_dir else 0o644)
        finally:
            os.chmod(locked_file, 0o644)
            os.chmod(locked_dir, 0o755)

    def test_a_file_gitleaks_dir_passes_over_unread_fails_the_tree(self):
        """The case of review M1: gitleaks dir passes over a file it can read, at debug level and with exit 0, when the first bytes of a
        chunk it reads before any newline are those of an application type (a PDF, a zip, a gzip, ...), whatever the file's name, and when
        its name holds one an archive format claims (.tar, .zip, .gz, ... anywhere in it), so a key in a text file that starts like a PDF
        gave a pass. The tree now fails without a scan and names the file; the scan of the commit that holds the same files reads them as
        text and finds every key. A clean tree passes, and so does one whose magic bytes come after a newline (gitleaks reads that file)."""
        tree = os.path.join(self.t, "tree")
        self.put("plain.txt", b"plain\n", where=tree)
        self.put("later.txt", b"plain\n%PDF-1.4\nPK\x03\x04\n\x1f\x8b\x08\n", where=tree)
        r = self.run_cli("--tree", tree)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass tree, 0 allowed"), r.stderr)
        cases = (("pdf.txt", b"%PDF-1.4\n", "its first bytes are those of application/pdf"),
                 ("zip.txt", b"PK\x03\x04\n", "its first bytes are those of application/zip"),
                 ("gzip.txt", b"\x1f\x8b\x08\n", "its first bytes are those of application/gzip"),
                 ("notes.target.txt", b"notes\n", "its name holds .tar"),
                 ("long.txt", b"a" * (S.CHUNK + S.PEEK) + b"%PDF-1.4\n",
                  "its bytes at %d, where gitleaks reads a chunk before any newline, are those of application/pdf" % (S.CHUNK + S.PEEK)))
        for name, head, why in cases:
            path = self.put(name, head + ('api_key = "%s"\n' % api_value()).encode(), where=tree)
            r = self.run_cli("--tree", tree)
            self.assertEqual((r.returncode, r.stdout.splitlines()[-1]),
                             (1, "secret-scan fail: %s is a file gitleaks dir passes over unread with no error (%s), so the tree would not be "
                                 "scanned whole; nothing was scanned (the scan of commits, --range or --commit, reads it as text)" % (path, why)), name)
            res = S.scan(self.repo, tree=tree)
            self.assertEqual((res.status, res.findings), ("fail", []), name)
            os.remove(path)
            self.put(name, head + ('api_key = "%s"\n' % api_value()).encode())
        head = self.commit("keys in files gitleaks dir passes over")
        r = self.run_cli("--commit", head)
        self.assertEqual(r.returncode, 1, r.stdout)
        last = r.stdout.splitlines()[-1]
        self.assertIn(" %d not allowed: " % len(cases), last)
        for name, _, _ in cases:
            self.assertIn("generic-api-key %s %s " % (name, head), last)
        self.assertEqual(S._passed_over(tree), None)
        self.put("empty.tar", b"", where=tree)
        self.assertEqual(S._passed_over(tree), None, "an empty file holds nothing to scan")

    def test_what_only_a_merge_commit_adds_is_scanned(self):
        """The case of the sign-off review: base, a feat and a task branch, a --no-ff --no-commit merge of task into feat with a key added before
        the merge commit is made. git log -p shows no diff for a merge, so the range and the commit passed; the remerge diff shows the key. So
        does a conflict resolution that holds a key (reported with the path the merge has), and an octopus merge fails without a scan."""
        key, _ = self.keypair()
        self.git("checkout", "-q", "-b", "feat")
        self.put("f.txt", b"f\n")
        self.commit("f")
        self.git("checkout", "-q", "-b", "task", self.base)
        self.put("t.txt", b"t\n")
        self.commit("t")
        self.git("checkout", "-q", "feat")
        self.git("merge", "-q", "--no-ff", "--no-commit", "task")
        self.put("id_key", key)
        self.git("add", "id_key")
        merge = self.commit("merge task")
        r = self.run_cli("--range", "%s..feat" % self.base)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail 3 commits, 0 allowed, 1 not allowed: private-key id_key %s 1" % merge)
        r = self.run_cli("--commit", "feat")
        self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail 1 commits, 0 allowed, 1 not allowed: private-key id_key %s 1" % merge)
        self.assertNotIn(key.decode().splitlines()[1], r.stdout + r.stderr)
        # a conflict resolved with a key in the resolution: found at the merge, with the path the merge has
        self.git("checkout", "-q", "-b", "c1", self.base)
        self.put("README", b"one\n")
        self.commit("c1")
        self.git("checkout", "-q", "-b", "c2", self.base)
        self.put("README", b"two\n")
        self.commit("c2")
        subprocess.run(["git"] + IDENT + ["-C", self.repo, "merge", "-q", "c1"], capture_output=True)
        self.put("README", b"resolved\n" + key)
        resolved = self.commit("merge c1, resolved")
        r = self.run_cli("--range", "%s..c2" % self.base)
        self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail 3 commits, 0 allowed, 1 not allowed: private-key README %s 2" % resolved, r.stdout)
        # a merge that brings in a pinned finding of a commit in the range finds it once, at that commit: the pin still holds
        self.git("checkout", "-q", "-b", "pinned", self.base)
        self.put("conf.py", ("aws_key = '%s'\n" % token()).encode())
        tok = self.commit("token")
        self.git("checkout", "-q", "-b", "into", self.base)
        self.put("other.txt", b"x\n")
        self.commit("other")
        self.git("merge", "-q", "--no-ff", "-m", "merge pinned", "pinned")
        al = self.allow("finding %s:conf.py:aws-access-token:1\n" % tok)
        r = self.run_cli("--range", "%s..into" % self.base, "--allow", al)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass 3 commits, 1 allowed"), r.stdout)
        # an octopus merge: git shows no remerge diff of it, so the scan fails without one
        for b in ("o1", "o2", "o3"):
            self.git("checkout", "-q", "-b", b, self.base)
            self.put(b + ".txt", b"o\n")
            self.commit(b)
        self.git("merge", "-q", "--no-ff", "--no-commit", "o1", "o2")
        octo = self.commit("octopus")
        for args in (["--range", "%s..o3" % self.base], ["--commit", "o3"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 1, (args, r.stdout))
            self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail: 1 octopus merge(s) (%s), whose own changes git shows no remerge diff of, so "
                             "what only they add cannot be scanned; nothing was scanned" % octo[:12], args)
        self.assertTrue(self.run_cli("--range", "%s..o1" % self.base).returncode == 0)

    def test_a_replace_ref_does_not_hide_an_octopus_merge(self):
        """The case of the second sign-off review (N2): an octopus merge that adds a key, with git replace pointing it at a merge of two parents
        of the same tree. The octopus check read the replacement and found no octopus, gitleaks read the stored octopus (no remerge diff), and
        the scan passed. Every git of the scan reads with replace refs off, so the octopus is refused in range and commit mode. Plain git and the
        scan both run with replace refs on in the caller's environment (no GIT_NO_REPLACE_OBJECTS, which the suite may set), so the scan is
        shown to turn them off itself."""
        key, _ = self.keypair()
        for b in ("o1", "o2", "o3"):
            self.git("checkout", "-q", "-b", b, self.base)
            self.put(b + ".txt", b"o\n")
            self.commit(b)
        self.git("merge", "-q", "--no-ff", "--no-commit", "o1", "o2")
        self.put("id_key", key)
        self.git("add", "id_key")
        octo = self.commit("octopus with a key")
        fake = self.git("commit-tree", octo + "^{tree}", "-p", octo + "^1", "-p", octo + "^2", "-m", "two parents")
        self.git("replace", octo, fake)
        self.assertEqual(len(self.git_replacing("rev-list", "--parents", "-n", "1", octo).split()), 3, "git shows the replacement")
        for args in (["--range", "%s..o3" % self.base], ["--commit", "o3"]):
            r = self.run_cli(*args, drop=("GIT_NO_REPLACE_OBJECTS",))
            self.assertEqual(r.returncode, 1, (args, r.stdout))
            self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail: 1 octopus merge(s) (%s), whose own changes git shows no remerge diff of, so "
                             "what only they add cannot be scanned; nothing was scanned" % octo[:12], args)
        self.assertEqual(S._git_env().get("GIT_NO_REPLACE_OBJECTS"), "1")

    def test_a_graft_file_does_not_hide_an_octopus_merge(self):
        """The case of the third sign-off review (R1): an octopus merge that adds a key, with a line of .git/info/grafts giving it two parents.
        GIT_NO_REPLACE_OBJECTS does not turn grafts off, so the octopus check read two parents, gitleaks read the stored octopus in the private
        clone (no graft there, no remerge diff of an octopus) and the scan passed. A repository with a graft file that is not empty now fails
        the scan of commits without one, in range and commit mode, naming the file; an empty graft file is no graft, and a tree is not read
        through git."""
        key, _ = self.keypair()
        for b in ("o1", "o2", "o3"):
            self.git("checkout", "-q", "-b", b, self.base)
            self.put(b + ".txt", b"o\n")
            self.commit(b)
        self.git("merge", "-q", "--no-ff", "--no-commit", "o1", "o2")
        self.put("id_key", key)
        self.git("add", "id_key")
        octo = self.commit("octopus with a key")
        grafts = os.path.join(self.repo, ".git", "info", "grafts")
        os.makedirs(os.path.dirname(grafts), exist_ok=True)
        self.put(grafts, ("%s %s %s\n" % (octo, self.git("rev-parse", octo + "^1"), self.git("rev-parse", octo + "^2"))).encode())
        self.assertEqual(len(self.git("rev-list", "--parents", "-n", "1", octo).split()), 3, "git reads the grafted parents")
        for args in (["--range", "%s..o3" % self.base], ["--commit", "o3"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 1, (args, r.stdout))
            last = r.stdout.splitlines()[-1]
            self.assertTrue(last.startswith("secret-scan fail: %s has a graft file that is not empty (%s): " % (self.repo, grafts)), (args, last))
            self.assertTrue(last.endswith("which the scan does not follow)"), last)
            self.assertNotIn("pass", last)
        r = self.run_cli("--tree", os.path.join(self.repo))
        self.assertEqual(r.returncode, 1)
        self.assertIn("private-key id_key - 1", r.stdout.splitlines()[-1])
        self.put(grafts, b"")
        for args in (["--range", "%s..o3" % self.base], ["--commit", "o3"]):
            r = self.run_cli(*args)
            self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail: 1 octopus merge(s) (%s), whose own changes git shows no remerge diff of, so "
                             "what only they add cannot be scanned; nothing was scanned" % octo[:12], args)

    def test_no_file_name_or_directory_is_skipped(self):
        """gitleaks' default configuration skips lock files, images, go.sum and node_modules without reading them (its global allowlist): the
        pinned rules have none, so a key in each of them fails, in a tree and in a commit, as it does in a plain file."""
        key, _ = self.keypair()
        names = ["package-lock.json", "logo.svg", "go.sum", "node_modules/a.js", "plain.txt"]
        for n in names:
            self.put(n, key)
        head = self.commit("keys everywhere")
        for args, commit in ((["--tree", self.repo], "-"), (["--commit", head], head), (["--range", "%s..%s" % (self.base, head)], head)):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
            last = r.stdout.splitlines()[-1]
            self.assertIn("5 not allowed: ", last, args)
            for n in names:
                self.assertIn("private-key %s %s 1" % (n, commit), last, (args, n))
            self.assertNotIn(key.decode().splitlines()[1], r.stdout + r.stderr)

    def test_a_go_checksum_line_passes_only_in_a_go_sum(self):
        """The owner's exact-shape exception (2026-12-12): generic-api-key reads a Go checksum line whose module path ends in a key-like word as
        a key with a value, and the rules ignore a line that is exactly MODULE VERSION[/go.mod] h1:HASH in a file named go.sum, in any directory,
        and nothing else. Such lines pass in tree, commit and range mode, a line added in the middle of a go.sum included; a private key, a
        generic key=value secret and a checksum line with anything after it in a go.sum still fail; the same checksum lines in a file of any
        other name are still reported by the rule."""
        mods = ("github.com/example/credentials", "example.com/x/apikey", "golang.org/x/oauth2token")
        sums = lambda: "".join("%s v1.4.2 %s\n%s v1.4.2/go.mod %s\n%s v0.0.0-20200101000000-abcdef123456+incompatible %s\n"
                               % (m, h1(), m, h1(), m, h1()) for m in mods).encode()
        self.put("go.sum", sums())
        self.put("tools/sub/go.sum", sums())
        first = self.commit("go.sum")
        with open(os.path.join(self.repo, "go.sum"), "rb") as f:
            old = f.read().splitlines(keepends=True)
        self.put("go.sum", b"".join(old[:2]) + b"github.com/example/token v2.0.1 " + h1().encode() + b"\n" + b"".join(old[2:]))
        head = self.commit("a line in the middle")
        for args in (["--tree", self.repo], ["--commit", first], ["--commit", head], ["--range", "%s..%s" % (self.base, head)]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, (args, r.stdout, r.stderr))
            self.assertTrue(r.stdout.splitlines()[-1].startswith("secret-scan pass "), (args, r.stdout))
        # a private key, a generic secret and a checksum line with more on it, in a go.sum: still found
        key, _ = self.keypair()
        tail = "github.com/example/credentials v1.4.3 %s // indirect\n" % h1()
        self.put("go.sum", b"".join(old) + ("api_key = \"%s\"\n" % api_value()).encode() + tail.encode() + key)
        leak = self.commit("secrets in go.sum")
        n = len(old)
        want = ["generic-api-key go.sum %%s %d" % (n + 1), "generic-api-key go.sum %%s %d" % (n + 2), "private-key go.sum %%s %d" % (n + 3)]
        for args, commit in ((["--tree", self.repo], "-"), (["--commit", leak], leak), (["--range", "%s..%s" % (head, leak)], leak)):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
            last = r.stdout.splitlines()[-1]
            self.assertIn(" 3 not allowed: ", last, args)
            for w in want:
                self.assertIn(w % commit, last, args)
            self.assertNotIn(key.decode().splitlines()[1], r.stdout + r.stderr)
        # the same checksum lines in a file of another name: the exception does not hold there
        self.put("go.sum", b"".join(old))
        for name in ("deps.txt", "notgo.sum", "go.sum.orig", "vendor/go.sums"):
            self.put(name, b"github.com/example/credentials v1.4.2 " + h1().encode() + b"\n")
        other = self.commit("checksum lines elsewhere")
        for args, commit in ((["--tree", self.repo], "-"), (["--commit", other], other), (["--range", "%s..%s" % (leak, other)], other)):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
            last = r.stdout.splitlines()[-1]
            self.assertIn(" 4 not allowed: ", last, args)
            for name in ("deps.txt", "notgo.sum", "go.sum.orig", "vendor/go.sums"):
                self.assertIn("generic-api-key %s %s 1" % (name, commit), last, (args, name))

    def test_a_generated_value_is_one_the_rule_reports(self):
        """The values of api_value() and h1() are made through generic(), which keeps only one that generic-api-key reports (reported). A value of letters
        only with no stopword and an entropy above the bound is passed over by gitleaks (the rule's allowlist regex of letters only): reported() refuses it,
        generic() goes on to the next value, and the scan reports only the line of api_value()."""
        rnd = random.SystemRandom()
        bound, words, _ = _generic_rule()

        def letters():
            while True:
                v = "".join(rnd.choice(string.ascii_letters) for _ in range(32))
                if entropy(v) > bound and not any(w in v.lower() for w in words):
                    return v

        only, good = letters(), api_value()
        self.assertEqual([reported(v) for v in (only, good, h1()[3:])], [False, True, True])
        made = iter([only, good])
        self.assertEqual(generic(lambda: next(made)), good)
        self.put("conf.txt", ('api_key = "%s"\napi_key = "%s"\n' % (only, good)).encode())
        r = self.run_cli("--tree", self.repo)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (1, "secret-scan fail tree, 0 allowed, 1 not allowed: generic-api-key conf.txt - 2"), r.stderr)

    def test_a_generated_access_key_id_is_one_its_rule_reports(self):
        """token() is made through made(), which keeps only an id that aws-access-token reports (reported). An id of the rule's shape whose entropy is
        at or under the rule's bound (one character repeated) is passed over by gitleaks: reported() refuses it, made() goes on to the next id, and the
        scan reports only the line of token()."""
        rnd = random.SystemRandom()
        low = "AKIA" + rnd.choice(string.ascii_uppercase.replace("A", "") + "234567") * 16
        good = token()
        bound, _, _ = _rule("aws-access-token")
        self.assertTrue(bound > 0 and entropy(low) <= bound < entropy(good), (bound, entropy(low), entropy(good)))
        self.assertEqual([reported(v, "aws-access-token") for v in (low, good)], [False, True])
        ids = iter([low, good])
        self.assertEqual(made("aws-access-token", lambda: next(ids)), good)
        self.put("ids.txt", ("%s\n%s\n" % (low, good)).encode())
        r = self.run_cli("--tree", self.repo)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (1, "secret-scan fail tree, 0 allowed, 1 not allowed: aws-access-token ids.txt - 2"), r.stderr)

    def test_the_rules_are_the_pinned_default_without_its_allowlists(self):
        """RULES is the default configuration of GITLEAKS_VERSION with no global allowlist, no per-rule allowlist by path but the one go.sum
        exception of generic-api-key (an anchored line shape in a file named go.sum, both required) and only the per-rule allowlists the file
        names as kept; it holds no match of its own rules; one that cannot be read fails the scan."""
        import tomllib
        with open(S.RULES, "rb") as f:
            text = f.read()
        conf = tomllib.loads(text.decode())
        self.assertNotIn("allowlist", conf)
        self.assertNotIn("allowlists", conf)
        self.assertNotIn("extend", conf)
        self.assertIn("gitleaks %s" % S.GITLEAKS_VERSION, text.decode())
        ids = [r["id"] for r in conf["rules"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue({"private-key", "aws-access-token", "github-pat", "generic-api-key"} <= set(ids))
        kept = {r["id"] for r in conf["rules"] if r.get("allowlists")}
        self.assertEqual(kept, {"aws-access-token", "gcp-api-key", "generic-api-key", "kubernetes-secret-yaml", "nuget-config-password"})
        by_path = [(r["id"], a) for r in conf["rules"] for a in r.get("allowlists", []) if "paths" in a]
        self.assertEqual(len(by_path), 1, "only the go.sum exception names a path")   # the owner's exact-shape exception, nothing broader
        rid, a = by_path[0]
        self.assertEqual((rid, a.get("condition"), a["paths"], a.get("regexTarget")),
                         ("generic-api-key", "AND", [r"(?:^|/)go\.sum$"], "line"))
        self.assertEqual(len(a["regexes"]), 1)
        self.assertNotIn("stopwords", a)
        self.assertTrue(a["regexes"][0].startswith("^") and a["regexes"][0].endswith("$"), "the checksum shape is anchored at both ends")
        tree = os.path.join(self.t, "rules")
        self.put("gitleaks.toml", text, where=tree)
        r = self.run_cli("--tree", tree)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (0, "secret-scan pass tree, 0 allowed"), r.stdout)
        old = S.RULES
        S.RULES = os.path.join(self.t, "none.toml")
        try:
            res = self.scan(commit="HEAD")
        finally:
            S.RULES = old
        self.assertEqual(res.status, "fail")
        self.assertIn("the rules of the scan, %s, cannot be read" % os.path.join(self.t, "none.toml"), res.reason)

    def test_redact_is_always_given_and_an_unredacted_report_fails(self):
        tools = os.path.join(self.t, "tools")
        os.makedirs(tools)
        log = os.path.join(self.t, "argv")
        self.put("gitleaks", ('#!/bin/sh\nprintf "%%s\\n" "$@" > "%s"\nexec "%s" "$@"\n' % (log, GITLEAKS)).encode(), where=tools)
        os.chmod(os.path.join(tools, "gitleaks"), 0o755)
        secret = token()
        self.put("conf.py", ("aws_key = '%s'\n" % secret).encode())
        head = self.commit("token")
        env = {"PATH": tools + os.pathsep + os.environ["PATH"]}
        for args in (["--commit", head], ["--range", "%s..%s" % (self.base, head)], ["--tree", self.repo], ["--commit", head, "--json"]):
            r = self.run_cli(*args, env=env)
            self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
            self.assertNotIn(secret, r.stdout + r.stderr)
            with open(log) as f:
                argv = f.read().splitlines()
            self.assertIn("--redact=100", argv, args)
            self.assertIn("--ignore-gitleaks-allow=true", argv, args)
            self.assertTrue(any(a.startswith("--config=") for a in argv), args)
            self.assertTrue(any(a.startswith("--report-path=") and a.endswith("/report.json") for a in argv), args)
        # a gitleaks that ignores --redact: the report is refused and the secret is still not printed
        self.put("gitleaks", ('#!/bin/sh\n' + VERSIONED + 'for a; do case $a in --report-path=*) p=${a#--report-path=};; esac; done\n'
                              'printf \'[{"RuleID":"aws-access-token","File":"conf.py","StartLine":1,"Commit":"%s",'
                              '"Fingerprint":"%s:conf.py:aws-access-token:1","Secret":"%s"}]\' > "$p"\nexit 42\n'
                              % (head, head, secret)).encode(), where=tools)
        r = self.run_cli("--commit", head, env=env)
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (1, "secret-scan fail: the gitleaks report holds a secret that is not redacted"))
        self.assertNotIn(secret, r.stdout + r.stderr)

    def test_an_older_gitleaks_scans_nothing_and_never_passes(self):
        tools = os.path.join(self.t, "tools")
        os.makedirs(tools)
        head = self.commit("empty")
        env = {"PATH": tools + os.pathsep + os.environ["PATH"]}
        self.put("gitleaks", b'#!/bin/sh\n[ "$1" = version ] && { echo 8.26.0; exit 0; }\necho scanned >&2; exit 0\n', where=tools)
        os.chmod(os.path.join(tools, "gitleaks"), 0o755)
        for args in (["--commit", head], ["--range", "%s..%s" % (self.base, head)], ["--tree", self.repo]):
            r = self.run_cli(*args, env=env)
            self.assertEqual(r.returncode, 1, (args, r.stdout))
            self.assertRegex(r.stdout.splitlines()[-1], r"^secret-scan fail: gitleaks 8\.26\.0 \(.*\) is older than 8\.27\.0, .*so nothing was scanned\. Replace it")

    def test_a_gitleaks_error_or_a_report_that_disagrees_fails(self):
        tools = os.path.join(self.t, "tools")
        os.makedirs(tools)
        head = self.commit("empty")
        env = {"PATH": tools + os.pathsep + os.environ["PATH"]}
        cases = (("#!/bin/sh\necho 'boom' >&2\nexit 3\n", "secret-scan fail: gitleaks exited 3: boom"),
                 ("#!/bin/sh\nexit 0\n", "secret-scan fail: the gitleaks report cannot be read: "),
                 ("#!/bin/sh\nfor a; do case $a in --report-path=*) p=${a#--report-path=};; esac; done\necho '[]' > \"$p\"\nexit 42\n",
                  "secret-scan fail: gitleaks exited 42 with 0 findings in its report"),
                 ("#!/bin/sh\nfor a; do case $a in --report-path=*) p=${a#--report-path=};; esac; done\necho '{' > \"$p\"\nexit 0\n",
                  "secret-scan fail: the gitleaks report cannot be read: "))
        for script, want in cases:
            self.put("gitleaks", script.replace("\n", "\n" + VERSIONED, 1).encode(), where=tools)
            os.chmod(os.path.join(tools, "gitleaks"), 0o755)
            r = self.run_cli("--commit", head, env=env)
            self.assertEqual(r.returncode, 1, script)
            self.assertTrue(r.stdout.splitlines()[-1].startswith(want), (script, r.stdout))

    def test_a_git_log_that_fails_is_a_scan_that_did_not_run(self):
        """The case of the second sign-off review: when the git log that feeds gitleaks fails (a git older than 2.36 rejects
        --diff-merges=remerge), gitleaks logs it on standard error, writes an empty report and exits 0, and the scan read as a pass with ten
        keys in the commit. A git that rejects the option, one that fails only in gitleaks' own git log, an older git and a gitleaks that writes
        on standard error each fail the scan, in range and commit mode, and never pass."""
        key, _ = self.keypair()
        self.put("id_key", key)
        head = self.commit("a key")
        tools = os.path.join(self.t, "tools")
        os.makedirs(tools)
        real = shutil.which("git")
        env = {"PATH": tools + os.pathsep + os.environ["PATH"]}
        modes = (["--range", "%s..%s" % (self.base, head)], ["--commit", head])

        def fake_git(body):
            self.put("git", ("#!/bin/sh\n%s\nexec %s \"$@\"\n" % (body, real)).encode(), where=tools)
            os.chmod(os.path.join(tools, "git"), 0o755)
        reject = "echo \"fatal: invalid value for '--diff-merges': 'remerge'\" >&2; exit 128;;"
        fake_git("for a; do case $a in --diff-merges=remerge) %s esac; done" % reject)          # as git 2.35 and older answer
        for args in modes:
            r = self.run_cli(*args, env=env)
            self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
            self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail: git log, which gives gitleaks the commits to read, fails: fatal: invalid "
                             "value for '--diff-merges': 'remerge'; nothing was scanned", args)
            self.assertNotIn("secret-scan pass", r.stdout)
        # only gitleaks' own git log (the one with -p) fails: gitleaks says so on standard error and the scan fails on it
        fake_git("case \" $* \" in *\" -p \"*) for a; do case $a in --diff-merges=remerge) %s esac; done;; esac" % reject)
        for args in modes:
            r = self.run_cli(*args, env=env)
            self.assertEqual(r.returncode, 1, (args, r.stdout, r.stderr))
            last = r.stdout.splitlines()[-1]
            self.assertTrue(last.startswith("secret-scan fail: gitleaks wrote to standard error, so what it read cannot be trusted: "), (args, last))
            self.assertTrue(last.endswith("; nothing was scanned"), last)
        # a git older than 2.36, and one whose version cannot be read, are refused before anything is scanned
        for answer, said in (("git version 2.34.1", "git 2.34 is older than 2.36"), ("git version 2.35.9.windows.1", "git 2.35 is older than 2.36"),
                             ("no version here", "git of a version that cannot be read is older than 2.36")):
            fake_git("[ \"$1\" = version ] && { echo '%s'; exit 0; }" % answer)
            for args in modes:
                r = self.run_cli(*args, env=env)
                self.assertEqual(r.returncode, 1, (args, answer, r.stdout))
                self.assertEqual(r.stdout.splitlines()[-1], "secret-scan fail: %s, the first that reads a merge commit as its remerge diff (git log "
                                 "--diff-merges=remerge); nothing was scanned" % said, (args, answer))
        fake_git("[ \"$1\" = version ] && { echo 'git version 2.36.0'; exit 0; }")
        self.assertEqual(self.run_cli("--commit", head, env=env).stdout.splitlines()[-1], "secret-scan fail 1 commits, 0 allowed, 1 not allowed: "
                         "private-key id_key %s 1" % head, "2.36 is new enough")
        self.assertEqual(S.GIT_MIN, (2, 36))
        os.remove(os.path.join(tools, "git"))
        # a gitleaks that writes on standard error, as gitleaks does when its git log fails, with an empty report and exit 0: a fail, in every mode
        self.put("gitleaks", b"#!/bin/sh\n" + VERSIONED.encode() + b"for a; do case $a in --report-path=*) p=${a#--report-path=};; esac; done\necho '[]' > \"$p\"\n"
                             b"echo '[git] fatal: invalid value' >&2\necho 'stderr is not empty' >&2\nexit 0\n", where=tools)
        os.chmod(os.path.join(tools, "gitleaks"), 0o755)
        for args in modes + (["--tree", self.repo],):
            r = self.run_cli(*args, env=env)
            self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (1, "secret-scan fail: gitleaks wrote to standard error, so what it read "
                                                                         "cannot be trusted: stderr is not empty; nothing was scanned"), args)

    def test_a_wrong_call_exits_2(self):
        head = self.commit("empty")
        for args in ([], ["--range", "%s..%s" % (self.base, head), "--commit", head], ["--range", head], ["--range", "%s...%s" % (self.base, head)],
                     ["--range", "nope..%s" % head], ["--commit", "nope"], ["--tree", os.path.join(self.t, "none")], ["--commit"],
                     ["--commit", head, "--commit", head], ["--commit", head, "--force"], ["--commit", head, "extra"]):
            r = self.run_cli(*args)
            self.assertEqual((r.returncode, r.stdout), (2, ""), (args, r.stderr))
            self.assertIn("usage: qargi secret-scan", r.stderr)
        r = self.run_cli("--commit", head, cwd=self.t)                  # not in a repository
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(S.scan(self.repo).status, "usage")
        self.assertEqual(S.scan(self.repo).exit_code(), 2)

    def test_the_help_is_served_by_the_dispatcher(self):
        for args in (["--help"], ["--commit", "HEAD", "-h"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("qargi secret-scan", r.stdout)


if __name__ == "__main__":
    unittest.main()

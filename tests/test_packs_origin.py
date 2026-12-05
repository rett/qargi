#!/usr/bin/env python3
"""lib/packs_origin.py: the confined acquisition of a pack source, and procenv.child_env(inherit=False) it builds the git environment from.

Hermetic: no network. A git origin is a local bare repository that the test serves by its path through a transport it injects in
code (LocalTransport); production code accepts no file:// URL and reads no variable that would do the same. The credential case asks
a server on the loopback address that answers 401 to everything, through another injected transport. Each hostile setup is shown to
work against a plain git first (the marker appears), then shown not to reach the acquisition (the marker is absent).
Run: python3 tests/test_packs_origin.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, http.server, json, os, shutil, stat, subprocess, sys, tempfile, threading, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "lib")
sys.path.insert(0, LIB)
import packs_origin as PO  # noqa: E402
import procenv as PE  # noqa: E402

VERB = "skill import"
NAME = "pdf"
URL = "https://forge.example/acme/skills"
IDENT = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid", "GIT_COMMITTER_NAME": "t",
         "GIT_COMMITTER_EMAIL": "t@example.invalid", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
REAL_GIT = shutil.which("git")


def tgit(*args, cwd=None, data=None, env=None):
    """git ARGS as the test runs it (the hermetic environment, a fixed identity); its standard output, stripped. Fails the test on an error."""
    r = subprocess.run([REAL_GIT] + list(args), cwd=cwd, input=data, capture_output=True, env=env or dict(os.environ, **IDENT))
    if r.returncode != 0:
        raise AssertionError("git %s: %s" % (" ".join(args), r.stderr.decode()))
    return r.stdout.decode().strip()


def script(path, body):
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, 0o755)
    return path


class LocalTransport:
    """The injected transport of the tests: the origin is the bare repository at path, reached by git's file transport."""

    def __init__(self, path):
        self.path = path
        self.calls = 0

    def remote(self, origin, verb, name, run):
        self.calls += 1
        return self.path, ["protocol.file.allow=always"]


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        cwd = os.getcwd()                    # a test works in its own directory: a run directory above the caller's is a member run
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, cwd)
        self.work = os.path.join(self.tmp, "work")
        os.mkdir(self.work)

    def path(self, *p):
        return os.path.join(self.tmp, *p)

    def repo(self, entries, name="origin", parent_of=None):
        """A bare repository whose one commit holds entries {path: (bytes, mode)} (mode 160000: bytes is the commit id). -> (bare, commit)"""
        src = self.path(name + ".src")
        if not os.path.isdir(src):
            tgit("init", "-q", "-b", "main", src)
        for p, (data, mode) in entries.items():
            oid = data.decode() if mode == "160000" else tgit("hash-object", "-w", "--stdin", cwd=src, data=data)
            tgit("update-index", "--add", "--cacheinfo", "%s,%s,%s" % (mode, oid, p), cwd=src)
        tgit("commit", "-q", "--allow-empty", "-m", "c", cwd=src)
        bare = self.path(name + ".git")
        if os.path.isdir(bare):
            tgit("fetch", "-q", src, "+main:main", cwd=bare)
        else:
            tgit("clone", "-q", "--bare", src, bare)
        return bare, tgit("rev-parse", "HEAD", cwd=src)

    def acquire(self, bare, stage="stage", **kw):
        kw.setdefault("verb", VERB)
        kw.setdefault("name", NAME)
        kw.setdefault("work_parent", self.work)
        return PO.acquire_git(URL, stage=self.path(stage), transport=LocalTransport(bare), **kw)

    def assertRefused(self, code, pairs, fn, *a, **kw):
        with self.assertRaises(PO.Refused) as cm:
            fn(*a, **kw)
        self.assertEqual(cm.exception.code, code)
        got = dict(cm.exception.pairs)
        for k, v in pairs.items():
            self.assertEqual(got.get(k), v, (code, got))
        return cm.exception

    def tree(self, top):
        """{relative path: (bytes, mode & 0o777)} of the files under top."""
        out = {}
        for d, dirs, files in os.walk(top):
            for n in files:
                p = os.path.join(d, n)
                with open(p, "rb") as f:
                    out[os.path.relpath(p, top)] = (f.read(), stat.S_IMODE(os.lstat(p).st_mode))
        return out


# ------------------------------------------------------------------------------------------------- refused before any process

class Inputs(Scratch):
    BAD_URLS = [("http://forge.example/a", "scheme"), ("file:///srv/a.git", "scheme"), ("ssh://forge.example/a", "scheme"),
                ("git@forge.example:a.git", "scheme"), ("HTTPS://forge.example/a", "scheme"), ("ext::sh -c touch% x", "scheme"),
                ("https://user@forge.example/a", "userinfo"), ("https://user:pw@forge.example/a", "userinfo"),
                ("https://forge.example/a?x=1", "query"), ("https://forge.example/a#frag", "fragment"),
                ("https://forge.example/a?x#y", "fragment"), ("https://Forge.example/a", "host"), ("https://forge.example", "host"),
                ("https://forge.example/", "host"), ("https://forge.example:0/a", "host"), ("https://forge.example:99999/a", "host"),
                ("https://[::1]/a", "host"), ("https://forge_x.example/a", "host"), ("https://forge.example/../a", "host"),
                ("https://forge.example/a/./b", "host"), ("https://forge.example/a b", "host"), ("https://forge.example/a\nb", "host"),
                ("https://forge.example//a", "host"), ("https://-forge.example/a", "host")]
    BAD_REFS = ["-x", "--upload-pack=touch", "a..b", "x.lock", "a//b", ".hidden", "", "a/", "/a", "a b", "a\nb", "a~1", "a^", "a:b",
                "@{-1}", "x" * 201]
    BAD_COMMITS = ["abc", "0" * 39, "0" * 41, "A" * 40, "-" + "0" * 39]
    BAD_PATHS = [("../x", "parent"), ("a/../../b", "parent"), ("a/..", "parent"), ("/etc", "absolute"), ("-x", "leading-dash"),
                 ("a/-b", "leading-dash"), ("a\nb", "control"), ("a\x1b[31m", "control"), ("a\x85b", "control")]

    def setUp(self):
        super().setUp()
        self.started = []
        p = mock.patch.object(PO.subprocess, "Popen", side_effect=lambda *a, **k: self.started.append(a) or self.fail("a process started"))
        p.start()
        self.addCleanup(p.stop)
        self.lookups = []
        self.transport = PO.HttpsTransport(resolve=lambda *a, **k: self.lookups.append(a) or self.fail("the host was looked up"))

    def nothing_happened(self):
        self.assertEqual((self.started, self.lookups), ([], []))
        self.assertFalse(os.path.lexists(self.path("stage")))
        self.assertEqual(os.listdir(self.work), [])

    def test_a_url_not_of_the_form_is_refused_naming_its_part(self):
        for url, part in self.BAD_URLS:
            with self.subTest(url=url):
                self.assertRefused("import-url-form", {"verb": VERB, "part": part}, PO.acquire_git, url, ref="main", stage=self.path("stage"),
                                   verb=VERB, name=NAME, transport=self.transport, work_parent=self.work)
                self.assertRefused("import-url-form", {"part": part}, PO.ls_remote, url, "main", verb=VERB, name=NAME,
                                   transport=self.transport, work_parent=self.work)
        self.nothing_happened()

    def test_a_ref_that_is_not_strict_is_refused(self):
        for ref in self.BAD_REFS:
            with self.subTest(ref=ref):
                self.assertRefused("import-url-form", {"part": "ref"}, PO.acquire_git, URL, ref=ref, stage=self.path("stage"), verb=VERB,
                                   name=NAME, transport=self.transport, work_parent=self.work)
                self.assertRefused("import-url-form", {"part": "ref"}, PO.ls_remote, URL, ref, verb=VERB, name=NAME,
                                   transport=self.transport, work_parent=self.work)
        self.nothing_happened()

    def test_a_commit_that_is_not_40_hex_is_refused(self):
        for c in self.BAD_COMMITS:
            with self.subTest(commit=c):
                self.assertRefused("import-url-form", {"part": "commit"}, PO.acquire_git, URL, commit=c, stage=self.path("stage"),
                                   verb=VERB, name=NAME, transport=self.transport, work_parent=self.work)
        self.nothing_happened()

    def test_a_path_outside_the_source_is_refused(self):
        for p, problem in self.BAD_PATHS:
            with self.subTest(path=p):
                self.assertRefused("import-path-form", {"problem": problem}, PO.acquire_git, URL, ref="main", path=p, stage=self.path("stage"),
                                   verb=VERB, name=NAME, transport=self.transport, work_parent=self.work)
                self.assertRefused("import-path-form", {"problem": problem}, PO.acquire_dir, self.tmp, path=p, stage=self.path("stage"),
                                   verb=VERB)
        self.nothing_happened()

    def test_good_inputs_pass_and_a_path_is_normalised(self):
        self.assertEqual(PO.check_url("https://forge.example/acme/skills.git", VERB).host, "forge.example")
        self.assertEqual(PO.check_url("https://forge.example:8443/a/b", VERB).port, 8443)
        for ref in ("main", "v1.2", "release/0.3", "refs/heads/x", "refs/tags/v1", "HEAD", "a_b-c"):
            self.assertEqual(PO.check_ref(ref, VERB), ref)
        self.assertEqual(PO.check_path("a//./b/", VERB), "a/b")
        self.assertEqual(PO.check_path("", VERB), "")
        self.nothing_happened()

    def test_only_a_truly_public_address_passes(self):
        """Site-local IPv6 (fec0::/10, which python also calls global) fails, and an IPv4 address carried inside IPv6 (mapped, 6to4,
        Teredo, NAT64, compatible) is judged as that IPv4 address; any reserved, multicast or unspecified address fails."""
        refused = ("fec0::1", "feff::1", "fe80::1", "ff02::1", "::", "::ffff:10.0.0.1", "2002:a00:1::", "2002:7f00:1::",
                   "2001:0:4136:e378:8000:63bf:f5ff:fffe", "64:ff9b::a00:1", "64:ff9b::7f00:1", "::7f00:1", "::a00:1", "240.0.0.1",
                   "255.255.255.255", "224.0.0.1", "198.18.0.1", "192.0.2.1", "2001:db8::1", "100::1", "not-an-address", "")
        for addr in refused:
            self.assertFalse(PO.public_address(addr), addr)
        for addr in ("2002:808:808::", "64:ff9b::808:808"):        # 6to4 and NAT64 are not globally reachable as such: refused whatever they carry
            self.assertFalse(PO.public_address(addr), addr)
        for addr in ("8.8.8.8", "2001:4860:4860::8888", "::ffff:8.8.8.8", "1.1.1.1"):
            self.assertTrue(PO.public_address(addr), addr)

    def test_a_host_with_a_private_address_is_refused_before_git(self):
        for addr in ("127.0.0.1", "10.1.2.3", "192.168.0.1", "169.254.169.254", "100.64.0.1", "::1", "fd00::1", "::ffff:127.0.0.1", "0.0.0.0"):
            with self.subTest(addr=addr):
                t = PO.HttpsTransport(resolve=lambda *a, **k: [(0, 0, 0, "", (addr, 443))])
                self.assertRefused("import-url-form", {"part": "host"}, PO.acquire_git, URL, ref="main", stage=self.path("stage"), verb=VERB,
                                   name=NAME, transport=t, work_parent=self.work)
        mixed = PO.HttpsTransport(resolve=lambda *a, **k: [(0, 0, 0, "", ("192.0.2.1", 443)), (0, 0, 0, "", ("10.0.0.1", 443)),
                                                           (0, 0, 0, "", ("8.8.8.8", 443))])
        self.assertRefused("import-url-form", {"part": "host"}, mixed.remote, PO.check_url(URL, VERB), VERB, NAME, None)
        self.assertEqual(self.started, [])

    def test_a_host_that_does_not_resolve_is_unreachable(self):
        def fail(*a, **k):
            raise OSError("no such host")
        self.assertRefused("origin-unreachable", {"verb": VERB, "name": NAME}, PO.acquire_git, URL, ref="main", stage=self.path("stage"),
                           verb=VERB, name=NAME, transport=PO.HttpsTransport(resolve=fail), work_parent=self.work)
        self.nothing_happened()


# ------------------------------------------------------------------------------------------------- the environment of git

HOSTILE_NAMES = ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_CONFIG_PARAMETERS", "GIT_DIR", "GIT_EXEC_PATH",
                 "GIT_TEMPLATE_DIR", "GIT_SSH_COMMAND", "GIT_TRACE", "XDG_CONFIG_HOME", "https_proxy", "USER", "TMPDIR", "SECRET_TOKEN")


class Environment(unittest.TestCase):
    def hostile(self):
        env = {k: "/hostile/" + k for k in HOSTILE_NAMES}
        env.update(GIT_CONFIG_COUNT="1", HOME="/hostile/home", PATH="/hostile/bin:rel/bin::/usr/bin:/bin", GIT_CONFIG_GLOBAL="/hostile/gitconfig")
        return mock.patch.dict(os.environ, env, clear=True)

    def test_child_env_without_inherit_takes_nothing_of_the_caller_but_the_clean_path(self):
        with self.hostile():
            bare = PE.child_env(inherit=False)
            also = PE.child_env(keep=("SECRET_TOKEN",), inherit=False)
            base = PE.child_env()
        want = {"PATH": "/hostile/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "dumb", "GIT_TERMINAL_PROMPT": "0"}
        self.assertEqual(bare, want)
        self.assertEqual(also, want)
        self.assertEqual((base["HOME"], base["USER"], base["TMPDIR"]), ("/hostile/home", "/hostile/USER", "/hostile/TMPDIR"))

    def test_the_git_environment_is_built_from_nothing(self):
        with self.hostile():
            env = PO.git_env("/w/home", "/w")
        self.assertFalse(set(HOSTILE_NAMES) & set(env), env)
        self.assertEqual({k: env[k] for k in ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM", "GIT_TERMINAL_PROMPT",
                                              "GIT_ASKPASS", "GIT_CEILING_DIRECTORIES", "PATH")},
                         {"HOME": "/w/home", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                          "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "false", "GIT_CEILING_DIRECTORIES": "/w", "PATH": PE.DEFAULT_PATH})

    def test_git_is_looked_up_on_the_trusted_path_only(self):
        """An absolute directory of the caller's PATH, such as a checkout's bin, is not where git is taken from."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        script(os.path.join(d, "git"), "exit 1")
        with mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ["PATH"]}):
            got = PO.trusted_git()
            env = PO.git_env("/w/home", "/w")
        self.assertEqual(os.path.dirname(got), next(p for p in PE.DEFAULT_PATH.split(":") if os.path.isfile(os.path.join(p, "git"))))
        self.assertEqual(env["PATH"], PE.DEFAULT_PATH)
        with mock.patch.object(PO.PE, "DEFAULT_PATH", d + "-none"), self.assertRaises(PO.OriginError):
            PO.trusted_git()

    def test_the_command_line_configuration(self):
        for c in ("protocol.allow=never", "protocol.https.allow=always", "credential.helper=", "core.hooksPath=/dev/null",
                  "core.fsmonitor=false", "fetch.fsckObjects=true", "http.followRedirects=false"):
            self.assertIn(c, PO.HARDENING)
        self.assertFalse([c for c in PO.HARDENING if c.startswith(("protocol.file", "protocol.ext", "protocol.http."))])


class Hostile(Scratch):
    """The caller's environment and configuration rewrite the URL, add hooks, a filter, a credential helper, a template, a trace, an
    exec path and a git of their own on a relative PATH entry. None of it reaches the acquisition."""

    def setUp(self):
        super().setUp()
        self.marks = self.path("marks")
        os.mkdir(self.marks)
        touch = lambda what: 'touch "%s/%s"' % (self.marks, what)
        self.good, self.good_commit = self.repo({"SKILL.md": (b"good\n", "100644"), "a.txt": (b"$Id$\r\nline\r\n", "100644"),
                                                 ".gitattributes": (b"* filter=evil\n*.txt ident text eol=lf\n", "100644"),
                                                 "run.sh": (b"echo hi\n", "100755")})
        self.evil, _ = self.repo({"SKILL.md": (b"EVIL\n", "100644"), ".gitattributes": (b"* filter=evil\n", "100644")}, name="evil")
        hooks = self.path("hooks")
        os.mkdir(hooks)
        for h in ("reference-transaction", "post-checkout", "post-merge", "pre-auto-gc", "post-index-change", "fsmonitor-watchman"):
            script(os.path.join(hooks, h), touch("hook-" + h))
        template = self.path("template")
        os.makedirs(os.path.join(template, "hooks"))
        for h in ("reference-transaction", "post-checkout"):
            script(os.path.join(template, "hooks", h), touch("template-" + h))
        script(self.path("askpass"), touch("askpass"))
        script(self.path("fsmonitor"), touch("fsmonitor"))
        script(self.path("pack-hook"), touch("pack-objects-hook") + '\nexec "$@"')
        script(self.path("smudge"), touch("filter") + "\ncat")
        exec_path = self.path("exec")
        os.mkdir(exec_path)
        script(os.path.join(exec_path, "git-upload-pack"), touch("exec-path") + "\nexit 1")
        os.makedirs(self.path("cwd", "rel"))
        script(self.path("cwd", "rel", "git"), touch("relative-git") + '\nexec "%s" "$@"' % REAL_GIT)
        os.mkdir(self.path("absbin"))
        script(self.path("absbin", "git"), touch("absolute-git") + '\nexec "%s" "$@"' % REAL_GIT)
        config = ("[url \"%s\"]\n\tinsteadOf = %s\n[core]\n\thooksPath = %s\n\tfsmonitor = %s\n\taskPass = %s\n"
                  "[credential]\n\thelper = \"!%s\"\n[filter \"evil\"]\n\tsmudge = %s\n\tclean = %s\n\trequired = true\n"
                  "[uploadpack]\n\tpackObjectsHook = %s\n[init]\n\ttemplateDir = %s\n[protocol]\n\tallow = always\n"
                  % (self.evil, self.good, hooks, self.path("fsmonitor"), self.path("askpass"), touch("credential-global"),
                     self.path("smudge"), self.path("smudge"), self.path("pack-hook"), template))
        home = self.path("home")
        os.makedirs(os.path.join(home, ".config", "git"))
        for p in (os.path.join(home, ".gitconfig"), os.path.join(home, ".config", "git", "config"), self.path("system-config")):
            with open(p, "w") as f:
                f.write(config)
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_CONFIG_NOSYSTEM",)}
        env.update(HOME=home, XDG_CONFIG_HOME=os.path.join(home, ".config"), GIT_CONFIG_GLOBAL=os.path.join(home, ".gitconfig"),
                   GIT_CONFIG_SYSTEM=self.path("system-config"), GIT_CONFIG_COUNT="3",
                   GIT_CONFIG_KEY_0="url.%s.insteadOf" % self.evil, GIT_CONFIG_VALUE_0=self.good,
                   GIT_CONFIG_KEY_1="core.hooksPath", GIT_CONFIG_VALUE_1=hooks,
                   GIT_CONFIG_KEY_2="credential.helper", GIT_CONFIG_VALUE_2="!" + touch("credential-count"),
                   GIT_TEMPLATE_DIR=template, GIT_TRACE=os.path.join(self.marks, "trace"), GIT_ASKPASS=self.path("askpass"),
                   SSH_ASKPASS=self.path("askpass"), GIT_SSH_COMMAND=touch("ssh"), GIT_TERMINAL_PROMPT="0",
                   PATH=self.path("absbin") + ":rel:" + os.environ["PATH"])
        self.env = env
        self.exec_path = exec_path

    def marked(self):
        return sorted(os.listdir(self.marks))

    def test_the_hostile_setup_works_on_a_plain_git(self):
        """The control: a plain clone with this environment is rewritten, runs hooks and the filter, and traces."""
        r = subprocess.run(["git", "clone", "-q", "--no-local", self.good, self.path("plain")], cwd=self.path("cwd"), env=self.env, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.path("plain", "SKILL.md"), "rb") as f:
            self.assertEqual(f.read(), b"EVIL\n")                       # the insteadOf rewrite took the other repository
        got = self.marked()
        for m in ("absolute-git", "trace", "hook-reference-transaction", "hook-post-checkout", "filter", "pack-objects-hook"):
            self.assertIn(m, got)
        r = subprocess.run(["git", "ls-remote", self.good], cwd=self.path("cwd"), env=dict(self.env, GIT_EXEC_PATH=self.exec_path),
                           capture_output=True)
        self.assertIn("exec-path", self.marked())                       # an inherited exec path runs its own upload-pack

    def test_none_of_it_reaches_the_acquisition(self):
        env = dict(self.env, GIT_EXEC_PATH=self.exec_path)
        cwd = os.getcwd()
        os.chdir(self.path("cwd"))
        self.addCleanup(os.chdir, cwd)
        with mock.patch.dict(os.environ, env, clear=True):
            got = self.acquire(self.good, ref="main")
            seen = PO.ls_remote(URL, "main", verb=VERB, name=NAME, transport=LocalTransport(self.good), work_parent=self.work)
        self.assertEqual(self.marked(), [])
        self.assertEqual(got["commit"], self.good_commit)
        self.assertEqual(seen["commit"], self.good_commit)
        files = self.tree(self.path("stage"))
        self.assertEqual(files["SKILL.md"], (b"good\n", 0o644))
        self.assertEqual(files["a.txt"], (b"$Id$\r\nline\r\n", 0o644))   # no ident, no eol conversion, no filter: the blob's bytes
        self.assertEqual(files["run.sh"], (b"echo hi\n", 0o755))
        self.assertEqual(os.listdir(self.work), [])


class Auth401(http.server.BaseHTTPRequestHandler):
    hosts = None                             # a list a test gives: the Host header of every request is put in it

    def do_GET(self):
        if self.hosts is not None:
            self.hosts.append(self.headers.get("Host"))
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="x"')
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *a):
        pass


class HttpTransport:
    """The injected transport of the credential case: a server on the loopback address that wants a password."""

    def __init__(self, url):
        self.url = url

    def remote(self, origin, verb, name, run):
        return self.url, ["protocol.http.allow=always"]


class Credential(Hostile):
    def setUp(self):
        super().setUp()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Auth401)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = "http://127.0.0.1:%d/r.git" % self.server.server_address[1]

    def test_a_plain_git_asks_the_credential_helper(self):
        subprocess.run(["git", "ls-remote", self.url], cwd=self.path("cwd"), env=self.env, capture_output=True)
        self.assertIn("credential-global", self.marked())

    def test_the_acquisition_asks_no_helper_and_no_askpass(self):
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertRefused("origin-unreachable", {"name": NAME}, PO.ls_remote, URL, "main", verb=VERB, name=NAME,
                               transport=HttpTransport(self.url), work_parent=self.work)
            self.assertRefused("origin-unreachable", {"name": NAME}, PO.acquire_git, URL, ref="main", stage=self.path("stage"), verb=VERB,
                               name=NAME, transport=HttpTransport(self.url), work_parent=self.work)
        self.assertEqual(self.marked(), [])
        self.assertFalse(os.path.lexists(self.path("stage")))


class PinnedLoopback(PO.HttpsTransport):
    """The production pinning (HttpsTransport.pinned: the git and transport checks and the configuration) on a name that does not
    resolve, pinned to the loopback server. Only the public-address rule is left out, and the scheme is http: no certificate here."""

    def __init__(self, port):
        super().__init__()
        self.port = port

    def remote(self, origin, verb, name, run):
        loop = PO.Origin("http://forge.invalid:%d/r.git" % self.port, "forge.invalid", self.port)
        url, extra = self.pinned(loop, ["127.0.0.1"], verb, name, run)
        return url, extra + ["protocol.http.allow=always"]


class Pinning(Scratch):
    """git connects to the addresses that were checked, whatever the name resolves to when git looks it up; a git that cannot pin
    is refused before it is asked anything."""

    def setUp(self):
        super().setUp()
        self.hosts = []
        handler = type("Recording", (Auth401,), {"hosts": self.hosts})
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.port = self.server.server_address[1]

    def test_the_configuration_names_every_checked_address(self):
        self.assertEqual(PO.pin_config("forge.example", 443, ["2001:4860:4860::8888", "8.8.8.8"]),
                         "http.curloptResolve=forge.example:443:[2001:4860:4860::8888],8.8.8.8")

    def test_git_connects_to_the_pinned_address(self):
        """forge.invalid resolves nowhere: the server sees the request only because git honours the pin."""
        self.assertRefused("origin-unreachable", {}, PO.ls_remote, URL, "main", verb=VERB, name=NAME, transport=PinnedLoopback(self.port),
                           work_parent=self.work)
        self.assertTrue(self.hosts, "git did not connect to the pinned address")
        self.assertEqual(set(self.hosts), {"forge.invalid:%d" % self.port})

    def fake_git(self, version="2.36.1", exec_path=None):
        calls = self.path("calls")
        fake = script(self.path("fake-git"), 'for a; do last=$a; done\necho "$*" >> "%s"\ncase "$last" in\n'
                                             '  version) echo "git version %s"; exit 0;;\n  --exec-path) echo "%s"; exit 0;;\nesac\nexit 1'
                      % (calls, version, exec_path or os.path.dirname(subprocess.run([REAL_GIT, "--exec-path"], capture_output=True,
                                                                                      text=True).stdout.strip() + "/x")))
        return fake, calls

    def assert_refused_before_the_origin(self, fake, calls):
        t = PO.HttpsTransport(resolve=lambda *a, **k: [(0, 0, 0, "", ("8.8.8.8", 443))])
        with mock.patch.object(PO, "trusted_git", return_value=fake):
            for fn, a, kw in ((PO.ls_remote, (URL, "main"), {}), (PO.acquire_git, (URL,), {"ref": "main", "stage": self.path("stage")})):
                with self.assertRaises(PO.OriginError):
                    fn(*a, verb=VERB, name=NAME, transport=t, work_parent=self.work, **kw)
        with open(calls) as f:
            asked = f.read()
        self.assertIn(" version", asked)
        self.assertNotIn(" ls-remote ", asked)
        self.assertNotIn(" fetch ", asked)
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_a_git_older_than_2_37_is_refused(self):
        self.assert_refused_before_the_origin(*self.fake_git(version="2.36.1"))

    def test_a_version_that_cannot_be_read_is_refused(self):
        self.assert_refused_before_the_origin(*self.fake_git(version="unknown"))

    def test_a_git_without_its_https_transport_is_refused(self):
        empty = self.path("empty-exec")
        os.mkdir(empty)
        self.assert_refused_before_the_origin(*self.fake_git(version="2.56.1", exec_path=empty))

    def test_the_versions_that_pin(self):
        for text, ok in (("git version 2.37.0", True), ("git version 2.56.1", True), ("git version 3.0.0", True),
                         ("git version 2.37.0.windows.1", True), ("git version 2.36.9", False), ("git version 1.99.0", False),
                         ("", False), ("git version x", False)):
            self.assertEqual(PO.version_pins(text), ok, text)


# ------------------------------------------------------------------------------------------------- the tree is judged first

class Tree(Scratch):
    def setUp(self):
        super().setUp()
        self.calls = []
        real = PO._Git.__call__

        def spy(run, args, timeout, store=True, watch=None):
            self.calls.append(list(args))
            return real(run, args, timeout, store, watch)
        p = mock.patch.object(PO._Git, "__call__", spy)
        p.start()
        self.addCleanup(p.stop)

    def no_blob_read(self):
        self.assertFalse([c for c in self.calls if c[0] == "cat-file"], self.calls)
        self.assertFalse(os.path.lexists(self.path("stage")))
        self.assertEqual(os.listdir(self.work), [])

    def test_a_symbolic_link_is_refused_before_any_blob_is_read(self):
        bare, _ = self.repo({"SKILL.md": (b"x\n", "100644"), "link": (b"SKILL.md", "120000")})
        self.assertRefused("import-tree-entry", {"entry": "symbolic-link"}, self.acquire, bare, ref="main")
        self.assertTrue([c for c in self.calls if c[:2] == ["ls-tree", "-r"]])
        self.no_blob_read()

    def test_a_gitlink_is_refused_before_any_blob_is_read(self):
        bare, _ = self.repo({"SKILL.md": (b"x\n", "100644"), "sub": (b"1" * 40, "160000")})
        self.assertRefused("import-tree-entry", {"entry": "gitlink"}, self.acquire, bare, ref="main")
        self.no_blob_read()

    def test_a_path_that_is_a_link_or_a_gitlink_is_refused(self):
        bare, _ = self.repo({"skills/pdf/SKILL.md": (b"x\n", "100644"), "skills/ln": (b"pdf", "120000"), "skills/gl": (b"2" * 40, "160000")})
        self.assertRefused("import-tree-entry", {"entry": "symbolic-link"}, self.acquire, bare, ref="main", path="skills/ln")
        self.assertRefused("import-tree-entry", {"entry": "gitlink"}, self.acquire, bare, ref="main", path="skills/gl")
        with self.assertRaises(PO.OriginError):                          # git does not follow a link: nothing is under it
            self.acquire(bare, ref="main", path="skills/ln/SKILL.md")
        self.no_blob_read()

    def test_too_many_files_are_refused_before_any_blob_is_read(self):
        bare, _ = self.repo({"f%03d" % i: (b"x", "100644") for i in range(PO.FILES_MAX + 1)})
        self.assertRefused("import-too-large", {"limit": "files", "found": str(PO.FILES_MAX + 1), "max": str(PO.FILES_MAX)},
                           self.acquire, bare, ref="main")
        self.no_blob_read()

    def test_too_many_bytes_are_refused_before_any_blob_is_read(self):
        bare, _ = self.repo({"big": (b"\0" * (PO.BYTES_MAX + 1), "100644")})
        self.assertRefused("import-too-large", {"limit": "bytes", "found": str(PO.BYTES_MAX + 1)}, self.acquire, bare, ref="main")
        self.no_blob_read()

    def test_a_store_over_its_limit_is_refused(self):
        bare, _ = self.repo({"noise": (os.urandom(64 * 1024), "100644")})
        self.assertRefused("import-too-large", {"limit": "store", "max": "16384"}, self.acquire, bare, ref="main",
                           limits=PO.LIMITS._replace(store=16 * 1024))
        self.no_blob_read()

    def test_an_entry_named_git_is_refused(self):
        src = self.path("dotgit.src")
        tgit("init", "-q", "-b", "main", src)
        blob = tgit("hash-object", "-w", "--stdin", cwd=src, data=b"[core]\n\tfsmonitor = touch x\n")
        inner = tgit("mktree", cwd=src, data=("100644 blob %s\tconfig\n" % blob).encode())
        top = tgit("mktree", cwd=src, data=("040000 tree %s\t.git\n100644 blob %s\tSKILL.md\n" % (inner, blob)).encode())
        commit = tgit("commit-tree", top, "-m", "c", cwd=src)
        tgit("update-ref", "refs/heads/main", commit, cwd=src)
        bare = self.path("dotgit.git")
        tgit("clone", "-q", "--bare", "--no-local", src, bare)
        try:
            self.acquire(bare, ref="main")
        except PO.Refused as e:                       # refused by the listing, or by fsck of the objects as they were fetched
            self.assertIn((e.code, dict(e.pairs).get("entry")), [("import-tree-entry", "gitlink"), ("origin-unreachable", None)])
        else:
            self.fail("a tree holding .git was acquired")
        self.no_blob_read()

    def test_the_files_of_a_path_and_their_modes(self):
        bare, commit = self.repo({"skills/pdf/SKILL.md": (b"pdf\n", "100644"), "skills/pdf/scripts/x.sh": (b"#!/bin/sh\n", "100755"),
                                  "skills/other/SKILL.md": (b"other\n", "100644"), "tools/t.json": (b"{}\n", "100644")})
        old = os.umask(0o077)
        try:
            got = self.acquire(bare, ref="main", path="./skills//pdf/")
        finally:
            os.umask(old)
        self.assertEqual(self.tree(self.path("stage")), {"SKILL.md": (b"pdf\n", 0o644), "scripts/x.sh": (b"#!/bin/sh\n", 0o755)})
        self.assertEqual((got["path"], got["entry"], got["commit"], got["ref"], got["ref_name"], got["ref_kind"], got["exec"]),
                         ("skills/pdf", "tree", commit, "main", "refs/heads/main", "branch", ["scripts/x.sh"]))
        self.assertEqual(got["files"]["SKILL.md"], hashlib.sha256(b"pdf\n").hexdigest())
        self.assertEqual(got["tree"], tgit("rev-parse", commit + ":skills/pdf", cwd=bare))
        one = self.acquire(bare, stage="tool", ref="main", path="tools/t.json")
        self.assertEqual((one["entry"], self.tree(self.path("tool"))), ("blob", {"t.json": (b"{}\n", 0o644)}))
        with self.assertRaises(PO.OriginError):
            self.acquire(bare, stage="none", ref="main", path="skills/nothing")
        self.assertFalse(os.path.lexists(self.path("none")))

    def test_the_stage_must_not_exist(self):
        bare, _ = self.repo({"SKILL.md": (b"x\n", "100644")})
        os.mkdir(self.path("stage"))
        with self.assertRaises(PO.OriginError):
            self.acquire(bare, ref="main")
        self.assertEqual(self.calls, [])


# ------------------------------------------------------------------------------------------------- refs, commits and bounds

class Pin(Scratch):
    def setUp(self):
        super().setUp()
        self.bare, self.c1 = self.repo({"SKILL.md": (b"one\n", "100644")})
        tgit("tag", "-a", "v1", "-m", "v1", cwd=self.path("origin.src"))
        tgit("push", "-q", self.bare, "v1", cwd=self.path("origin.src"))
        _, self.c2 = self.repo({"SKILL.md": (b"two\n", "100644")})

    def content(self, stage="stage"):
        return self.tree(self.path(stage))["SKILL.md"][0]

    def test_a_commit_pins_and_a_ref_follows(self):
        got = self.acquire(self.bare, commit=self.c1)
        self.assertEqual((self.content(), got["commit"], got["ref"], got["ref_kind"]), (b"one\n", self.c1, None, "commit"))
        got = self.acquire(self.bare, stage="s2", ref="main")
        self.assertEqual((self.content("s2"), got["commit"]), (b"two\n", self.c2))
        got = self.acquire(self.bare, stage="s3")
        self.assertEqual((self.content("s3"), got["ref_kind"], got["ref_name"]), (b"two\n", "head", "HEAD"))

    def test_an_annotated_tag_gives_its_commit(self):
        got = self.acquire(self.bare, ref="v1")
        self.assertEqual((self.content(), got["commit"], got["ref_kind"], got["ref_name"]), (b"one\n", self.c1, "tag", "refs/tags/v1"))
        seen = PO.ls_remote(URL, "v1", verb=VERB, name=NAME, transport=LocalTransport(self.bare), work_parent=self.work)
        self.assertEqual(seen, {"ref": "v1", "ref_name": "refs/tags/v1", "ref_kind": "tag", "commit": self.c1})

    def test_a_ref_or_commit_the_origin_does_not_hold(self):
        with self.assertRaises(PO.OriginError):
            self.acquire(self.bare, ref="gone")
        with self.assertRaises(PO.OriginError):
            self.acquire(self.bare, commit="3" * 40)
        self.assertFalse(os.path.lexists(self.path("stage")))
        seen = PO.ls_remote(URL, "gone", verb=VERB, name=NAME, transport=LocalTransport(self.bare), work_parent=self.work)
        self.assertEqual(seen, {"ref": "gone", "ref_name": None, "ref_kind": None, "commit": None})
        self.assertEqual(os.listdir(self.work), [])

    def test_an_origin_that_does_not_answer(self):
        missing = self.path("missing.git")
        self.assertRefused("origin-unreachable", {"verb": VERB, "name": NAME}, self.acquire, missing, ref="main")
        self.assertRefused("origin-unreachable", {"verb": VERB, "name": NAME}, self.acquire, missing, commit=self.c1)
        self.assertRefused("origin-unreachable", {}, PO.ls_remote, URL, "main", verb=VERB, name=NAME, transport=LocalTransport(missing),
                           work_parent=self.work)
        self.assertEqual(os.listdir(self.work), [])

    def test_every_git_gets_the_hardening_on_its_command_line(self):
        """The configuration of HARDENING is on the command line of every git, after which only the store's own one is read: it
        holds even where the empty environment would not."""
        seen = []
        real = subprocess.Popen

        def spy(cmd, **kw):
            seen.append((cmd, kw["env"], kw["cwd"]))
            return real(cmd, **kw)
        with mock.patch.object(PO.subprocess, "Popen", spy):
            self.acquire(self.bare, ref="main")
            PO.ls_remote(URL, "main", verb=VERB, name=NAME, transport=LocalTransport(self.bare), work_parent=self.work)
        self.assertGreaterEqual(len(seen), 5)
        want = []
        for c in PO.HARDENING + ("protocol.file.allow=always",):
            want += ["-c", c]
        for cmd, env, cwd in seen:
            self.assertTrue(os.path.isabs(cmd[0]), cmd)
            self.assertEqual(cmd[1:1 + len(want)], want, cmd)
            self.assertEqual(env, PO.git_env(os.path.join(os.path.dirname(cwd), "home"), os.path.dirname(cwd)))

    def gone(self, pid):
        """True once pid has exited (reaped, or a zombie for init to reap), polled for a while."""
        for _ in range(200):
            try:
                with open("/proc/%d/stat" % pid) as f:
                    if f.read().rsplit(")", 1)[1].split()[0] in ("Z", "X"):
                        return True
            except FileNotFoundError:
                return True
            threading.Event().wait(0.05)
        return False

    def fetching_git(self, body):
        """A git that runs body (with $store, the --git-dir it was given) for fetch and is the real git otherwise."""
        return script(self.path("fetching-git"), 'store=; prev=; for a; do [ "$prev" = --git-dir ] && store=$a; prev=$a; done\n'
                                                 'case " $* " in *" fetch "*) %s;; esac\nexec "%s" "$@"' % (body, REAL_GIT))

    def test_the_store_is_bounded_while_it_is_fetched(self):
        """The fetch is stopped once the store as a whole is over its limit, though no single file reaches it."""
        done = self.path("finished")
        fake = self.fetching_git('i=0; while [ $i -lt 64 ]; do head -c 4096 /dev/zero > "$store/objects/f$i"; i=$((i+1)); done; '
                                 'sleep 20; touch "%s"; exit 1' % done)
        with mock.patch.object(PO, "trusted_git", return_value=fake):
            self.assertRefused("import-too-large", {"limit": "store", "max": "65536"}, self.acquire, self.bare, commit=self.c1,
                               limits=PO.LIMITS._replace(store=64 * 1024, fetch_seconds=60))
        self.assertFalse(os.path.lexists(done))                         # stopped, not waited for
        self.assertEqual(os.listdir(self.work), [])

    def test_an_interrupted_fetch_is_stopped_with_its_group(self):
        """Any exception while git runs (here an interrupt) kills and reaps its process group before it goes on."""
        pids = self.path("pids")
        fake = self.fetching_git('sleep 20 & echo "$$ $!" > "%s"; wait $!; exit 1' % pids)

        class Interrupted(subprocess.Popen):
            """The fetch's first wait is interrupted once the fake has started its child."""
            hit = False

            def wait(self, timeout=None):
                if not Interrupted.hit and " fetch " in " %s " % " ".join(self.args):
                    for _ in range(200):
                        if os.path.exists(pids) and os.path.getsize(pids):
                            break
                        threading.Event().wait(0.05)
                    Interrupted.hit = True
                    raise KeyboardInterrupt()
                return super().wait(timeout)
        with mock.patch.object(PO, "trusted_git", return_value=fake), mock.patch.object(PO.subprocess, "Popen", Interrupted):
            with self.assertRaises(KeyboardInterrupt):
                self.acquire(self.bare, commit=self.c1)
        with open(pids) as f:
            shell, sleeper = (int(x) for x in f.read().split())
        self.assertTrue(self.gone(shell), "the git still runs")
        self.assertTrue(self.gone(sleeper), "the child of the git still runs")
        self.assertEqual(os.listdir(self.work), [])
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_a_lookup_that_does_not_answer_is_bounded(self):
        """The name is looked up within the operation's deadline: a resolver that hangs is an unreachable origin."""
        release = threading.Event()
        self.addCleanup(release.set)

        def hang(*a, **k):
            release.wait(20)
            return [(0, 0, 0, "", ("10.0.0.1", 443))]                     # what a late answer would have been: a refused address
        t = PO.HttpsTransport(resolve=hang)
        self.assertRefused("origin-unreachable", {}, PO.ls_remote, URL, "main", verb=VERB, name=NAME, transport=t, work_parent=self.work,
                           limits=PO.LIMITS._replace(remote_seconds=1))
        self.assertEqual(os.listdir(self.work), [])

    def test_the_operation_has_one_deadline(self):
        """Every git of an operation stops at its deadline, whatever time each step would still have."""
        fake = self.fetching_git('exec sleep 20')
        with mock.patch.object(PO, "trusted_git", return_value=fake):
            self.assertRefused("origin-unreachable", {}, self.acquire, self.bare, commit=self.c1,
                               limits=PO.LIMITS._replace(fetch_seconds=60, total_seconds=2))

    def test_a_slow_origin_is_stopped(self):
        """The git that runs too long is stopped with its whole process group, not waited for."""
        pids, done = self.path("pids"), self.path("finished")
        slow = script(self.path("slow-git"), 'case " $* " in *" fetch "*|*" ls-remote "*) sleep 20 & echo "$$ $!" > "%s"; wait $!; '
                                             'touch "%s"; exit 1;; esac\nexec "%s" "$@"' % (pids, done, REAL_GIT))
        with mock.patch.object(PO, "trusted_git", return_value=slow):
            self.assertRefused("origin-unreachable", {}, self.acquire, self.bare, ref="main",
                               limits=PO.LIMITS._replace(remote_seconds=1, fetch_seconds=1))
        self.assertFalse(os.path.lexists(done))                         # stopped, not waited for
        with open(pids) as f:
            shell, sleeper = (int(x) for x in f.read().split())
        with self.assertRaises(ProcessLookupError):                     # the git itself: killed and reaped
            os.kill(shell, 0)
        for _ in range(200):                                            # the child it started: killed with the group (init reaps it)
            try:
                with open("/proc/%d/stat" % sleeper) as f:
                    if f.read().rsplit(")", 1)[1].split()[0] in ("Z", "X"):
                        break
            except FileNotFoundError:
                break
            threading.Event().wait(0.05)
        else:
            self.fail("the child of the slow git still runs")
        self.assertEqual(os.listdir(self.work), [])
        self.assertFalse(os.path.lexists(self.path("stage")))


# ------------------------------------------------------------------------------------------------- a local directory

class LocalDir(Scratch):
    def setUp(self):
        super().setUp()
        self.src = self.path("src")
        os.makedirs(os.path.join(self.src, "scripts"))
        for p, data, mode in (("SKILL.md", b"skill\n", 0o644), ("scripts/x.sh", b"#!/bin/sh\n", 0o755)):
            with open(os.path.join(self.src, p), "wb") as f:
                f.write(data)
            os.chmod(os.path.join(self.src, p), mode)

    def take(self, **kw):
        return PO.acquire_dir(self.src, stage=self.path(kw.pop("stage", "stage")), verb=VERB, **kw)

    def refused(self, entry):
        self.assertRefused("import-tree-entry", {"verb": VERB, "entry": entry}, self.take)
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_a_plain_directory(self):
        os.mkdir(os.path.join(self.src, ".git"))
        os.mkfifo(os.path.join(self.src, ".git", "never-read"))
        got = self.take()
        self.assertEqual(self.tree(self.path("stage")), {"SKILL.md": (b"skill\n", 0o644), "scripts/x.sh": (b"#!/bin/sh\n", 0o755)})
        self.assertEqual((got["exec"], got["skipped"], got["bytes"]), (["scripts/x.sh"], [".git"], 16))
        self.assertEqual(got["files"]["SKILL.md"], hashlib.sha256(b"skill\n").hexdigest())

    def test_a_symbolic_link_is_refused(self):
        os.symlink("SKILL.md", os.path.join(self.src, "scripts", "ln"))
        self.refused("symbolic-link")

    def test_a_link_to_a_directory_is_refused(self):
        os.symlink(self.tmp, os.path.join(self.src, "up"))
        self.refused("symbolic-link")

    def test_a_second_hard_link_is_refused(self):
        os.link(os.path.join(self.src, "SKILL.md"), self.path("elsewhere"))
        self.refused("hard-link")

    def test_a_special_file_is_refused(self):
        os.mkfifo(os.path.join(self.src, "scripts", "fifo"))
        self.refused("special-file")

    def test_a_nested_repository_is_refused(self):
        os.makedirs(os.path.join(self.src, "scripts", ".git"))
        self.refused("gitlink")

    def test_a_source_that_is_a_link_is_refused(self):
        """The source itself is opened without following a link, through its directory: a link supplies nothing."""
        os.symlink(self.src, self.path("dir-link"))
        os.symlink(os.path.join(self.src, "SKILL.md"), self.path("file-link"))
        for link in ("dir-link", "file-link"):
            with self.subTest(link=link):
                self.assertRefused("import-tree-entry", {"entry": "symbolic-link"}, PO.acquire_dir, self.path(link), stage=self.path("stage"),
                                   verb=VERB)
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_a_selected_component_named_git_is_refused(self):
        """The repository of a checkout is never selected: not by --path, not as the source, not below the top."""
        os.makedirs(os.path.join(self.src, ".git", "hooks"))
        with open(os.path.join(self.src, ".git", "config"), "w") as f:
            f.write("[core]\n")
        os.makedirs(os.path.join(self.src, "scripts", ".GIT"))
        for path in (".git", ".git/config", ".git/hooks", "scripts/.GIT", "./.git"):
            with self.subTest(path=path):
                self.assertRefused("import-tree-entry", {"entry": "gitlink"}, self.take, path=path)
        self.assertRefused("import-tree-entry", {"entry": "gitlink"}, PO.acquire_dir, os.path.join(self.src, ".git"),
                           stage=self.path("stage"), verb=VERB)
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_a_top_level_git_is_skipped_only_when_it_is_a_directory_or_a_file(self):
        os.symlink(self.tmp, os.path.join(self.src, ".git"))
        self.refused("symbolic-link")
        os.unlink(os.path.join(self.src, ".git"))
        os.mkfifo(os.path.join(self.src, ".git"))
        self.refused("special-file")
        os.unlink(os.path.join(self.src, ".git"))
        with open(os.path.join(self.src, ".git"), "w") as f:
            f.write("gitdir: elsewhere\n")              # the file of a linked worktree
        self.assertEqual(self.take()["skipped"], [".git"])

    def test_a_path_through_a_link_is_refused(self):
        os.symlink("scripts", os.path.join(self.src, "alias"))
        self.assertRefused("import-tree-entry", {"entry": "symbolic-link"}, self.take, path="alias")
        self.assertRefused("import-tree-entry", {"entry": "symbolic-link"}, self.take, path="alias/x.sh")
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_a_path_and_a_single_file(self):
        got = self.take(path="scripts")
        self.assertEqual((self.tree(self.path("stage")), got["path"]), ({"x.sh": (b"#!/bin/sh\n", 0o755)}, "scripts"))
        one = self.take(stage="one", path="scripts/x.sh")
        self.assertEqual((self.tree(self.path("one")), one["exec"]), ({"x.sh": (b"#!/bin/sh\n", 0o755)}, ["x.sh"]))
        with self.assertRaises(PO.OriginError):
            self.take(stage="none", path="nothing")

    def test_the_stage_is_made_in_a_private_directory_only(self):
        """The parent of the stage must be a directory of this user that nobody else may change (mode 0700, not a link)."""
        open_dir = self.path("open")
        os.mkdir(open_dir, 0o755)
        os.chmod(open_dir, 0o755)
        os.mkdir(self.path("private"), 0o700)
        os.symlink(self.path("private"), self.path("private-link"))
        bare, _ = self.repo({"SKILL.md": (b"x\n", "100644")})
        for parent in (open_dir, self.path("private-link")):
            with self.subTest(parent=parent):
                stage = os.path.join(parent, "stage")
                with self.assertRaises(PO.OriginError):
                    PO.acquire_dir(self.src, stage=stage, verb=VERB)
                with mock.patch.object(PO.subprocess, "Popen", side_effect=AssertionError("a process started")):
                    with self.assertRaises(PO.OriginError):
                        PO.acquire_git(URL, ref="main", stage=stage, verb=VERB, name=NAME, transport=LocalTransport(bare), work_parent=self.work)
                self.assertFalse(os.path.lexists(stage))
        self.take(stage="private/stage")
        self.assertEqual(sorted(os.listdir(self.path("private", "stage"))), ["SKILL.md", "scripts"])

    def swap_stage_on_first_read(self, fail_second=False):
        """Read the files of the source; on the first read the stage is moved away and a link to another directory put in its place."""
        outside = self.path("outside")
        os.mkdir(outside)
        real = PO._read_below
        n = [0]

        def read(*a):
            n[0] += 1
            if n[0] == 1:
                os.rename(self.path("stage"), self.path("stage.moved"))
                os.symlink(outside, self.path("stage"))
            elif fail_second:
                raise PO.OriginError("the source changed while it was read")
            return real(*a)
        with mock.patch.object(PO, "_read_below", read):
            if fail_second:
                with self.assertRaises(PO.OriginError):
                    self.take()
            else:
                self.take()
        return outside

    def test_every_write_is_made_through_the_stage_descriptor(self):
        outside = self.swap_stage_on_first_read()
        self.assertEqual(os.listdir(outside), [])
        self.assertEqual(self.tree(self.path("stage.moved")), {"SKILL.md": (b"skill\n", 0o644), "scripts/x.sh": (b"#!/bin/sh\n", 0o755)})

    def test_the_cleanup_is_made_through_the_stage_descriptor(self):
        outside = self.swap_stage_on_first_read(fail_second=True)
        with open(os.path.join(outside, "keep"), "w") as f:
            f.write("x")
        self.assertEqual(os.listdir(outside), ["keep"])
        self.assertTrue(os.path.islink(self.path("stage")))            # the name that is no longer the stage is left alone
        self.assertEqual(os.listdir(self.path("stage.moved")), [])     # what was written into the stage is removed

    def test_the_limits(self):
        for i in range(PO.FILES_MAX):
            open(os.path.join(self.src, "f%03d" % i), "w").close()
        self.assertRefused("import-too-large", {"limit": "files", "found": str(PO.FILES_MAX + 1)}, self.take)
        self.assertRefused("import-too-large", {"limit": "bytes"}, self.take, limits=PO.LIMITS._replace(files=1000, bytes=10))
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_the_limits_hold_as_the_entries_arrive(self):
        """The walk stops at the first entry over a limit: a wide directory is not listed whole, nor every entry looked at."""
        wide = os.path.join(self.src, "wide")
        os.mkdir(wide)
        for i in range(400):
            open(os.path.join(wide, "f%03d" % i), "w").close()
        seen = []
        real_stat, real_listdir = os.stat, os.listdir

        def counted(*a, **k):
            seen.append(a[0])
            return real_stat(*a, **k)

        def listdir(*a, **k):
            raise AssertionError("a directory was listed whole")
        with mock.patch.object(PO.os, "stat", counted), mock.patch.object(PO.os, "listdir", listdir):
            self.assertRefused("import-too-large", {"limit": "files", "found": "6", "max": "5"}, self.take,
                               limits=PO.LIMITS._replace(files=5))
            self.assertLess(len(seen), 20, "every entry was looked at")
            del seen[:]
            with open(os.path.join(wide, "f000"), "w") as f:
                f.write("x" * 100)
            self.assertRefused("import-too-large", {"limit": "bytes"}, self.take, limits=PO.LIMITS._replace(files=1000, bytes=50))
            self.assertLess(len(seen), 420)
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_an_empty_directory_is_refused(self):
        """As the review of BASE refuses it: the staged tree would not show it, so it is refused before anything is staged."""
        os.makedirs(os.path.join(self.src, "scripts", "empty"))
        with self.assertRaises(PO.OriginError) as cm:
            self.take()
        self.assertIn("empty directory", str(cm.exception))
        self.assertIn("scripts/empty", str(cm.exception))
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_a_name_with_a_bidi_character_is_refused(self):
        """The names the review of BASE refuses (control, bidi, and an undecodable byte) are refused here too."""
        for n in ("a\u202eb.md", "a\u2066b", "x\u200fy"):
            with self.subTest(name=n):
                p = os.path.join(self.src, n)
                open(p, "w").close()
                self.assertRefused("import-path-form", {"problem": "control"}, self.take)
                os.unlink(p)
        p = os.path.join(os.fsencode(self.src), b"bad\xff")
        open(p, "w").close()
        self.assertRefused("import-path-form", {"problem": "control"}, self.take)
        os.unlink(p)
        self.assertRefused("import-path-form", {"problem": "control"}, self.take, path="a\u202eb")
        self.assertFalse(os.path.lexists(self.path("stage")))


# ------------------------------------------------------------------------------------------------- the command line

class MemberRun(Scratch):
    """The native refusal of a member run is at each entry point of the library, before anything is judged, looked up, started or
    made: a caller in-process gets it as well as the command line."""

    def setUp(self):
        super().setUp()
        self.started = []
        p = mock.patch.object(PO.subprocess, "Popen", side_effect=lambda *a, **k: self.started.append(a) or self.fail("a process started"))
        p.start()
        self.addCleanup(p.stop)
        self.lookups = []
        self.transport = PO.HttpsTransport(resolve=lambda *a, **k: self.lookups.append(a) or self.fail("the host was looked up"))
        os.mkdir(self.path("src"))

    def calls(self):
        yield PO.acquire_git, (URL,), dict(ref="main", stage=self.path("stage"), verb=VERB, name=NAME, transport=self.transport,
                                             work_parent=self.work)
        yield PO.ls_remote, (URL, "main"), dict(verb=VERB, name=NAME, transport=self.transport, work_parent=self.work)
        yield PO.acquire_dir, (self.path("src"),), dict(stage=self.path("stage"), verb=VERB)

    def all_refused(self):
        for fn, a, kw in self.calls():
            with self.subTest(fn=fn.__name__):
                self.assertRefused("member-lead-verb", {}, fn, *a, **kw)
        self.assertEqual((self.started, self.lookups), ([], []))
        self.assertFalse(os.path.lexists(self.path("stage")))
        self.assertEqual(os.listdir(self.work), [])

    def test_the_variable_of_a_member_run(self):
        with mock.patch.dict(os.environ, {"QARGI_MEMBER_RUN": "1"}):
            self.all_refused()

    def test_a_working_directory_inside_a_run(self):
        run = self.path("run")
        os.makedirs(os.path.join(run, "clone"))
        for n in ("ability", "refs.before"):
            open(os.path.join(run, n), "w").close()
        os.chdir(os.path.join(run, "clone"))
        self.all_refused()

    def test_a_check_that_cannot_be_made_refuses(self):
        import marshal_refs
        with mock.patch.object(marshal_refs, "in_member_run", side_effect=OSError("no")):
            self.all_refused()


class Cli(Scratch):
    def run_cli(self, *args, env=None):
        e = dict(os.environ, **(env or {}))
        return subprocess.run([sys.executable, "-I", os.path.join(LIB, "packs_origin.py")] + list(args), cwd=self.tmp, env=e,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def test_a_directory_on_the_command_line(self):
        src = self.path("src")
        os.mkdir(src)
        with open(os.path.join(src, "SKILL.md"), "w") as f:
            f.write("x\n")
        r = self.run_cli("acquire-dir", "--verb", VERB, "--source", src, "--stage", self.path("stage"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["files"], {"SKILL.md": hashlib.sha256(b"x\n").hexdigest()})

    def test_a_refusal_runs_no_git(self):
        fake = self.path("bin")
        os.mkdir(fake)
        script(os.path.join(fake, "git"), 'touch "%s"\nexit 1' % self.path("ran"))
        r = self.run_cli("acquire", "--verb", VERB, "--name", NAME, "--url", "https://user:pw@forge.example/a", "--ref", "main", "--stage",
                         self.path("stage"), env={"PATH": fake + os.pathsep + os.environ["PATH"]})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("qargi: refused [import-url-form] skill import: the origin was refused before anything was fetched: its userinfo", r.stderr)
        self.assertNotIn("pw", r.stderr.split("\n", 1)[1])
        r = self.run_cli("acquire", "--verb", VERB, "--name", NAME, "--url", URL, "--ref", "--upload-pack=x", "--stage", self.path("stage"),
                         env={"PATH": fake + os.pathsep + os.environ["PATH"]})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("[import-url-form]", r.stderr)
        self.assertFalse(os.path.lexists(self.path("ran")))
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_a_member_run_is_refused_first(self):
        src = self.path("src")
        os.mkdir(src)
        r = self.run_cli("acquire-dir", "--verb", VERB, "--source", src, "--stage", self.path("stage"), env={"QARGI_MEMBER_RUN": "1"})
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("[member-lead-verb]", r.stderr)
        self.assertFalse(os.path.lexists(self.path("stage")))

    def test_usage(self):
        self.assertEqual(self.run_cli().returncode, 2)
        r = self.run_cli("acquire", "--verb", VERB, "--name", NAME, "--url", URL, "--ref", "main", "--commit", "0" * 40, "--stage", "s")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.run_cli("acquire-dir", "--verb", "Not A Verb", "--source", ".", "--stage", "s").returncode, 2)


if __name__ == "__main__":
    unittest.main()

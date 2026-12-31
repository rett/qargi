#!/usr/bin/env python3
"""The dispatcher's startup (bin/qargi). Everything it does before a verb runs is one python process (lib/help.py preamble),
counted with a python3 shim on PATH; its output on the paths it owns is byte for byte what tests/fixtures/startup-goldens.json
holds (unknown command, verb and option, a missing project, no repository, a bad cloud binding, and the help pages, which are
the ones lib/help.py show prints); every module under lib/ imports, and every lazily imported part of help.py and cloud.py
runs; the resolved arguments, the exported binding, the current directory, the umask and the exit code of a failed preamble
are what they were. `qargi __guard` (run on every tool call of a member) loads guard.py as an imported module, so its bytecode is cached,
and answers byte for byte as the script did, also from a tool that is read-only. `qargi role list` and `qargi __guard` are timed
against tests/startup-budget.txt (the median of 20 runs; a ceiling only warns, a machine under load is no failure, except one whose
line says `enforced`: the guard's, which fails when the median stays above it in three measurements; shrink-only: a ceiling above
its value at the merge base with origin/develop needs a `# raised: reason` comment). Offline; temporary state.
Run: python3 tests/test_startup.py
     python3 tests/test_startup.py --dump BIN     the goldens as BIN (a bin/qargi) prints them, as JSON: regenerate the fixture
                                                  with the repository's own, or compare two checkouts"""
import hermetic  # first: scrubs the caller's environment
import copy, json, os, re, shutil, stat, subprocess, sys, tempfile, time, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin", "qargi")
LIB = os.path.join(ROOT, "lib")
BUDGET = os.path.join(ROOT, "tests", "startup-budget.txt")
GOLDENS = os.path.join(ROOT, "tests", "fixtures", "startup-goldens.json")
RUNS = 20
VERBS = ("agent for build", "marshal status --brief --no-fetch")
WS = "wrkspc_01QargiQargiQargi"
sys.path.insert(0, LIB)
import commands as C
import help as H

# goldens: (name, setup, env, argv); setup: none, project (run outside its repository), inside, or binding (a cloud binding)
CASES = [
    ("unknown command", "none", {}, ["nosuch"]),
    ("unknown verb", "none", {}, ["role", "nosuchverb"]),
    ("unknown option", "none", {}, ["feature", "list", "--bogus"]),
    ("a verb's missing argument", "none", {}, ["role", "show"]),
    ("missing project, none stored", "none", {}, ["lead", "status"]),
    ("missing project, one stored", "project", {}, ["lead", "status"]),
    ("no repository", "inside", {}, ["feature", "list"]),
    ("bad cloud binding", "binding", {"ANTHROPIC_PROFILE": "other"}, ["project", "show", "alpha"]),
    ("qargi cloud is exempt from the binding", "binding", {"ANTHROPIC_PROFILE": "other"}, ["cloud", "show", "alpha"]),
]
USAGE = [[], ["review", "frob"]]


def base_env():
    env = dict(os.environ)
    for k in ("COLUMNS", "LINES", "NO_COLOR", "ANTHROPIC_PROFILE", "QARGI_PROJECT"):
        env.pop(k, None)
    return env


class Home:

    def __init__(self, setup="none"):
        self.t = tempfile.mkdtemp(prefix="startup.")
        self.conf, self.state, self.repo = (os.path.join(self.t, x) for x in ("conf", "state", "repo"))
        self.env = dict(base_env(), HOME=self.t, QARGI_CONF=self.conf, QARGI_STATE=self.state)
        self.cwd = self.t
        if setup != "none":
            os.makedirs(os.path.join(self.conf, "projects"))
            os.makedirs(self.repo)
            doc = {"repo": {"url": "https://example.com/acme.git", "path": self.repo}, "roles": {"build": {}}}
            if setup == "binding":
                doc["cloud"] = {"profile": "qargi", "workspace_id": WS}
            with open(os.path.join(self.conf, "projects", "alpha.json"), "w") as f:
                json.dump(doc, f)
            if setup == "inside":
                self.cwd = self.repo

    def run(self, argv, bin_=BIN, env=None, trace=False):
        cmd = (["bash", "-x", bin_] if trace else [bin_]) + list(argv)
        return subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, cwd=self.cwd, env=dict(self.env, **(env or {})))

    def preamble(self, argv, env=None):
        return subprocess.run([sys.executable, "-I", os.path.join(LIB, "help.py"), "preamble", *argv], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, cwd=self.cwd, env=dict(self.env, **(env or {})))

    def close(self):
        shutil.rmtree(self.t, True)


def help_pages():
    out = [(["help"], []), (["--help"], []), (["-h"], []), (["help", "--help"], []), (["help", "-h"], []), (["role", "-h"], ["role"]), (["role", "list", "-h"], ["role", "list"])]
    for area in sorted(C.COMMANDS):
        out.append((["help", area], [area]))
        if area not in ("help", "version"):
            out.append(([area, "--help"], [area]))
        for v in (H.verbs_of(area) or {}):
            out += [(["help", area, v], [area, v]), ([area, v, "--help"], [area, v])]
    for t in C.TOPICS:
        out.append((["help", t], [t]))
    return out


def dump(bin_):
    out = {"cases": [], "help": []}
    for name, setup, env, argv in CASES:
        h = Home(setup)
        try:
            r = h.run(argv, bin_, env)
        finally:
            h.close()
        out["cases"].append({"name": name, "setup": setup, "env": env, "argv": argv, "rc": r.returncode, "stdout": r.stdout, "stderr": r.stderr})
    h = Home()
    try:
        for argv, _ in help_pages() + [(u, None) for u in USAGE]:
            r = h.run(argv, bin_)
            out["help"].append({"argv": argv, "rc": r.returncode, "stdout": r.stdout, "stderr": r.stderr})
    finally:
        h.close()
    return out


def read_budget(text):
    out = {}
    for line in text.split("\n"):
        body = line.split("#", 1)[0].strip()
        if not body:
            continue
        *cmd, ms = body.split()
        if not cmd or not ms.isdigit():
            raise ValueError("not 'COMMAND MAX_MS [# comment]': %s" % line)
        out[" ".join(cmd)] = (int(ms), line.split("#", 1)[1] if "#" in line else "")
    return out


def raised_without_reason(old, new):
    return sorted(c for c, (ms, cmt) in new.items() if c in old and ms > old[c][0] and not re.match(r"\s*raised:\s*\S", cmt))


class Goldens(unittest.TestCase):

    def test_the_cases_match_the_fixture(self):
        with open(GOLDENS) as f:
            want = json.load(f)["cases"]
        self.assertEqual([c["name"] for c in want], [c[0] for c in CASES], "the fixture and CASES differ: regenerate it with --dump")
        for case, (name, setup, env, argv) in zip(want, CASES):
            h = Home(setup)
            try:
                r = h.run(argv, env=env)
            finally:
                h.close()
            self.assertEqual((r.returncode, r.stdout, r.stderr), (case["rc"], case["stdout"], case["stderr"]), name)
        for c in want:
            self.assertNotIn("/home/", c["stdout"] + c["stderr"], "a host path in the fixture")

    def test_every_help_page_is_what_help_py_prints(self):
        import contextlib, io

        def shown(words):
            old = H.BOLD, H.width
            H.BOLD, H.width = False, lambda: 100
            try:
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(H.show(list(words)), 0, words)
            finally:
                H.BOLD, H.width = old
            return out.getvalue()
        h = Home()
        try:
            self.assertEqual(shown(["role", "list"]), h.run(["help", "role", "list"]).stdout)
            for argv, words in help_pages():
                r = h.run(argv)
                self.assertEqual((r.returncode, r.stderr), (0, ""), argv)
                self.assertEqual(r.stdout, shown(words), argv)
                self.assertGreater(len(r.stdout), 20, argv)
            overview = shown([])
            for argv in USAGE:
                r = h.run(argv)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", overview), argv)
        finally:
            h.close()


class Imports(unittest.TestCase):

    def test_every_module_under_lib_imports(self):
        names = sorted(n[:-3] for n in os.listdir(LIB) if n.endswith(".py"))
        self.assertGreater(len(names), 20)
        scripts = []
        for n in names:
            r = subprocess.run([sys.executable, "-I", "-c", "import os, sys; sys.path.insert(0, os.environ['QARGI_TEST_LIB']); import %s" % n, "--nope"],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, env=dict(base_env(), QARGI_TEST_LIB=LIB))
            if r.returncode == 2 and "usage" in (r.stdout + r.stderr).lower():
                scripts.append(n)
            else:
                self.assertEqual((r.returncode, r.stderr), (0, ""), n)
        self.assertEqual(scripts, ["review_check"], "a new script under lib/ (it runs at import): give it a main guard")

    def test_the_lazy_parts_of_help_and_cloud_run(self):
        import cloud
        self.assertGreaterEqual(H.width(), 60)
        self.assertEqual(H.wrap("a b", 2), "  a b")
        self.assertEqual(H.th_date('.TH QARGI 1 "2026-01-01" "qargi 1"'), "2026-01-01")
        self.assertIsInstance(H.kept_date(), str)
        self.assertTrue(H.man().startswith(".TH QARGI 1 "))
        self.assertEqual(H.by_type("pack", []), [])
        self.assertIsInstance(H.branches([]), list)
        self.assertEqual(H.field_values("effort"), C.EFFORTS)
        self.assertGreater(len(H.field_values("model")), 0)
        self.assertEqual(H.field_values("model"), C.MODELS)
        self.assertIn(C.MODELS[0], [m for m, _ in H.models()])
        self.assertEqual(H.values(["project", "set", "alpha", "lead.model"]), [(m, "") for m in C.MODELS])
        self.assertEqual(cloud.projects(), [])
        self.assertIsNone(cloud.profiles())
        with self.assertRaises(AttributeError):
            C.NOPE


class Processes(unittest.TestCase):

    def setUp(self):
        self.h = Home("binding")
        self.shim = os.path.join(self.h.t, "shim")
        os.makedirs(self.shim)
        self.log = os.path.join(self.h.t, "python3.log")
        self.real = shutil.which("python3", path=os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if p != os.path.join(hermetic.ROOT, "bin")))
        self.assertTrue(self.real, "no python3 on PATH")
        self.write_shim('#!/bin/sh\nprintf \'%%s\\n\' "$*" >> "$QARGI_TEST_PYLOG"\nexec "%s" "$@"\n' % self.real)
        self.h.env.update(PATH=self.shim + os.pathsep + self.h.env["PATH"], QARGI_TEST_PYLOG=self.log)

    def tearDown(self):
        self.h.close()

    def write_shim(self, text):
        p = os.path.join(self.shim, "python3")
        with open(p, "w") as f:
            f.write(text)
        os.chmod(p, 0o755)

    def starts(self, *argv, env=None, cwd=None):
        if os.path.exists(self.log):
            os.remove(self.log)
        if cwd:
            self.h.cwd = cwd
        r = self.h.run(argv, env=env)
        with open(self.log) if os.path.exists(self.log) else open(os.devnull) as f:
            return r, f.read().splitlines()

    def test_exactly_one_python_process_before_the_verb(self):
        for argv in (("role", "list"), ("role", "show", "build")):
            r, py = self.starts(*argv)
            self.assertEqual(r.returncode, 0, argv)
            self.assertEqual(len(py), 2, (argv, py))
            self.assertIn("preamble", py[0])
            self.assertIn("import role;", py[1])
            self.assertNotIn("preamble", py[1])
        for argv in (("nosuch",), ("lead", "status")):
            r, py = self.starts(*argv, cwd=self.h.t)
            self.assertEqual(r.returncode, 2, argv)
            self.assertEqual(len(py), 1, (argv, py))
        r, py = self.starts("role", "nosuchverb", cwd=self.h.t)
        self.assertEqual((r.returncode, len(py)), (2, 2), py)
        self.assertEqual(r.stderr, "qargi: usage: qargi role list|show|prompt|check ...\n")
        r, py = self.starts("project", "show", "alpha", cwd=self.h.repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("preamble", py[0])
        self.assertEqual(sum("preamble" in l for l in py), 1, py)

    def test_no_preamble_for_help_version_completion_guard_and_hooks(self):
        for argv in (("version",), ("--version",), ("help",), ("role", "--help"), ("__complete", "role", ""), ("hook", "tool-use")):
            r, py = self.starts(*argv)
            self.assertEqual(r.returncode, 0, argv)
            self.assertEqual([l for l in py if "preamble" in l], [], argv)

    def test_version_forms_print_the_version_and_the_source_and_create_nothing(self):
        h = Home("none")
        self.addCleanup(h.close)
        before = sorted(os.listdir(h.t))
        want = open(os.path.join(ROOT, "VERSION")).read() + "source: " + os.path.realpath(ROOT) + "\n"
        for argv in (("version",), ("--version",)):
            r = h.run(argv)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, want, ""), argv)
        self.assertEqual(sorted(os.listdir(h.t)), before)

    def test_the_large_modules_are_imported_not_run(self):
        script = re.compile(r"^(-B )?-I \S*/(provider|marshal_store|help|gates|lead_usage)\.py( |$)")
        ran = {}
        for argv in (("provider", "list"), ("help", "role"), ("__complete", "role", ""), ("lead", "usage"), ("marshal", "status", "--brief", "--no-fetch")):
            r, py = self.starts(*argv, cwd=self.h.repo)
            self.assertEqual([l for l in py if script.match(l)], [], argv)
            self.assertNotIn("Traceback", r.stderr, argv)
            ran[argv] = (r, py)
        r, py = ran[("provider", "list")]
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(any(" provider list" in l and "__import__" in l for l in py), py)
        py = ran[("help", "role")][1]
        self.assertEqual(len(py), 1, py)
        self.assertTrue(" help show role" in py[0] and "__import__" in py[0], py)

    def test_the_binding_is_exported_to_the_verb_and_the_arguments_resolved(self):
        self.write_shim('#!/bin/sh\nprintf \'%%s|%%s|%%s|%%s\\n\' "$*" "${ANTHROPIC_PROFILE-unset}" "${QARGI_CLOUD_WORKSPACE-unset}" "${QARGI_CLOUD_PROJECT-unset}" >> "$QARGI_TEST_PYLOG"\nexec "%s" "$@"\n'
                        % self.real)
        r, py = self.starts("provider", "disable", "nothing", cwd=self.h.repo)
        self.assertTrue(py[0].endswith("|unset|unset|unset"), py[0])
        self.assertEqual(len(py), 2, py)
        self.assertTrue(py[1].endswith("|qargi|%s|alpha" % WS), py[1])
        self.assertIn(" provider disable alpha nothing|", py[1])
        r, py = self.starts("provider", "disable", "alpha", "nothing", cwd=self.h.t)
        self.assertTrue(py[1].endswith(" provider disable alpha nothing|qargi|%s|alpha" % WS), py[1])
        r, py = self.starts("noticed", "list", cwd=self.h.t)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(py[1].endswith("noticed.py list|unset|unset|unset"), py[1])

    def test_a_preamble_that_dies_exits_2_and_prints_nothing(self):
        self.write_shim('#!/bin/sh\necho shim >> "$QARGI_TEST_PYLOG"\nexit 7\n')
        r, py = self.starts("role", "list")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", ""))
        self.assertEqual(py, ["shim"])
        self.write_shim('#!/bin/sh\nprintf \'half\\0\' ; exit 0\n')
        r, py = self.starts("role", "list")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", ""))


class Preamble(unittest.TestCase):

    def test_it_prints_the_binding_and_the_resolved_arguments(self):
        h = Home("binding")
        try:
            r = h.preamble(["role", "list"])
            self.assertEqual((r.returncode, r.stderr, r.stdout), (0, "", "\0\0\0role\0list\0"))
            h.cwd = h.repo
            cases = (["lead", "status"], ["team", "brief", "code-docs", "--task", "x"], ["instances", "show", "build"], ["send", "build", "the task", "--label", "x"],
                     ["provision", "plan"], ["project", "set", "budget_cents", "600"], ["role", "list"], ["cloud", "show"])
            for argv in cases:
                r = h.preamble(argv)
                self.assertEqual((r.returncode, r.stderr), (0, ""), argv)
                fields = r.stdout.split("\0")[:-1]
                self.assertEqual(fields[:3], ["", "", ""] if argv[0] == "cloud" else ["alpha", "qargi", WS], argv)
                ref = subprocess.run([sys.executable, "-I", os.path.join(LIB, "help.py"), "resolve", *argv], capture_output=True, text=True,
                                     stdin=subprocess.DEVNULL, cwd=h.cwd, env=h.env)
                self.assertEqual(r.stdout[len("\0".join(fields[:3])) + 1:], ref.stdout, argv)
            self.assertEqual(h.preamble(["lead", "status"]).stdout.split("\0")[3:], ["lead", "status", "alpha", ""])
            h.cwd = h.t
            r = h.preamble(["lead", "status"])
            self.assertEqual((r.returncode, r.stdout), (2, ""))
            self.assertTrue(r.stderr.startswith("qargi: which project? "), r.stderr)
            self.assertEqual(h.preamble(["project", "show", "alpha"]).stdout.split("\0")[:3], ["alpha", "qargi", WS])
        finally:
            h.close()

    def test_it_creates_nothing_and_keeps_the_current_directory_and_umask(self):
        h = Home("inside")
        try:
            old = os.umask(0o077)
            try:
                r = h.preamble(["lead", "status"])
            finally:
                os.umask(old)
            self.assertEqual(r.returncode, 0)
            self.assertFalse(os.path.exists(h.state), "the preamble created the state directory")
            self.assertEqual(sorted(os.listdir(h.t)), ["conf", "repo"])
            self.assertEqual((os.listdir(h.conf), os.listdir(os.path.join(h.conf, "projects")), os.listdir(h.repo)), (["projects"], ["alpha.json"], []))
            r = h.run(["nosuch"])
            self.assertEqual(r.returncode, 2)
            self.assertFalse(os.path.exists(h.state))
            self.assertEqual((sorted(os.listdir(h.t)), os.listdir(h.conf), os.listdir(h.repo)), (["conf", "repo"], ["projects"], []))
            r = h.run(["project", "show"])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('"path": ', r.stdout)
            self.assertEqual(stat.S_IMODE(os.stat(h.conf).st_mode), 0o700)
        finally:
            h.close()


def call(command, tool="Bash"):
    return json.dumps({"tool_name": tool, "tool_input": {"command": command}, "cwd": "/"})


class GuardTool:

    def __init__(self):
        self.t = tempfile.mkdtemp(prefix="guardtool.")
        self.home = os.path.join(self.t, "home")
        os.makedirs(self.home)
        for d in ("bin", "lib"):
            shutil.copytree(os.path.join(ROOT, d), os.path.join(self.t, d), ignore=shutil.ignore_patterns("__pycache__"))
        self.bin = os.path.join(self.t, "bin", "qargi")
        self.lib = os.path.join(self.t, "lib")

    def env(self, **more):
        path = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if d != os.path.join(hermetic.ROOT, "bin"))  # the hermetic python3 wrapper adds -B
        return dict({"PATH": path, "HOME": self.home}, **more)

    def guard(self, stdin, *args, env=None):
        return subprocess.run([self.bin, "__guard", *args], input=stdin, capture_output=True, text=True, env=self.env() if env is None else env)

    def script(self, stdin, *args, env=None):
        return subprocess.run([sys.executable, "-I", os.path.join(self.lib, "guard.py"), *args], input=stdin, capture_output=True, text=True,
                              env=self.env() if env is None else env)

    def pyc(self):
        d = os.path.join(self.lib, "__pycache__")
        return sorted(n for n in (os.listdir(d) if os.path.isdir(d) else []) if n.startswith("guard.") and n.endswith(".pyc"))

    def compile(self):
        subprocess.run([sys.executable, "-I", "-m", "compileall", "-q", self.lib], check=True)

    def close(self):
        for d, dirs, _ in os.walk(self.t):
            for x in dirs:
                os.chmod(os.path.join(d, x), 0o755)
        os.chmod(self.t, 0o755)
        shutil.rmtree(self.t, True)


class Guard(unittest.TestCase):

    def setUp(self):
        self.tool = GuardTool()

    def tearDown(self):
        self.tool.close()

    CALLS = [("a harmless call", call("true")), ("git push", call("git push origin HEAD")), ("a Write", json.dumps({"tool_name": "Write", "tool_input": {"file_path": "/nonexistent/x", "content": "a"}, "cwd": "/"})),
             ("empty input", ""), ("not JSON", "{"), ("not UTF-8 text", "\xff"), ("JSON that is no call", "[1, 2]")]

    def test_it_answers_as_the_script_did(self):
        for opts in ((), ("--class", "read-only"), ("--class", "write"), ("--class", "nosuch"), ("--class",), ("--provider", "nosuch"), ("--provider",)):
            for what, stdin in self.CALLS:
                a, b = self.tool.guard(stdin, *opts), self.tool.script(stdin, *opts)
                self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr), (what, opts))
        self.assertEqual(self.tool.guard(call("true")).returncode, 0)
        r = self.tool.guard(call("git push origin HEAD"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("qargi guard:", r.stderr)

    def test_unreadable_shipped_policy_always_refuses(self):
        expected = "qargi guard: cannot read the shipped member policy, refusing every call.\n"
        for name in ("policy/member", "claude-code", "codex"):
            path = os.path.join(self.tool.lib, "providers", name + ".json")
            original = path + ".saved"
            os.rename(path, original)
            for case in ("missing", "malformed", "linked"):
                if case == "malformed":
                    with open(path, "w") as f:
                        f.write("{")
                if case == "linked":
                    os.unlink(path)
                    os.symlink(original, path)
                for args in ((), ("--provider", "claude-code")):
                    for invoke in (self.tool.guard, self.tool.script):
                        with self.subTest(name=name, case=case, args=args, entry=invoke.__name__):
                            r = invoke(call("true"), *args)
                            self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", expected))
            os.replace(original, path)

    def test_unusable_default_mcp_refuses_with_or_without_an_explicit_provider(self):
        path = os.path.join(self.tool.lib, "providers", "claude-code.json")
        with open(path) as f:
            original = json.load(f)
        expected = "qargi guard: cannot read the shipped member policy, refusing every call.\n"
        unlinked = call("", "mcp__unlinked__lookup")
        member = ("--project", "alpha", "--roles", "build")
        for args in ((), ("--provider", "claude-code")):
            for invoke in (self.tool.guard, self.tool.script):
                r = invoke(unlinked, *member, *args)
                self.assertEqual((r.returncode, r.stdout), (2, ""), r)
                self.assertIn("not a tool of a tool pack linked", r.stderr)
        for change in ({"permission_rule": None}, {"permission_rule": "mcp__{server}"},
                       {"permission_rule": "mcp__{tool}"}, {"permission_rule": "mcp__{other}__{server}__{tool}"},
                       {"name_key": "unknown"}, {"name_key": ["nonword-underscore", 1]}, "overlap"):
            doc = copy.deepcopy(original)
            if change == "overlap":
                doc["barrier"]["hook"]["tool_names"]["read"].append("mcp__unlinked__lookup")
            else:
                doc["resources"]["mcp"].update(change)
            with open(path, "w") as f:
                json.dump(doc, f)
            for args in ((), ("--provider", "claude-code")):
                for invoke in (self.tool.guard, self.tool.script):
                    with self.subTest(change=change, args=args, entry=invoke.__name__):
                        r = invoke(unlinked, *member, *args)
                        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "", expected))

    def test_explicit_hook_checks_its_own_mcp_names_with_a_valid_default(self):
        providers = os.path.join(self.tool.lib, "providers")
        with open(os.path.join(providers, "claude-code.json")) as f:
            original = json.load(f)
        original["provider"] = "hook-copy"

        def check(doc, tool, status, reason=""):
            with open(os.path.join(providers, "hook-copy.json"), "w") as f:
                json.dump(doc, f)
            for opts, role in (((), "build"), (("--class", "read-only"), "review")):
                for invoke in (self.tool.guard, self.tool.script):
                    with self.subTest(role=role, entry=invoke.__name__, tool=tool):
                        r = invoke(call("", tool), "--provider", "hook-copy", *opts, "--project", "alpha", "--roles", role)
                        self.assertEqual((r.returncode, r.stdout), (status, ""), r)
                        if reason:
                            self.assertIn(reason, r.stderr)
                        else:
                            self.assertEqual(r.stderr, "")

        unlinked = "mcp__unlinked__lookup"
        refused = "cannot use the hook protocol of provider hook-copy"
        for rule in (None, "mcp__{server}", "mcp__{tool}", "mcp__{other}__{server}__{tool}", "mcp__{{server}__{tool}"):
            with self.subTest(rule=rule):
                doc = copy.deepcopy(original)
                doc["resources"]["mcp"]["permission_rule"] = rule
                check(doc, unlinked, 2, refused)
        doc = copy.deepcopy(original)
        doc["resources"]["mcp"]["name_key"] = "unknown"
        check(doc, unlinked, 2, refused)
        for name in (unlinked, "mcp__partial"):
            doc = copy.deepcopy(original)
            doc["barrier"]["hook"]["tool_names"]["read"].append(name)
            check(doc, name, 2, refused)

        denied = "not a tool of a tool pack linked"
        check(original, unlinked, 2, denied)
        doc = copy.deepcopy(original)
        doc["resources"]["mcp"]["permission_rule"] = "{server}.{tool}"
        del doc["resources"]["mcp"]["name_key"]
        check(doc, "unlinked.lookup", 2, denied)
        check(doc, unlinked, 0)
        doc["resources"]["mcp"] = None
        check(doc, unlinked, 0)
        del doc["resources"]["mcp"]
        check(doc, unlinked, 0)

    def test_bad_mcp_names_use_the_validated_hooks_denial(self):
        providers = os.path.join(self.tool.lib, "providers")
        with open(os.path.join(providers, "claude-code.json")) as f:
            original = json.load(f)

        def install(doc):
            with open(os.path.join(providers, doc["provider"] + ".json"), "w") as f:
                json.dump(doc, f)

        def check(args, status, reason=""):
            for opts, role in (((), "build"), (("--class", "read-only"), "review")):
                for invoke in (self.tool.guard, self.tool.script):
                    with self.subTest(args=args, role=role, entry=invoke.__name__, reason=reason):
                        r = invoke(call("", "ordinary"), *args, *opts, "--project", "alpha", "--roles", role)
                        self.assertEqual((r.returncode, r.stderr), (status, ""), r)
                        if reason:
                            self.assertIn(reason, r.stdout)
                        else:
                            self.assertEqual(r.stdout, "")

        explicit = ("--provider", "hook-copy")
        doc = copy.deepcopy(original)
        doc["barrier"]["hook"].update(allow={"exit": 2}, deny={"exit": 3, "stream": "stdout"})
        valid_copy = copy.deepcopy(dict(doc, provider="hook-copy"))
        install(valid_copy)
        check(explicit, 2)
        # This provider reads exit 2 as permission, even when the shipped defaults are completely unavailable.
        path = os.path.join(providers, "codex.json")
        os.rename(path, path + ".saved")
        try:
            check(explicit, 3, "cannot read the shipped member policy")
        finally:
            os.replace(path + ".saved", path)
        doc["resources"]["mcp"]["permission_rule"] = "mcp__{server}"
        install(dict(doc, provider="hook-copy"))
        check(explicit, 3, "invalid MCP naming rule")
        install(doc)
        check((), 3, "cannot read the shipped member policy")
        original["resources"]["mcp"]["permission_rule"] = None
        install(original)
        install(valid_copy)
        check(explicit, 3, "cannot read the shipped member policy")

    def test_the_arguments_after_the_guard_reach_it(self):
        # an enclosing member's TMP is writable even for read-only calls, so the scratch home has its own run
        for marker in ("ability", "refs.before"):
            with open(os.path.join(self.tool.t, marker), "w") as f:
                f.write("build\n")
        stdin = json.dumps({"tool_name": "Write", "tool_input": {"file_path": os.path.join(self.tool.home, "x"), "content": "a"}, "cwd": self.tool.home})
        plain, ro = self.tool.guard(stdin), self.tool.guard(stdin, "--class", "read-only")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertEqual(ro.returncode, 2)
        self.assertIn("read-only", ro.stderr)
        self.assertEqual(self.tool.guard(call("true"), "--class", "nosuch").returncode, 2)

    def test_it_is_imported_so_its_bytecode_is_cached(self):
        self.assertEqual(self.tool.pyc(), [])
        self.assertEqual(self.tool.script(call("true"), env=self.tool.env()).returncode, 0)
        self.assertEqual(self.tool.pyc(), [], "python cached a script")
        self.assertEqual(self.tool.guard(call("true"), env=self.tool.env()).returncode, 0)
        self.assertEqual(len(self.tool.pyc()), 1, "the guard was not imported: its bytecode was not cached")

    def test_compiled_by_the_installer_it_runs_from_the_bytecode(self):
        self.tool.compile()
        before = {n: os.stat(os.path.join(self.tool.lib, "__pycache__", n)).st_mtime_ns for n in self.tool.pyc()}
        self.assertEqual(len(before), 1)
        self.assertEqual(self.tool.guard(call("true")).returncode, 0)
        self.assertEqual(self.tool.guard(call("git push origin HEAD")).returncode, 2)
        self.assertEqual({n: os.stat(os.path.join(self.tool.lib, "__pycache__", n)).st_mtime_ns for n in self.tool.pyc()}, before)
        with open(os.path.join(self.tool.lib, "guard.py"), "a") as f:
            f.write("\nSTALE_CHECK = True\n")
        r = subprocess.run([self.tool.bin, "__guard"], input=call("true"), capture_output=True, text=True, env=self.tool.env())
        self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root writes anywhere")
    def test_a_read_only_tool_still_answers_and_stays_untouched(self):
        for d, dirs, files in os.walk(self.tool.t):
            if os.path.abspath(d) == self.tool.home:
                dirs[:] = []
                continue
            for x in dirs + files:
                p = os.path.join(d, x)
                if not os.path.islink(p):
                    os.chmod(p, os.stat(p).st_mode & 0o555)
        os.chmod(os.path.join(self.tool.t, "lib"), 0o555)
        os.chmod(os.path.join(self.tool.t, "bin"), 0o555)
        r = self.tool.guard(call("true"), env=self.tool.env())
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(self.tool.guard(call("git push origin HEAD")).returncode, 2)
        self.assertEqual(self.tool.pyc(), [])
        self.assertFalse(os.path.exists(os.path.join(self.tool.lib, "__pycache__")))

    def test_a_missing_or_broken_module_refuses_as_a_script_that_cannot_run_does(self):
        with open(os.path.join(self.tool.lib, "guard.py"), "w") as f:
            f.write("def main(:\n")
        r = self.tool.guard(call("true"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("SyntaxError", r.stderr)
        os.remove(os.path.join(self.tool.lib, "guard.py"))
        r = self.tool.guard(call("true"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("guard", r.stderr)



def enforced(comment):
    return re.search(r"\benforced\b", comment) is not None


def median_ms(times):
    times = sorted(times)
    return (times[len(times) // 2 - 1] + times[len(times) // 2]) / 2 if len(times) % 2 == 0 else times[len(times) // 2]


class Budget(unittest.TestCase):
    def test_the_budget_file_is_well_formed(self):
        with open(BUDGET) as f:
            b = read_budget(f.read())
        self.assertIn("role list", b)
        self.assertIn("__guard", b)
        self.assertFalse(enforced(b["role list"][1]))
        for verb in VERBS:
            self.assertIn(verb, b)
            self.assertFalse(enforced(b[verb][1]), verb)
        self.assertTrue(enforced(b["__guard"][1]), "the guard's ceiling is the one that fails")
        with self.assertRaises(ValueError):
            read_budget("role list fast\n")

    def test_the_enforced_mark(self):
        self.assertTrue(enforced(" enforced: a hook runs it on every tool call"))
        self.assertFalse(enforced(" raised: a new lookup"))
        self.assertFalse(enforced(" unenforced"))

    def test_the_raised_check(self):
        old = read_budget("a 10\nb 10\nc 10\nd 10\ne 10\n")
        new = read_budget("a 12\nb 12 # raised: a new lookup\nc 9\nd 10 # note\ne 11 # raised:\nf 99\n")
        self.assertEqual(raised_without_reason(old, new), ["a", "e"])

    def test_no_ceiling_is_raised_without_a_reason(self):
        base = subprocess.run(["git", "-C", ROOT, "merge-base", "HEAD", "origin/develop"], capture_output=True, text=True)
        if base.returncode != 0:
            self.skipTest("no merge base with origin/develop")
        old = subprocess.run(["git", "-C", ROOT, "show", "%s:tests/startup-budget.txt" % base.stdout.strip()], capture_output=True, text=True)
        if old.returncode != 0:
            self.skipTest("no tests/startup-budget.txt at the merge base")
        with open(BUDGET) as f:
            raised = raised_without_reason(read_budget(old.stdout), read_budget(f.read()))
        self.assertEqual(raised, [], "ceiling raised without a '# raised: why' comment in tests/startup-budget.txt: %s" % raised)

    def test_role_list_against_its_ceiling(self):
        """over the ceiling it warns (a loaded machine) and does not fail: the process count is the gate"""
        with open(BUDGET) as f:
            ceiling = read_budget(f.read())["role list"][0]
        h = Home()
        try:
            self.assertEqual(h.run(["role", "list"]).returncode, 0)
            times = []
            for _ in range(RUNS):
                t0 = time.perf_counter()
                h.run(["role", "list"])
                times.append((time.perf_counter() - t0) * 1000)
        finally:
            h.close()
        times.sort()
        got = (times[RUNS // 2 - 1] + times[RUNS // 2]) / 2
        print("startup: qargi role list median %.0f ms over %d runs (ceiling %d ms)%s" % (got, RUNS, ceiling, "" if got <= ceiling else
              "\nWARNING: over the ceiling of tests/startup-budget.txt (a loaded machine, or startup got slower: measure it again alone)"), file=sys.stderr)

    def test_the_guard_against_its_ceiling(self):
        """fails, unlike the others: a hook runs the guard before every tool call; three measurements, so that load alone does not fail it"""
        with open(BUDGET) as f:
            ceiling, comment = read_budget(f.read())["__guard"]
        self.assertTrue(enforced(comment))
        tool = GuardTool()
        try:
            tool.compile()
            stdin = call("true")
            self.assertEqual(tool.guard(stdin).returncode, 0)
            medians = []
            for _ in range(3):
                times = []
                for _ in range(RUNS):
                    t0 = time.perf_counter()
                    tool.guard(stdin)
                    times.append((time.perf_counter() - t0) * 1000)
                medians.append(median_ms(times))
                if medians[-1] <= ceiling:
                    break
        finally:
            tool.close()
        print("startup: qargi __guard median %s ms over %d runs (ceiling %d ms)" % (", ".join("%.0f" % m for m in medians), RUNS, ceiling), file=sys.stderr)
        self.assertLessEqual(min(medians), ceiling, "qargi __guard takes a median of %.0f ms, over the ceiling of %d ms in tests/startup-budget.txt "
                             "(it was about half that on the development host): something made the guard's start-up slower" % (min(medians), ceiling))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--dump"] and len(sys.argv) == 3:
        json.dump(dump(sys.argv[2]), sys.stdout, indent=1, sort_keys=True)
        sys.stdout.write("\n")
        sys.exit(0)
    unittest.main()

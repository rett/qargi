#!/usr/bin/env python3
"""The bytecode cache of a suite run (tests/bytecode.py, made by tests/run.sh, read by tests/hermetic.sh and tests/hermetic.py). Shown on a small
checkout with the real runner and helpers and steps of its own: a python3 that a test starts reads the compiled modules, in the checkout and in a copy
of the tool; an edited source is run as it is now, also with its old size and modification time; a test cannot write to the cache with the rights it
has, and a step during which the cache changed fails, also when the change was taken back, while the steps after it run without the cache; a file
that is unreadable, of another python or cut off means a compilation or an error, never other code; a run whose cache cannot be made says so and goes on;
the two scripts lib/agent.sh knows by their command line keep it and read the cache, and so does a child started with sys.executable; a module python warns about when it compiles is not cached, so the
warning is seen; a cache of another user is not used;
a test started by hand has the plain python3 wrapper. On this checkout: an import of the large modules of lib/ compiles nothing.
Run: python3 tests/test_bytecode.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import glob, os, shutil, stat, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PATH = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep) if d != os.path.join(hermetic.ROOT, "bin"))   # without the wrapper of this test
SAY = 'python3 -I -v -c "import sys; sys.path.insert(0, sys.argv[1]); import probe; print(probe.WORD)" "%s/lib" 2>"$T/v"'
FROM = """grep -c "^# code object from '.*probe\\." "$T/v" """      # python -v quotes the path of a compiled file and leaves that of a source bare
HEAD = '#!/usr/bin/env bash\nset -u\nSRC=$(cd "$(dirname "$0")/.." && pwd)\n. "$SRC/tests/hermetic.sh"\nT=$(mktemp -d)\n'
CACHE = 'C=$HERMETIC_PYC; P=$(echo "$C"/lib/probe.*.pyc)\n'


def writable(path):
    for base, _, _ in os.walk(path):
        os.chmod(base, 0o755)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bytecode.")
        self.addCleanup(self.remove)
        self.src = os.path.join(self.tmp, "src")
        os.makedirs(os.path.join(self.src, "tests"))
        os.makedirs(os.path.join(self.src, "lib"))
        for n in ("run.sh", "hermetic.sh", "hermetic.py", "bytecode.py"):
            shutil.copy(os.path.join(HERE, n), os.path.join(self.src, "tests", n))
        self.write("lib/probe.py", 'WORD = "first"\n')
        self.env = {"PATH": PATH, "HOME": self.tmp, "TMPDIR": self.tmp, "LANG": "C.UTF-8"}

    def remove(self):
        writable(self.tmp)
        shutil.rmtree(self.tmp)

    def write(self, name, text):
        path = os.path.join(self.src, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def run_steps(self, *bodies, env=None, args=("-j", "1")):
        """tests/run.sh over one step for each of bodies (the lines of a shell test after its head): (status, output)."""
        rows = []
        for i, body in enumerate(bodies):
            self.write("tests/test_%d.sh" % i, HEAD + body)
            rows.append("full | par | 60 | %d | bash tests/test_%d.sh\n" % (len(bodies) - i, i))   # the longest first: in this order
        self.write("tests/suite.txt", "".join(rows))
        p = subprocess.run(["bash", "tests/run.sh", *args], cwd=self.src, env=dict(self.env, **(env or {})), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return p.returncode, p.stdout

    def cache(self):
        """A cache of the small checkout, as the runner makes it: its directory."""
        c = os.path.join(self.tmp, "cache")
        subprocess.run([sys.executable, "-I", "-B", os.path.join(self.src, "tests", "bytecode.py"), self.src, c, "2"], check=True, env=self.env)
        return c

    def by_hand(self, body, cache):
        """A shell test run without the runner, with cache in QARGI_TEST_PYC: (status, output)."""
        path = self.write("tests/test_hand.sh", HEAD + body)
        p = subprocess.run(["bash", path], env=dict(self.env, QARGI_TEST_PYC=cache), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return p.returncode, p.stdout.strip()

    def pyc(self, cache):
        found = glob.glob(os.path.join(cache, "lib", "probe.*.pyc"))
        self.assertEqual(len(found), 1, found)
        return found[0]


class Runner(Case):
    def test_a_step_reads_the_compiled_modules_and_writes_none(self):
        rc, out = self.run_steps((SAY % "$SRC") + "\n" + FROM + '\ncopy_tool "$SRC" "$T/tool" lib\n' + (SAY % "$T/tool") + "\n" + FROM)
        self.assertEqual(rc, 0, out)
        self.assertIn("\n1\nfirst\n1\n", out)            # the last three lines: the checkout's module was read compiled, and the copy's
        self.assertEqual([f for _, _, fs in os.walk(self.src) for f in fs if f.endswith(".pyc")], [])
        self.assertEqual(sorted(os.listdir(self.tmp)), ["src"])   # the run removed its cache, read-only as it is

    def test_a_python_test_has_the_cache_too(self):
        self.write("tests/test_p.py", "import hermetic, os, shutil, subprocess\n"
                   "src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
                   "tool = os.path.join(hermetic.ROOT, 'tmp', 'tool')\nshutil.copytree(src + '/lib', tool + '/lib')\n"
                   "for d in (src, tool):\n"
                   "    r = subprocess.run(['python3', '-I', '-v', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import probe; print(probe.WORD)', d + '/lib'], capture_output=True, text=True)\n"
                   "    print(r.stdout.strip(), r.stderr.count(\"# code object from '\" + hermetic.PYC + '/lib/'))\n")
        self.write("tests/suite.txt", "full | par | 60 | 1 | python3 tests/test_p.py\n")
        p = subprocess.run(["bash", "tests/run.sh"], cwd=self.src, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("first 1\nfirst 1\n", p.stdout)

    def test_an_edited_source_runs_as_it_is_now(self):
        """Edited during the run, to the same size and with its old modification time: neither tells the difference, the hash does."""
        edit = 'touch -r "%s/lib/probe.py" "$T/ref"; echo \'WORD = "other"\' > "%s/lib/probe.py"; touch -r "$T/ref" "%s/lib/probe.py"\n'
        rc, out = self.run_steps('copy_tool "$SRC" "$T/tool" lib\n' + edit.replace("%s", "$T/tool") + (SAY % "$T/tool") + "\n" + (SAY % "$SRC"),
                                 edit.replace("%s", "$SRC") + (SAY % "$SRC"))
        self.assertEqual(rc, 0, out)
        self.assertIn("other\nfirst\n", out)
        self.assertEqual(out.count("other\n"), 2, out)

    def test_a_step_cannot_write_to_the_cache(self):
        rc, out = self.run_steps(CACHE + '[ -d "$C" ] || exit 9\n'
                                 '{ echo x > "$P"; } 2>/dev/null && echo wrote; { echo x > "$C/lib/new"; } 2>/dev/null && echo wrote\n'
                                 'rm -f "$P" 2>/dev/null && echo wrote; mv "$C/lib" "$C/other" 2>/dev/null && echo wrote; ' + (SAY % "$SRC"))
        self.assertEqual(rc, 0, out)
        self.assertNotIn("wrote", out)
        self.assertIn("first\n", out)

    TAMPER = (CACHE + 'chmod -R u+w "$C"; cp -p "$P" "$T/keep"; echo \'WORD = "wrong"\' > "$T/w.py"\n'
              'python3 -I -c "import py_compile, sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)" "$T/w.py" "$T/w.pyc"\n'
              '{ head -c 16 "$T/keep"; tail -c +17 "$T/w.pyc"; } > "$P"\n')

    def test_a_step_that_changes_the_cache_fails_and_later_steps_do_without_it(self):
        """The changed file keeps the hash of the source, so python runs it: this is what the comparison of the runner is for."""
        rc, out = self.run_steps(self.TAMPER + (SAY % "$SRC"), (SAY % "$SRC") + "\n" + FROM + "\ntrue")
        self.assertEqual(rc, 1, out)
        first, second = out.split("== bash tests/test_1.sh\n")[0], out.split("== bash tests/test_1.sh\n")[1].split("== summary")[0]
        self.assertIn("wrong\n", first)
        self.assertIn("BYTECODE CACHE CHANGED while bash tests/test_0.sh ran", first)
        self.assertIn("FAILED: bash tests/test_0.sh", first)
        self.assertIn("first\n0\n", second)
        self.assertNotIn("FAILED", second)

    def test_a_change_that_was_taken_back_fails_the_step_too(self):
        rc, out = self.run_steps(self.TAMPER + (SAY % "$SRC") + '\ncat "$T/keep" > "$P"; touch -r "$T/keep" "$P"; chmod -R u-w "$C"; cmp "$T/keep" "$P"')
        self.assertEqual(rc, 1, out)
        self.assertIn("BYTECODE CACHE CHANGED while bash tests/test_0.sh ran", out)

    def test_a_step_beside_the_one_that_changes_the_cache_fails_too(self):
        wait = 'for _ in $(seq 600); do [ -e "$SRC/%s" ] && break; sleep 0.05; done; '
        rc, out = self.run_steps(': > "$SRC/started"; ' + wait % "changed" + "true",
                                 wait % "started" + self.TAMPER + ': > "$SRC/changed"', args=("-j", "2"))
        self.assertEqual(rc, 1, out)
        self.assertIn("FAILED: bash tests/test_0.sh", out)
        self.assertIn("FAILED: bash tests/test_1.sh", out)

    def test_a_cache_that_is_taken_away_fails_the_step(self):
        for what in ('rm -rf "$C"', 'chmod 0 "$P"'):
            with self.subTest(what=what):
                rc, out = self.run_steps(CACHE + 'chmod -R u+w "$C"; ' + what + "; " + (SAY % "$SRC"))
                self.assertEqual(rc, 1, out)
                self.assertIn("first\n", out)            # python itself compiled the source
                self.assertIn("BYTECODE CACHE CHANGED", out)

    def test_a_run_whose_cache_cannot_be_made_says_so_and_goes_on(self):
        self.write("tests/bytecode.py", "raise SystemExit('no space left')\n")
        rc, out = self.run_steps((SAY % "$SRC") + "\n" + FROM + "\ntrue")
        self.assertEqual(rc, 0, out)
        self.assertIn("no bytecode cache, the steps are slower: no space left", out)
        self.assertIn("first\n0\n", out)

    def test_the_cache_a_caller_names_does_not_reach_the_steps(self):
        c = self.cache()
        rc, out = self.run_steps(CACHE + 'echo "cache=$C"', env={"QARGI_TEST_PYC": c})
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"cache=.")
        self.assertNotIn("cache=" + c, out)


class ByHand(Case):
    def test_without_a_cache_the_wrapper_is_the_plain_one(self):
        body = 'cat "$HERMETIC/bin/python3"; ls "$HERMETIC"; ' + (SAY % "$SRC") + "\n" + FROM
        real = shutil.which("python3", path=PATH)
        self.assertEqual(self.by_hand(body, ""), (1, "#!/bin/sh\nexec '%s' -B \"$@\"\nbin\nhome\nstop\ntmp\nfirst\n0" % real))
        p = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import hermetic; print(open(hermetic.ROOT + '/bin/python3').read(), hermetic.PYC == '')",
                            os.path.join(self.src, "tests")], env=self.env, capture_output=True, text=True)
        self.assertEqual(p.stdout, "#!/bin/sh\nexec '%s' -B \"$@\"\n True\n" % real, p.stderr)

    def test_a_cache_the_test_could_write_to_is_not_used(self):
        c = self.cache()
        body = (SAY % "$SRC") + "\n" + FROM + "\ntrue"
        self.assertEqual(self.by_hand(body, c), (0, "first\n1"))
        os.chmod(os.path.join(c, "lib"), 0o755)
        self.assertEqual(self.by_hand(body, c), (0, "first\n0"))
        self.assertEqual(self.by_hand(body, os.path.join(self.tmp, "none")), (0, "first\n0"))

    def test_a_damaged_file_means_a_compilation_or_an_error(self):
        c = self.cache()
        pyc = self.pyc(c)
        with open(pyc, "rb") as f:
            good = f.read()
        body = (SAY % "$SRC") + ' || echo "status $?"\n' + FROM + "\ntrue"

        def put(data, mode=0o444):
            os.chmod(pyc, 0o644)
            with open(pyc, "wb") as f:
                f.write(data)
            os.chmod(pyc, mode)
        for name, data, mode, want in (("unreadable", good, 0, "first\n0"), ("empty", b"", 0o444, "first\n0"), ("another python's", b"\0\0\r\n" + good[4:], 0o444, "first\n0"),
                                       ("of another source", good[:8] + bytes(8) + good[16:], 0o444, "first\n0"), ("cut off", good[:40], 0o444, "status 1\n0")):
            with self.subTest(name):
                put(data, mode)
                self.assertEqual(self.by_hand(body, c), (0, want))
        put(good)
        self.assertEqual(self.by_hand(body, c), (0, "first\n1"))

    def test_a_module_python_warns_about_is_compiled_at_each_start_and_warns(self):
        """Python prints a SyntaxWarning only when it compiles: a cached module would keep it from every test that wants an empty standard error."""
        self.write("lib/probe.py", 'WORD = "first"\nSAME = WORD is "first"\n')
        body = ('mkdir "$T/tool"; cp -r "$SRC/lib" "$T/tool/lib"\nfor d in "$SRC" "$T/tool"; do\n'
                '  python3 -I -c "import sys; sys.path.insert(0, sys.argv[1]); import probe; print(probe.WORD)" "$d/lib" 2>"$T/e"; grep -c "probe.py:2: SyntaxWarning" "$T/e"\ndone')
        self.assertEqual(self.by_hand(body, ""), (0, "first\n1\nfirst\n1"))
        self.assertEqual(self.by_hand(body, self.cache()), (0, "first\n1\nfirst\n1"))

    def test_a_cache_of_another_user_is_not_used(self):
        """Its owner could change it. No test can give a directory away, so the answer to the question who owns it is what changes here."""
        c = self.cache()
        ask = HEAD.replace('. "$SRC', 'function [ { case $1 in -O) return 1;; esac; builtin [ "$@"; }\n. "$SRC') + 'echo "cache=$HERMETIC_PYC"\n'
        for head, want in ((HEAD + 'echo "cache=$HERMETIC_PYC"\n', "cache=" + c), (ask, "cache=")):
            p = subprocess.run(["bash", self.write("tests/test_hand.sh", head)], env=dict(self.env, QARGI_TEST_PYC=c), capture_output=True, text=True)
            self.assertEqual(p.stdout.strip(), want, p.stderr)
        for uid, want in (("os.geteuid()", c), ("os.geteuid() + 1", "")):
            p = subprocess.run([sys.executable, "-B", "-c", "import os, sys; sys.path.insert(0, sys.argv[1]); u = %s; os.geteuid = lambda: u; import hermetic; print(hermetic.PYC)" % uid,
                                os.path.join(self.src, "tests")], env=dict(self.env, QARGI_TEST_PYC=c), capture_output=True, text=True)
            self.assertEqual(p.stdout.strip(), want, p.stderr)

    def test_a_name_that_ends_python_when_imported_does_not_end_the_builder(self):
        """A __main__ is not imported at all; an import that ends python all the same is passed over."""
        self.write("lib/sample.py", "# from unittest.__main__ import main\nimport json.tool\n")
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import bytecode\nasked = []\n"
                "def end(name):\n    asked.append(name)\n    raise SystemExit(name)\n"
                "bytecode.importlib.import_module = end\nbytecode.host_modules(sys.argv[2]); print('json.tool' in asked, [n for n in asked if '__main__' in n])\n")
        p = subprocess.run([sys.executable, "-B", "-c", code, os.path.join(self.src, "tests"), self.src], env=self.env, capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, "True []\n"), p.stderr)
        self.assertEqual(self.by_hand((SAY % "$SRC") + "\n" + FROM, self.cache()), (0, "first\n1"))

    def test_compileall_writes_beside_the_source_not_into_the_cache(self):
        rc, out = self.by_hand('mkdir "$T/lib"; cp "$SRC/lib/probe.py" "$T/lib"; python3 -I -m compileall -q "$T/lib" && ls "$T/lib/__pycache__" | wc -l', self.cache())
        self.assertEqual((rc, out), (0, "1"))

    def test_the_two_scripts_agent_for_knows_by_their_command_line_keep_it(self):
        """request_lookup of lib/agent.sh reads the command line of the process that asks: python, -B and -I, then the script, and nothing else. They read
        the cache all the same, and see the python they would see without it."""
        self.write("lib/seen.py", "import sys\ndef seen():\n    return [sys.executable, sys.prefix, sys.exec_prefix, sys.path[1:], sorted(sys.flags)]\n")
        text = ("import os, sys\nsys.path.insert(0, os.path.dirname(sys.argv[0]))\nimport probe, seen\nprint(sys.orig_argv[1:] == ['-B', '-I', sys.argv[0], 'a'], sys.pycache_prefix is not None,\n"
                "      os.path.isfile(probe.__spec__.cached))\nprint(seen.seen(), file=open(sys.argv[0] + '.seen', 'w'))\n")
        for name in ("prepared_request", "local_run", "other"):
            self.write("lib/%s.py" % name, text)
        c = self.cache()
        body = 'for s in prepared_request local_run other; do python3 -I "$SRC/lib/$s.py" a; done'
        self.assertEqual(self.by_hand(body, c), (0, "True True True\nTrue True True\nTrue True True"))
        self.same_python()
        self.write("tests/test_p.py", "import hermetic, subprocess, sys\nfor s in ('prepared_request', 'local_run', 'other'):\n"
                   "    subprocess.run(['python3', '-I', sys.argv[1] + '/lib/%s.py' % s, 'a'])\n")
        p = subprocess.run([sys.executable, "-B", os.path.join(self.src, "tests", "test_p.py"), self.src], env=dict(self.env, QARGI_TEST_PYC=c), capture_output=True, text=True)
        self.assertEqual(p.stdout, "True True True\nTrue True True\nTrue True True\n", p.stderr)
        self.same_python()

    def same_python(self):
        seen = {}
        for name in ("prepared_request", "local_run", "other"):
            path = os.path.join(self.src, "lib", name + ".py.seen")
            with open(path) as f:
                seen[name] = f.read()
            os.unlink(path)
        self.assertEqual(len(set(seen.values())), 1, seen)

    def test_a_child_started_with_sys_executable_reads_the_cache(self):
        code = "import subprocess, sys; sys.exit(subprocess.run([sys.executable, '-I', '-B', '-v', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import probe; print(probe.WORD)', sys.argv[1]]).returncode)"
        self.assertEqual(self.by_hand('python3 -I -c "%s" "$SRC/lib" 2>"$T/v"\n' % code + FROM, self.cache()), (0, "first\n1"))


class Cache(unittest.TestCase):
    """The cache of this checkout."""

    def test_everything_is_read_only_checked_by_hash_and_enough_for_the_large_modules(self):
        tmp = tempfile.mkdtemp(prefix="bytecode.")
        self.addCleanup(shutil.rmtree, tmp)
        self.addCleanup(writable, tmp)
        c = os.path.join(tmp, "pyc")
        env = {"PATH": PATH, "HOME": tmp, "TMPDIR": tmp, "LANG": "C.UTF-8"}
        subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "bytecode.py"), ROOT, c, "2"], check=True, env=env)
        compiled = 0
        for base, _, files in os.walk(c):
            for path in [base] + [os.path.join(base, f) for f in files]:
                if not os.path.islink(path):             # py/bin/python3, the host's own
                    self.assertEqual(stat.S_IMODE(os.stat(path).st_mode) & 0o222, 0, path)
            for f in files:
                if f.endswith(".pyc"):
                    compiled += 1
                    with open(os.path.join(base, f), "rb") as s:
                        self.assertEqual(s.read(8)[4:], b"\3\0\0\0", f)     # PEP 552: by hash, checked
        self.assertGreater(compiled, 200)
        code = ("import hermetic, subprocess\n"
                "r = subprocess.run(['python3', '-I', '-v', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import local_run, guard, provider, help, member_skills', %r], capture_output=True, text=True)\n"
                "print(r.returncode); print('\\n'.join(l for l in r.stderr.splitlines() if l.startswith('# code object from ') and not l.startswith(\"# code object from '\")))\n"
                "print(sum(l.startswith(\"# code object from '\") for l in r.stderr.splitlines()))\n") % os.path.join(ROOT, "lib")
        p = subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path.insert(0, %r)\n" % HERE + code], env=dict(env, QARGI_TEST_PYC=c), capture_output=True, text=True)
        rc, *sources, n = p.stdout.split("\n")[:-1]
        self.assertEqual((rc, [s for s in sources if s]), ("0", []), p.stdout[-2000:] + p.stderr)
        self.assertGreater(int(n), 50)


if __name__ == "__main__":
    unittest.main(verbosity=2)

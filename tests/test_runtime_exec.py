#!/usr/bin/env python3
"""lib/runtime_exec.py: the ladder that finds the program a runtime's command starts (the project's answer, then PATH: a native program,
a plain launcher followed, any other script passed over), the plain launcher pattern, the answer's shape and its drift, and the version probe
of lib/codex_version.py that resolves the client through it. Offline; nothing found is run but copies of true.
Run: python3 tests/test_runtime_exec.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import hashlib, json, os, shutil, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + "/lib")
import runtime_exec as RX  # noqa: E402
import codex_version  # noqa: E402
import local_run  # noqa: E402

TRUE = os.path.realpath(shutil.which("true") or "/bin/true")


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def native(path):
    """A native program at path: a copy of true."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copyfile(TRUE, path)
    os.chmod(path, 0o755)
    return path


def text(path, body, mode=0o755):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="") as f:
        f.write(body)
    os.chmod(path, mode)
    return path


def plain(target, words=""):
    return '#!/bin/sh\nexec %s%s "$@"\n' % (target, words)


def on_path(*dirs):
    return mock.patch.dict(os.environ, PATH=os.pathsep.join(dirs))


class Base(unittest.TestCase):
    def setUp(self):
        self.d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)


class Pattern(Base):
    """What launcher() reads as a plain launcher: the whole file, never run."""

    ACCEPTED = [
        ('#!/bin/sh\nexec /opt/t/tool "$@"\n', "/opt/t/tool", 0),
        ('#!/bin/bash\nexec /opt/t/tool "$@"\n', "/opt/t/tool", 0),
        ('#!/bin/sh\nexec /opt/t/tool "$@"', "/opt/t/tool", 0),
        ('#!/bin/sh\n# a comment\n\n#another\nexec /opt/t/tool "$@"\n\n\n', "/opt/t/tool", 0),
        ('#!/bin/sh\nexec /opt/t/v1.2+x/tool_x-64 --profile=work a,b:c @x 5% "$@"\n', "/opt/t/v1.2+x/tool_x-64", 4),
    ]
    REFUSED = {
        "quoted target": '#!/bin/sh\nexec "/opt/t/tool" "$@"\n',
        "single quoted word": "#!/bin/sh\nexec /opt/t/tool 'a b' \"$@\"\n",
        "$ expansion in the target": '#!/bin/sh\nexec $HOME/tool "$@"\n',
        "$ expansion in a word": '#!/bin/sh\nexec /opt/t/tool $FLAGS "$@"\n',
        "${} expansion": '#!/bin/sh\nexec /opt/t/tool ${X:-y} "$@"\n',
        "command substitution": '#!/bin/sh\nexec /opt/t/tool $(cat /etc/x) "$@"\n',
        "unquoted $@": '#!/bin/sh\nexec /opt/t/tool $@\n',
        "$* in place of $@": '#!/bin/sh\nexec /opt/t/tool "$*"\n',
        "a semicolon": '#!/bin/sh\nexec /opt/t/tool "$@"; echo x\n',
        "a semicolon in a word": '#!/bin/sh\nexec /opt/t/tool a;b "$@"\n',
        "env assignment before exec": '#!/bin/sh\nFOO=1 exec /opt/t/tool "$@"\n',
        "env assignment line": '#!/bin/sh\nFOO=1\nexec /opt/t/tool "$@"\n',
        "export line": '#!/bin/sh\nexport FOO=1\nexec /opt/t/tool "$@"\n',
        "set line": '#!/bin/sh\nset -e\nexec /opt/t/tool "$@"\n',
        "exec -a": '#!/bin/sh\nexec -a tool /opt/t/tool "$@"\n',
        "env as target": '#!/bin/sh\nexec env FOO=1 /opt/t/tool "$@"\n',
        "relative target": '#!/bin/sh\nexec tool "$@"\n',
        "dot relative target": '#!/bin/sh\nexec ./tool "$@"\n',
        "missing $@": '#!/bin/sh\nexec /opt/t/tool\n',
        "missing $@ with words": '#!/bin/sh\nexec /opt/t/tool --x\n',
        "trailing command after exec": '#!/bin/sh\nexec /opt/t/tool "$@"\necho done\n',
        "trailing comment after exec": '#!/bin/sh\nexec /opt/t/tool "$@"\n# after\n',
        "redirection": '#!/bin/sh\nexec /opt/t/tool "$@" 2>&1\n',
        "background": '#!/bin/sh\nexec /opt/t/tool "$@" &\n',
        "CRLF line ends": '#!/bin/sh\r\nexec /opt/t/tool "$@"\r\n',
        "CRLF on the exec line": '#!/bin/sh\nexec /opt/t/tool "$@"\r\n',
        "env shebang": '#!/usr/bin/env sh\nexec /opt/t/tool "$@"\n',
        "other shell": '#!/bin/zsh\nexec /opt/t/tool "$@"\n',
        "shebang with a space": '#! /bin/sh\nexec /opt/t/tool "$@"\n',
        "no shebang": 'exec /opt/t/tool "$@"\n',
        "two spaces": '#!/bin/sh\nexec  /opt/t/tool "$@"\n',
        "tab": '#!/bin/sh\nexec\t/opt/t/tool "$@"\n',
        "indented exec": '#!/bin/sh\n  exec /opt/t/tool "$@"\n',
        "two execs": '#!/bin/sh\nexec /opt/t/a "$@"\nexec /opt/t/tool "$@"\n',
        "a glob in the target": '#!/bin/sh\nexec /opt/t/to*l "$@"\n',
        "a tilde": '#!/bin/sh\nexec ~/tool "$@"\n',
    }

    def test_the_accepted_forms(self):
        for i, (body, target, count) in enumerate(self.ACCEPTED):
            path = text(self.d + "/ok%d" % i, body)
            self.assertEqual(RX.launcher(path), (target, {"path": path, "sha256": sha(path), "discarded_arg_count": count}), body)

    def test_the_refused_forms(self):
        for i, (name, body) in enumerate(self.REFUSED.items()):
            path = text(self.d + "/no%d" % i, body)
            self.assertIsNone(RX.launcher(path), name)

    def test_the_size_limit(self):
        tail = 'exec /opt/t/tool "$@"\n'
        for size, ok in ((RX.LAUNCHER_MAX, True), (RX.LAUNCHER_MAX + 1, False), (3 * RX.LAUNCHER_MAX, False)):
            pad = size - len("#!/bin/sh\n") - len(tail) - 2
            body = "#!/bin/sh\n#" + "x" * pad + "\n" + tail
            self.assertEqual(len(body), size)
            path = text(self.d + "/size%d" % size, body)
            self.assertEqual(RX.launcher(path) is not None, ok, size)

    def test_a_non_regular_file_is_not_read_as_a_launcher(self):
        fifo = self.d + "/fifo"
        os.mkfifo(fifo)
        self.assertIsNone(RX.launcher(fifo))                    # never blocks on the fifo
        os.makedirs(self.d + "/dir")
        self.assertIsNone(RX.launcher(self.d + "/dir"))
        self.assertFalse(RX.is_native(fifo, RX.native_magic("linux")))

    def test_the_native_magic_is_data(self):
        with open(ROOT + "/lib/member-sandbox.json") as f:
            self.assertEqual(json.load(f)["native"], {"linux": ["7f454c46"]})
        self.assertEqual(RX.native_magic("linux"), [b"\x7fELF"])
        self.assertEqual(RX.native_magic("plan9"), [])
        magic = RX.native_magic("linux")
        self.assertTrue(RX.is_native(native(self.d + "/n"), magic))
        self.assertFalse(RX.is_native(text(self.d + "/s", plain("/opt/t/tool")), magic))
        self.assertFalse(RX.is_native(text(self.d + "/e", ""), magic))
        self.assertFalse(RX.is_native(text(self.d + "/short", "\x7fEL"), magic))


class Ladder(Base):
    """PATH in order: a native program is taken, a plain launcher followed, any other script passed over with a note."""

    def resolve(self, *dirs, exe="tool"):
        with on_path(*dirs):
            return RX.resolve(exe, platform="linux")

    def test_a_native_program_first_on_path_wins(self):
        first = native(self.d + "/a/tool")
        text(self.d + "/b/tool", plain(native(self.d + "/c/tool")))
        rec = self.resolve(self.d + "/a", self.d + "/b")
        self.assertEqual(rec, {"program": first, "sha256": sha(TRUE), "prefix": [], "chain": [], "passed": [], "source": "path", "notes": []})

    def test_a_launcher_first_on_path_is_followed_to_its_native_target(self):
        target = native(self.d + "/opt/tool-x86_64-unknown-linux-musl")
        launch = text(self.d + "/a/tool", "#!/bin/sh\n# the launcher\nexec %s \"$@\"\n" % target)
        native(self.d + "/b/tool")
        rec = self.resolve(self.d + "/a", self.d + "/b")
        self.assertEqual(rec["program"], target)
        self.assertEqual(rec["sha256"], sha(target))
        self.assertEqual(rec["source"], "launcher")
        self.assertEqual(rec["chain"], [{"path": launch, "sha256": sha(launch), "discarded_arg_count": 0}])
        self.assertEqual((rec["prefix"], rec["passed"], rec["notes"]), ([], [], []))
        self.assertEqual(local_run.launcher_lines({"launch": rec}), [])
        self.assertEqual(RX.argv(rec, ["--version"]), [target, "--version"])

    def test_launcher_arguments_are_only_counted_in_records_and_diagnostics(self):
        target = native(self.d + "/opt/tool")
        inner = text(self.d + "/b/inner", plain(target, " --inner=joined-canary"))
        launch = text(self.d + "/a/tool", plain(inner, " --outer separate-canary"))
        rec = self.resolve(self.d + "/a")
        self.assertEqual(rec["program"], target)
        self.assertEqual(rec["prefix"], [])
        self.assertEqual(RX.argv(rec, ["run"]), [target, "run"])
        self.assertEqual(rec["chain"], [{"path": launch, "sha256": sha(launch), "discarded_arg_count": 2},
                                        {"path": inner, "sha256": sha(inner), "discarded_arg_count": 1}])
        self.assertEqual(rec["notes"], ["launcher %s: arguments not carried: 2" % launch,
                                        "launcher %s: arguments not carried: 1" % inner])
        plan = {"launch": rec, "exe": target}
        self.assertEqual(local_run.launcher_lines(plan), ["LAUNCHER=%s arguments not carried: 2" % launch,
                                                          "LAUNCHER=%s arguments not carried: 1" % inner])
        client = local_run.client_record(plan)
        self.assertEqual(client["chain"], rec["chain"])
        self.assertEqual(client["notes"], rec["notes"])
        self.assertNotRegex(json.dumps([rec, client]), "--inner|--outer|joined-canary|separate-canary")

        text(inner, plain(target, " --inner=changed-canary"))
        changed = self.resolve(self.d + "/a")
        self.assertNotEqual(changed["chain"][1]["sha256"], rec["chain"][1]["sha256"])
        self.assertEqual(changed["notes"], rec["notes"])

    def test_failed_launcher_keeps_arguments_out_of_fallback_and_refusal(self):
        launch = text(self.d + "/a/tool", plain(self.d + "/missing", " --unused=fallback-canary"))
        later = native(self.d + "/b/tool")
        rec = self.resolve(self.d + "/a", self.d + "/b")
        self.assertEqual(rec["program"], later)
        self.assertEqual(rec["passed"][0][0], launch)
        with self.assertRaises(RX.RuntimeExecError) as e:
            self.resolve(self.d + "/a")
        self.assertEqual(e.exception.fields["passed"], rec["passed"])
        self.assertNotRegex(json.dumps([rec, e.exception.fields, str(e.exception)]), "--unused|fallback-canary")

    def test_a_link_on_path_and_a_link_as_target_are_followed_to_their_real_paths(self):
        target = native(self.d + "/opt/real/tool")
        os.symlink(self.d + "/opt/real/tool", self.d + "/opt/tool")
        launch = text(self.d + "/share/tool.sh", plain(self.d + "/opt/tool"))
        os.makedirs(self.d + "/a")
        os.symlink(launch, self.d + "/a/tool")
        rec = self.resolve(self.d + "/a")
        self.assertEqual((rec["program"], [c["path"] for c in rec["chain"]]), (target, [launch]))

    def test_two_launchers_deep_is_followed_and_three_is_passed_over(self):
        target = native(self.d + "/opt/tool")
        two = text(self.d + "/l/two", plain(target))
        one = text(self.d + "/a/tool", plain(two))
        rec = self.resolve(self.d + "/a")
        self.assertEqual((rec["program"], [c["path"] for c in rec["chain"]]), (target, [one, two]))
        three = text(self.d + "/l/three", plain(target))
        text(two, plain(three))
        later = native(self.d + "/b/tool")
        rec = self.resolve(self.d + "/a", self.d + "/b")
        self.assertEqual(rec["program"], later)
        [(path, why)] = rec["passed"]
        self.assertEqual(path, one)
        self.assertIn("more than 2 deep", why)
        self.assertIn(three, why)
        with self.assertRaises(RX.RuntimeExecError) as e:
            self.resolve(self.d + "/a")
        self.assertEqual((e.exception.code, e.exception.exit), ("runtime-program-unresolved", 3))

    def test_a_launcher_loop_is_passed_over(self):
        self_loop = text(self.d + "/a/tool", "")
        text(self_loop, plain(self_loop))
        b = text(self.d + "/b/tool", "")
        c = text(self.d + "/l/c", plain(b))
        text(b, plain(c))
        last = native(self.d + "/z/tool")
        rec = self.resolve(self.d + "/a", self.d + "/b", self.d + "/z")
        self.assertEqual(rec["program"], last)
        self.assertEqual([p for p, _ in rec["passed"]], [self_loop, b])
        for _, why in rec["passed"]:
            self.assertIn("a launcher loop", why)

    def test_any_other_script_is_passed_over_with_a_note(self):
        script = text(self.d + "/a/tool", '#!/bin/sh\necho "tool 1.0"\n')
        node = text(self.d + "/b/tool", "#!/usr/bin/env node\nrequire('x')\n")
        last = native(self.d + "/c/tool")
        rec = self.resolve(self.d + "/a", self.d + "/b", self.d + "/c")
        self.assertEqual((rec["program"], rec["source"]), (last, "path"))
        self.assertEqual([p for p, _ in rec["passed"]], [script, node])
        for _, why in rec["passed"]:
            self.assertIn("not a plain launcher", why)
            self.assertIn("not a native program", why)

    def test_a_launcher_of_an_interpreter_is_a_wrapper_and_passed_over(self):
        node = native(self.d + "/opt/node")
        text(self.d + "/a/tool", plain(node, " /opt/t/tool.js"))
        with self.assertRaises(RX.RuntimeExecError) as e:
            self.resolve(self.d + "/a")
        [(_, why)] = e.exception.fields["passed"]
        self.assertIn("a program named node, not tool", why)

    def test_a_launcher_whose_target_is_missing_or_a_script_is_passed_over(self):
        text(self.d + "/a/tool", plain(self.d + "/opt/gone"))
        script = text(self.d + "/opt/tool-real", "#!/bin/sh\necho hi\n")
        launch = text(self.d + "/b/tool", plain(script))
        with self.assertRaises(RX.RuntimeExecError) as e:
            self.resolve(self.d + "/a", self.d + "/b")
        whys = [why for _, why in e.exception.fields["passed"]]
        self.assertIn("a link to nothing", whys[0])
        self.assertIn("the launcher %s starts %s" % (launch, script), whys[1])

    def test_the_reasons_of_procenv_are_kept(self):
        os.makedirs(self.d + "/a")
        os.symlink(self.d + "/nowhere", self.d + "/a/tool")
        native(self.d + "/b/tool")
        os.chmod(self.d + "/b/tool", 0o644)
        multi = native(self.d + "/opt/manager")
        os.makedirs(self.d + "/c")
        os.symlink(multi, self.d + "/c/tool")
        os.makedirs(self.d + "/d/tool")
        last = native(self.d + "/e/tool")
        rec = self.resolve(self.d + "/a", self.d + "/b", self.d + "/c", self.d + "/d", self.d + "/e")
        self.assertEqual(rec["program"], last)
        self.assertEqual([w.split(",")[0].split(":")[0] for _, w in rec["passed"]],
                         ["a link to nothing", "not executable", "it resolves to %s" % multi, "not a regular file"])
        self.assertIn("a wrapper or a shim", rec["passed"][2][1])

    def test_names_the_program_may_have(self):
        for name in ("tool", "tool.bin", "tool-x86_64-unknown-linux-musl"):
            target = native(self.d + "/opt/%s/%s" % (name, name))
            os.makedirs(self.d + "/p" + name)
            os.symlink(target, self.d + "/p" + name + "/tool")
            self.assertEqual(self.resolve(self.d + "/p" + name)["program"], target, name)

    def test_relative_and_repeated_path_entries_are_not_read(self):
        native(self.d + "/a/tool")
        here = os.getcwd()
        os.chdir(self.d + "/a")
        self.addCleanup(os.chdir, here)
        with on_path(".", "a", "", self.d + "/b"):
            with self.assertRaises(RX.RuntimeExecError):
                RX.resolve("tool", platform="linux")
        text(self.d + "/b/tool", "#!/bin/sh\n")
        with self.assertRaises(RX.RuntimeExecError) as e:
            self.resolve(self.d + "/b", self.d + "/b")
        self.assertEqual(len(e.exception.fields["passed"]), 1)

    def test_nothing_found_is_the_unresolved_refusal(self):
        script = text(self.d + "/a/tool", "#!/bin/sh\n")
        with on_path(self.d + "/a", self.d + "/empty"):
            with self.assertRaises(RX.RuntimeExecError) as e:
                RX.resolve("tool", runtime="toolrt", platform="linux")
        err = e.exception
        self.assertEqual((err.code, err.exit, err.fields["exe"], err.fields["runtime"]), ("runtime-program-unresolved", 3, "tool", "toolrt"))
        self.assertTrue(str(err).startswith("no native program for tool of runtime toolrt; passed over: %s (a script" % script), str(err))
        with on_path(self.d + "/empty"):
            with self.assertRaises(RX.RuntimeExecError) as e:
                RX.resolve("tool", platform="linux")
        self.assertEqual(str(e.exception), "no native program for tool of runtime tool; passed over: nothing named tool on PATH")

    def test_a_platform_with_no_magic_finds_no_native_program(self):
        native(self.d + "/a/tool")
        with on_path(self.d + "/a"):
            with self.assertRaises(RX.RuntimeExecError) as e:
                RX.resolve("tool", platform="plan9")
        self.assertIn("names no native magic for plan9", str(e.exception))


class Answer(Base):
    """models.runtime_exec.local.RUNTIME wins over PATH and never falls back to it."""

    def setUp(self):
        super().setUp()
        self.program = native(self.d + "/pinned/tool-bin")
        self.path_tool = native(self.d + "/path/tool")
        self.env = on_path(self.d + "/path")
        self.env.start()
        self.addCleanup(self.env.stop)

    def answer(self, **more):
        a = {"program": self.program, "sha256": sha(self.program), "by": "owner", "at": "2026-12-15T00:00:00Z"}
        a.update(more)
        return a

    def drift(self, answer):
        with self.assertRaises(RX.RuntimeExecError) as e:
            RX.resolve("tool", answer, runtime="toolrt", platform="linux")
        self.assertEqual((e.exception.code, e.exception.exit), ("runtime-program-drift", 1))
        return e.exception

    def test_the_answer_wins_over_path(self):
        rec = RX.resolve("tool", self.answer(), platform="linux")
        self.assertEqual(rec, {"program": self.program, "sha256": sha(self.program), "prefix": [], "chain": [], "passed": [],
                               "source": "answer", "notes": []})

    def test_a_changed_program_is_drift_and_path_is_not_tried(self):
        want = sha(self.program)
        with open(self.program, "ab") as f:
            f.write(b"\0")
        err = self.drift(self.answer(sha256=want))
        self.assertEqual(err.fields["have"], sha(self.program))
        self.assertEqual(str(err), "%s is not the file approved for toolrt (sha256 %s; approved %s by owner at 2026-12-15T00:00:00Z): its sha256 differs"
                         % (self.program, sha(self.program), want))

    def test_the_program_must_be_its_own_real_native_path(self):
        os.symlink(self.program, self.d + "/pinned/link")
        self.assertIn("not its own real path", self.drift(self.answer(program=self.d + "/pinned/link")).fields["why"])
        script = text(self.d + "/pinned/script", plain(self.program))
        self.assertIn("not a native program", self.drift(self.answer(program=script, sha256=sha(script))).fields["why"])
        self.assertIn("cannot be read", self.drift(self.answer(program=self.d + "/pinned/gone")).fields["why"])
        os.chmod(self.program, 0o644)
        self.assertIn("not executable", self.drift(self.answer()).fields["why"])

    def test_a_program_path_that_is_not_absolute_and_normal_is_drift(self):
        for p in ("tool", "pinned/tool-bin", self.d + "/pinned/../pinned/tool-bin", self.d + "//pinned/tool-bin", self.d + "/pinned/tool-bin/"):
            self.assertIn("program is not an absolute, normal path", self.drift(self.answer(program=p)).fields["why"], p)

    def test_the_answer_shape(self):
        self.assertEqual(RX.answer_problems(self.answer()), [])
        self.assertEqual(RX.answer_problems([]), ["the answer is not an object"])
        self.assertEqual(RX.answer_problems(self.answer(sha256="ABC")), ["sha256 is not 64 lowercase hex digits"])
        self.assertEqual(RX.answer_problems(self.answer(by="")), ["by is not a nonempty string"])
        self.assertEqual(RX.answer_problems({k: v for k, v in self.answer().items() if k != "at"}), ["at is not a nonempty string"])
        self.assertEqual(RX.answer_problems(self.answer(argv=["x"])), ["unknown keys: argv"])
        self.assertEqual(RX.answer_problems(self.answer(script="x.js")), ["script is not an object"])
        self.drift(self.answer(sha256="0" * 63))
        self.drift("not an object")

    def test_flags_are_at_most_four_single_letter_words(self):
        script = text(self.d + "/pinned/tool.js", "// the client\n", 0o644)
        good = ([], ["-x"], ["-a", "-B", "-c", "-D"])
        bad = (["-a", "-b", "-c", "-d", "-e"], ["--x"], ["-xy"], ["-1"], ["x"], ["-"], ["-x\n"], "-x", [1], ["- x"])
        for flags in good:
            a = self.answer(script={"path": script, "sha256": sha(script), "flags": flags})
            self.assertEqual(RX.answer_problems(a), [], flags)
        for flags in bad:
            a = self.answer(script={"path": script, "sha256": sha(script), "flags": flags})
            self.assertEqual(RX.answer_problems(a), ["script.flags is not a list of at most 4 words of the form -X"], flags)
            self.drift(a)

    def test_the_prefix_is_the_flags_then_the_pinned_script(self):
        script = text(self.d + "/pinned/tool.js", "// the client\n", 0o644)
        rec = RX.resolve("tool", self.answer(script={"path": script, "sha256": sha(script), "flags": ["-S", "-E"]}), platform="linux")
        self.assertEqual(rec["prefix"], ["-S", "-E", script])
        self.assertEqual(RX.argv(rec, ["exec", "-"]), [self.program, "-S", "-E", script, "exec", "-"])
        rec = RX.resolve("tool", self.answer(script={"path": script, "sha256": sha(script)}), platform="linux")
        self.assertEqual(rec["prefix"], [script])
        self.assertEqual(RX.resolve("tool", self.answer(), platform="linux")["prefix"], [])

    def test_a_changed_or_linked_script_is_drift(self):
        script = text(self.d + "/pinned/tool.js", "// the client\n", 0o644)
        want = sha(script)
        with open(script, "a") as f:
            f.write("// changed\n")
        err = self.drift(self.answer(script={"path": script, "sha256": want}))
        self.assertEqual((err.fields["path"], err.fields["want"], err.fields["why"]), (script, want, "the script: its sha256 differs"))
        os.symlink(script, self.d + "/pinned/link.js")
        err = self.drift(self.answer(script={"path": self.d + "/pinned/link.js", "sha256": sha(script)}))
        self.assertIn("not its own real path", err.fields["why"])
        self.assertIn("script.path is not an absolute, normal path",
                      self.drift(self.answer(script={"path": "tool.js", "sha256": want})).fields["why"])


class VersionProbe(Base):
    """lib/codex_version.py probes the program the ladder finds: the native target of a launcher, not the launcher."""

    def test_the_probe_hashes_and_runs_the_launchers_target(self):
        target = native(self.d + "/opt/tool-x86_64-unknown-linux-musl")
        text(self.d + "/a/tool", plain(target, " --quiet"))
        with on_path(self.d + "/a"), mock.patch.object(codex_version, "query", return_value=(0, "tool-cli 1.2.3")) as q:
            self.assertEqual(codex_version.resolve("tool"), target)
            self.assertEqual(codex_version.installed("tool", ["--version"]), (target, "1.2.3"))
            self.assertEqual(codex_version.launch("tool")["sha256"], sha(target))
        q.assert_called_once_with(target, ["--version"], timeout=5)

    def test_a_script_client_with_no_native_program_is_still_probed(self):
        script = text(self.d + "/a/tool", '#!/bin/sh\necho "tool-cli 4.5.6"\n')
        with on_path(self.d + "/a"):
            self.assertEqual(codex_version.resolve("tool"), script)
            self.assertEqual(codex_version.installed("tool", ["--version"]), (script, "4.5.6"))
        with on_path(self.d + "/empty"):
            self.assertIsNone(codex_version.resolve("tool"))
            self.assertIsNone(codex_version.installed("tool", ["--version"]))

    def test_a_script_first_on_path_is_never_skipped_for_a_client_further_down(self):
        """A stub first on PATH (a hermetic test's) keeps a client later on PATH (the host's) from being started."""
        stub = text(self.d + "/a/tool", '#!/bin/sh\nexit 127\n')
        native(self.d + "/opt/tool")
        text(self.d + "/b/tool", plain(self.d + "/opt/tool"))
        native(self.d + "/c/tool")
        for later in ("/b", "/c"):
            with on_path(self.d + "/a", self.d + later), mock.patch.object(codex_version, "query", return_value=(127, "")) as q:
                self.assertEqual(codex_version.resolve("tool"), stub)
                self.assertIsNone(codex_version.installed("tool", ["--version"]))
            q.assert_called_once_with(stub, ["--version"], timeout=5)
        launch = text(self.d + "/a/tool", plain(self.d + "/opt/tool"))
        with on_path(self.d + "/a", self.d + "/c"):
            rec = codex_version.launch("tool")
        self.assertEqual((rec["program"], rec["chain"][0]["path"]), (self.d + "/opt/tool", launch))


if __name__ == "__main__":
    unittest.main()

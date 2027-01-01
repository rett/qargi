"""Member sandbox policy, bwrap invocation and live containment."""
import os

# hermetic removes QARGI_* including this test-only switch.
REQUIRE = os.environ.get("QARGI_TEST_REQUIRE_SANDBOX") == "1"
import hermetic
import contextlib
import fcntl
import io
import json
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))
import member_sandbox as M
from test_gate_sandbox import ENDED_ORPHAN, MANY_ORPHANS, Held, lock_free, one_second_for_the_dead

PROCESS = {"net": "host", "userns": "nested", "dev": "full"}
PRIVATE = {"net": "private", "userns": "disabled", "dev": "minimal"}
GOLDEN = HERE / "fixtures" / "member-sandbox.golden"


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def allocation_locks(root):
    # A running member can hold a lock on an ancestor of this fixture.
    # Keep real lock checks on the root and everything beneath it.
    ancestors = {(st.st_dev, st.st_ino) for st in map(Path.stat, root.parents)}
    directory_lock = M._directory_lock

    def fixture_lock(fd, command, kind):
        if command == fcntl.F_OFD_GETLK:
            st = os.fstat(fd)
            if (st.st_dev, st.st_ino) in ancestors:
                return fcntl.F_UNLCK
        return directory_lock(fd, command, kind)

    return mock.patch.object(M, "_directory_lock", fixture_lock)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home, self.conf, self.state = [self.root / p for p in ("lead", "conf", "state")]
        self.run_dir = self.root / "scratch" / "qargi.abcdef"
        self.clone = self.run_dir / "clone"
        self.tmp = self.root / "temporary"
        self.out = self.run_dir / "out"
        self.tools = self.home / "tools"
        self.tool = self.home / "installed"
        self.repo = self.root / "repo"
        self.other = self.root / "other"
        for p in (self.clone / ".git", self.run_dir / "home", self.tmp, self.out, self.tools, self.tool, self.repo, self.other):
            p.mkdir(parents=True)
        self.row = {"run": str(self.run_dir), "tmpdir": str(self.tmp), "project": "p", "class": "write", "repo": str(self.repo)}
        self.sibling = self.run_dir.parent / "qargi.ghijkl"
        self.sibling.mkdir()
        self.registry = put(self.state / "local-runs.jsonl", json.dumps(self.row) + "\n" +
                            json.dumps(dict(self.row, run=str(self.sibling), tmpdir=str(self.sibling / "tmp"))) + "\n")
        self.install = put(self.conf / "install.json", json.dumps({"tool_root": str(self.tool)}))
        self.allow = put(self.conf / "secret-scan/p.allow", "")
        self.project = self.conf / "projects/p.json"
        put(self.conf / "projects/q.json", json.dumps({"repo": {"path": str(self.other)}}))
        self.answers()
        self.enterContext(mock.patch.dict(os.environ, {
            "HOME": str(self.home), "QARGI_CONF": str(self.conf), "QARGI_STATE": str(self.state),
            "QARGI_AUTH": str(self.root / "authority"), "XDG_RUNTIME_DIR": str(self.root / "runtime"),  # hermetic: allow lock (scratch only)
            "XDG_CONFIG_HOME": str(self.home / ".config"), "XDG_CACHE_HOME": str(self.home / ".cache"),
            "GATE_LEDGER": str(self.root / "ledger"), "CHECK_RECORD_KEY": str(self.root / "signing/key"),
            "CODEX_HOME": str(self.root / "runtime-home"),
            "PATH": "/usr/bin:/bin",
        }))
        for key in ("QARGI_AUTH", "XDG_RUNTIME_DIR", "GATE_LEDGER", "CODEX_HOME"):  # hermetic: allow lock (scratch only)
            Path(os.environ[key]).mkdir()

    def answers(self, **settings):
        put(self.project, json.dumps({"repo": {"path": str(self.repo)}, "sandbox": {"member": settings}}))

    def installed_command(self, source="link"):
        put(self.install, json.dumps({"tool_root": str(self.tool), "source": source}))
        command = put(self.tool / "bin/qargi", "#!/bin/sh\nexit 37\n")
        command.chmod(0o755)
        link = self.home / ".local/bin/qargi"
        link.parent.mkdir(parents=True)
        link.symlink_to(command)
        os.environ["PATH"] = ".:" + str(link.parent) + ":/usr/bin:/bin"
        return command, link

    def login_markers(self, second_home):
        xdg = self.root / "config"
        os.environ["XDG_CONFIG_HOME"] = str(xdg)
        external = self.root / "external"
        (self.home / ".claude").symlink_to(external / "first")
        (second_home / ".codex").symlink_to(external / "second")
        return [put(p / "marker", "fixture") for p in (xdg / "anthropic", external / "first", external / "second")]

    def isolate_allocation_locks(self):
        self.enterContext(allocation_locks(self.root))


class Policy(Scratch):
    def setUp(self):
        super().setUp()
        self.passwd = self.root / "account"
        self.passwd.mkdir()
        self.enterContext(mock.patch.object(M.pwd, "getpwuid", return_value=mock.Mock(pw_dir=str(self.passwd))))
        self.isolate_allocation_locks()

    def test_shipped_privacy_does_not_consult_the_pack_library(self):
        import guard
        for name in ("claude-code", "claude-platform", "codex", "extra"):
            put(self.conf / "packs/providers" / name / "definition.json", "broken overlay")
        with (mock.patch.object(M.provider, "names", side_effect=AssertionError("provider discovery")),
              mock.patch.object(M.provider, "definition", side_effect=AssertionError("provider lookup")),
              mock.patch.object(M.paths_doc, "login_dirs", side_effect=AssertionError("library login paths"))):
            data = M.member_policy.load()
            self.assertEqual(guard.shipped_defaults(), ("claude-code", data.default["barrier"]["hook"], guard.DEFAULT_MCP))
            self.assertTrue({".claude", ".claude.json", ".codex", ".codex-members"} <= set(data.homes))
            self.assertTrue({"CODEX_HOME", "CLAUDE_CONFIG_DIR"} <= set(data.home_env))
            self.assertIn("anthropic", data.config_dirs)
            relocated = self.root / "second-home"
            relocated.mkdir()
            for home in (self.home, self.passwd):
                for name in data.homes + [".config/anthropic"]:
                    put(home / name / "marker", "fixture")
            with mock.patch.dict(os.environ, CLAUDE_CONFIG_DIR=str(relocated)):
                roots = M._roots(str(self.run_dir))
                checks = {key: (paths, ids) for key, paths, _, ids in M._leaks(roots, [])}
                _, ids = checks["runtime-homes"]
                for h in (roots["HOME"], roots["PASSWD_HOME"]):
                    for name in data.homes + [".config/anthropic"]:
                        self.assertIn(os.path.join(h, name), [p for p, _, _ in ids])
                self.assertIn(str(self.home / ".config/anthropic"), [p for p, _, _ in checks["cloud-keys"][1]])
                for shape, modes in (("per_call", None), ("process", PRIVATE)):
                    box = M.view(self.row, shape, modes)
                    for path in (str(relocated), os.environ["CODEX_HOME"]):
                        self.assertIn(path, box.no_bind)
                        self.assertIn(path, [p for p, _, _ in ids])

    def outside_hidden_roots(self):
        # Model scratch on an ordinary filesystem even under a suite's private tmpfs.
        self.enterContext(mock.patch.dict(M.POLICY, hide=["{HOME}", "{PASSWD_HOME}"]))
        self.enterContext(mock.patch.object(M.gate, "SHARED_TMP", ()))
        self.enterContext(mock.patch.object(M.gate, "_tmpfs_targets", M.gate.hidden_areas))

    def test_login_mounts_and_later_binds(self):
        self.outside_hidden_roots()
        markers = self.login_markers(self.passwd)
        other = put(self.root / "config/sibling/settings", "public")
        masks = M._expect(M.view(self.row, "per_call"))["tmpfs"]
        self.assertFalse(any(M.paths_doc.below(str(other), mask) for mask in masks))
        self.answers(binds=[str(other.parent)])
        self.assertTrue(M.visible(other, self.row))
        self.answers()
        plan = dict(sandbox=PRIVATE, env_pass=[], home=None, runtime="other", exe=str(put(self.tools / "client", "mock")))
        with mock.patch.object(M.local_run.RX, "is_native", return_value=True):
            for marker in markers:
                with self.subTest(marker=marker):
                    self.assertFalse(M.visible(marker, self.row))
                    for shape, modes in (("per_call", None), ("process", PROCESS)):
                        for box in (M.view(self.row, shape, modes), M._probe_view(shape, modes)):
                            self.assertIn(str(marker.parent), M._expect(box)["tmpfs"])
                        self.answers(binds=[str(marker.parent.parent)])
                        with self.assertRaises(M.Refused):
                            M.view(self.row, shape, modes)
                        self.answers()
                    with self.assertRaises(M.Refused):
                        M.local_run.process_view(plan | {"launch": {"files": [plan["exe"], str(marker)]}}, self.row)
                    with self.assertRaises(M.Refused):
                        M.view(self.row, "process", PRIVATE, executable=str(marker))
                    box = M.view(self.row, "process", PRIVATE)
                    box.binds[str(marker.parent)] = "rw"
                    with self.assertRaisesRegex(M.Refused, "protected path"):
                        M.argv(box, 5, 6, range(len(box.data)))

    def test_home_traversal_masks_the_real_login_in_views_and_probes(self):
        self.outside_hidden_roots()
        (self.home / "child").mkdir()
        (self.other / "link").symlink_to("../lead/child")
        target = put(self.root / "outside/login/marker", "fixture").parent
        (self.home / ".codex").symlink_to(target)
        config = put(self.home / ".config/anthropic/marker", "fixture").parent
        del os.environ["XDG_CONFIG_HOME"]
        for home in (self.home, self.other / "link/.."):
            with self.subTest(home=home), mock.patch.dict(os.environ, HOME=str(home)):
                roots = M._roots(str(self.run_dir))
                self.assertEqual(roots["HOME"], str(self.home))
                self.assertEqual(roots["PASSWD_HOME"], str(self.passwd))
                for shape, modes in (("per_call", None), ("process", PROCESS)):
                    for box in (M.view(self.row, shape, modes), M._probe_view(shape, modes)):
                        self.assertIn(str(target), M._expect(box)["tmpfs"])
                    self.answers(binds=[str(target)])
                    with self.assertRaises(M.Refused):
                        M.view(self.row, shape, modes)
                    self.answers()
                ids = {key: rows for key, _, _, rows in M._leaks(roots, [])}
                for key, directory in (("runtime-homes", target), ("cloud-keys", config)):
                    st = directory.stat()
                    self.assertIn((str(directory), st.st_dev, st.st_ino), ids[key])

    def test_relative_runtime_home_and_xdg_traverse_links_before_dot_dot(self):
        self.outside_hidden_roots()
        (self.root / "actual/child").mkdir(parents=True)
        (self.tools / "link").symlink_to("../../actual/child")
        runtime = put(self.root / "actual/runtime/marker", "fixture").parent
        config = put(self.root / "linked-config/marker", "fixture").parent
        entry = self.root / "actual/anthropic"
        entry.symlink_to(config)
        os.environ.update(CODEX_HOME="../tools/link/../runtime", XDG_CONFIG_HOME=str(self.tools / "link/.."))
        (self.home / ".config").mkdir()
        with contextlib.chdir(self.home / ".config"):
            roots = M._roots(str(self.run_dir))
            ids = {key: [p for p, _, _ in rows] for key, _, _, rows in M._leaks(roots, [])}
            for shape, modes in (("per_call", None), ("process", PROCESS)):
                for box in (M.view(self.row, shape, modes), M._probe_view(shape, modes)):
                    self.assertIn(str(entry), box.logins)
                    for path in (runtime, config):
                        self.assertIn(str(path), M._expect(box)["tmpfs"])
            self.assertIn(str(runtime), ids["runtime-homes"])
            self.assertIn(str(config), ids["cloud-keys"])

    def test_xdg_siblings_and_linked_config(self):
        self.outside_hidden_roots()
        xdg = self.root / "xdg"
        xdg.mkdir()
        login = xdg / "anthropic"
        target = put(self.root / "relocated/marker", "fixture")
        login.symlink_to(target.parent)
        os.environ.update(XDG_CONFIG_HOME=str(xdg), XDG_STATE_HOME=str(xdg / "state"))
        tools = xdg / "state/tools"
        tools.mkdir(parents=True)
        self.answers(binds=[str(tools)])
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            box = M.view(self.row, shape, modes)
            self.assertEqual(box.binds[str(tools)], "ro")
            self.assertIn(str(target.parent), M._expect(box)["tmpfs"])
        self.assertFalse(M.visible(target, self.row))
        os.environ["XDG_CONFIG_HOME"] = "relative"
        self.assertNotIn(str(target.parent), M._expect(M.view(self.row, "per_call"))["tmpfs"])
        self.answers(binds=[str(target.parent)])
        self.assertTrue(M.visible(target, self.row))

    def test_private_file_and_reexposed_targets_fail_closed(self):
        self.outside_hidden_roots()
        link = self.home / ".claude.json"
        for target in (put(self.root / "external/file", "fixture"), self.project, self.allow, self.run_dir.parent,
                       self.out, self.tmp, self.tool):
            link.symlink_to(target)
            for shape, modes in (("per_call", None), ("process", PROCESS)):
                with self.subTest(target=target, shape=shape), self.assertRaises(M.Refused):
                    M.view(self.row, shape, modes)
            link.unlink()
        link.symlink_to(put(self.passwd / "hidden", "fixture"))
        self.assertFalse(M.visible(link, self.row))
        M.view(self.row, "per_call")

    def test_plain_links_stop_strong_dispatch_before_credentials_or_attempt(self):
        runner = M.local_run
        run = self.row["run"]
        home = dict(links=[("auth", "fixture")], copies=[("other", "fixture")])
        plan = dict(project="p", sandbox=PROCESS, home=home, runtime="fixture", env={"TMPDIR": str(self.tmp)})
        with (mock.patch.object(runner.A, "Store") as store, mock.patch.object(M, "probe", return_value=(True, "")),
              mock.patch.object(runner, "check_signin_early") as signin, mock.patch.object(runner, "take_lock") as lock,
              mock.patch.object(runner, "run_owned_lane") as attempt, mock.patch.object(runner.P, "sandbox_acceptance") as weak):
            for role in ("write", "read-only"):
                plan["class"] = role
                store.return_value.authority.return_value = self.row | {"class": role}
                with self.assertRaisesRegex(runner.Stop, "member-sandbox-off.*plain dispatch.home.*private copy") as error:
                    runner.run_owned(plan, run, None, None)
                self.assertEqual(error.exception.code, 1)
            for step in (signin, lock, attempt, weak):
                step.assert_not_called()

    def prepared_tmp(self):
        """Create private scratch evidence and hold the real lifecycle lock on fd 7."""
        self.tmp = self.tmp.rename(self.root / "qargi-run.Abc123")
        self.row.update(tmpdir=str(self.tmp), lifecycle=1, command_request=1)
        for directory in (self.state, self.run_dir, self.tmp):
            directory.chmod(0o700)
        put(self.registry, json.dumps(self.row) + "\n").chmod(0o600)
        store = M.local_run.A.Store(self.run_dir)
        try:
            saved = os.dup(7)
        except OSError:
            saved = None
        if saved is not None:
            self.addCleanup(os.close, saved)
            self.addCleanup(os.dup2, saved, 7)
        fd = store.open_lock()
        if fd != 7:
            os.dup2(fd, 7)
            os.close(fd)
        self.addCleanup(os.close, 7)
        fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fd, tmp = store.open_work(str(self.tmp))
        try:
            tmp["generation"] = store._stamp_generation(fd)
        finally:
            os.close(fd)
        work = dict(run=store._work_identity(self.row["run"]), tmp=tmp)
        Path(store.path).mkdir(mode=0o700)
        put(Path(store.path) / "work.json", json.dumps(work)).chmod(0o600)
        return store

    def test_early_refresh_holds_mounts_through_dispatch(self):
        self.prepared_tmp()
        runner = M.local_run
        source = str(put(self.home / ".codex-members/marker", "fixture"))
        work = self.tmp / "refresh/work"
        work.mkdir(parents=True)
        home = dict(copies=[("auth", source)], expires={}, refresh_tried=set(),
                    private={"auth": {"expiry": {}, "refresh": {}}})
        plan = dict(home=home, timeout_s=60, env={"TMPDIR": str(self.tmp)},
                    exe=str(put(self.tools / "client", "\x7fELF")))

        def refresh(*args):
            _, reader = runner.start_runtime(plan, ["fixture"], stdin=None, stdout=None, stderr=None,
                                             refresh=(str(work), {}, source))
            os.close(reader)
            return b"fresh", 9000

        fd = os.open(work.parent, os.O_DIRECTORY)
        self.addCleanup(os.close, fd)

        def dispatch(*args):
            self.assertEqual(M._directory_lock(fd, fcntl.F_OFD_GETLK, fcntl.F_WRLCK), fcntl.F_RDLCK)

        with (mock.patch.object(runner, "prepare_sandbox", return_value=self.row),
              mock.patch.object(runner, "process_view", return_value=M.view(self.row, "process", PRIVATE)),
              mock.patch.object(runner, "load_copy", return_value=(b"expiring", 1)),
              mock.patch.object(runner, "refresh_signin", side_effect=refresh),
              mock.patch.object(subprocess, "Popen") as launch,
              mock.patch.object(runner, "run_owned_lane", side_effect=dispatch) as lane):
            runner.run_owned(plan, self.row["run"], None, runner.Signals())
            launch.assert_called_once()
            lane.assert_called_once()
            self.assertEqual(M._directory_lock(fd, fcntl.F_OFD_GETLK, fcntl.F_WRLCK), fcntl.F_UNLCK)

    def test_only_the_refresh_gets_its_one_source_file(self):
        source = str(put(self.home / ".codex-members/marker", "fixture"))
        box = M.view(self.row, "process", PRIVATE)
        box.binds[source] = "rw"
        fds = range(len(box.data))
        with self.assertRaises(M.Refused):
            M.argv(box, 5, 6, fds)
        self.assertIn(source, M.argv(box, 5, 6, fds, refresh_source=source))
        directory = os.path.dirname(source)
        box.binds[directory] = "rw"
        for path in (directory, source):
            with self.assertRaises(M.Refused):
                M.argv(box, 5, 6, fds, refresh_source=path)

    def test_login_probe_uses_host_identity(self):
        markers = self.login_markers(self.passwd)
        roots = M._roots(str(self.run_dir))
        checks = [c for c in M._leaks(roots, []) if c[0] in ("cloud-keys", "runtime-homes")]
        env = M.view(self.row, "per_call").env

        def detected():
            return json.loads(subprocess.check_output([sys.executable, "-I", "-c", M._LEAK_TEST, json.dumps(checks)], env=env))

        self.assertEqual(detected(), ["cloud-keys", "runtime-homes"])
        for marker in markers:
            marker.parent.rename(marker.parent.with_suffix(".original"))
            marker.parent.mkdir()
        for link in (self.home / ".claude", self.passwd / ".codex"):
            link.unlink()
        Path(os.environ["CODEX_HOME"]).rename(self.root / "saved")
        self.assertEqual(detected(), [])
        # Only the direct target remains visible, with its original identity.
        target = markers[1].parent
        target.rmdir()
        target.with_suffix(".original").rename(target)
        self.assertEqual(detected(), ["runtime-homes"])

    def test_private_binds_in_both_homes_even_for_an_unrelated_runtime(self):
        passwd = self.root / "passwd"
        plan = dict(sandbox=PRIVATE, env_pass=[], home=None, runtime="other", exe=str(put(self.tools / "runtime", "mock")))
        with (mock.patch.object(M.pwd, "getpwuid", return_value=mock.Mock(pw_dir=str(passwd))),
              mock.patch.object(M.local_run.RX, "is_native", return_value=True)):
            for home in (self.home, passwd):
                for name in (".claude", ".claude.json", ".codex", ".codex-members", ".config/anthropic", ".config/gh", ".ssh"):
                    directory = home / name
                    file = put(directory / "client", "mock")
                    with self.subTest(path=directory):
                        self.answers(binds=[str(directory)])
                        with self.assertRaises(M.Refused):
                            M.view(self.row, "per_call")
                        self.answers()
                        with self.assertRaises(M.Refused):
                            M.local_run.process_view(plan | {"launch": {"files": [plan["exe"], str(file)]}}, self.row)
            # A private home linked into an otherwise permitted directory still prevents binding the parent.
            (passwd / ".codex-members/client").unlink()
            (passwd / ".codex-members").rmdir()
            (passwd / ".codex-members").symlink_to(self.tools / "hidden")
            self.answers(binds=[str(self.tools)])
            with self.assertRaises(M.Refused):
                M.view(self.row, "process", PRIVATE)

    def test_shipped_index_covers_each_pack_and_rejects_unsafe_or_missing_data(self):
        providers = HERE.parent / "lib/providers"
        index = json.loads((providers / "policy/member.json").read_text())
        names = {p.stem for p in providers.glob("*.json") if json.loads(p.read_text()).get("kind") == "provider"}
        self.assertEqual(set(index["providers"]), names)
        target = self.root / "providers"
        for name in ["policy/member", *names]:
            put(target / (name + ".json"), (providers / (name + ".json")).read_text())
        with mock.patch.object(M.member_policy, "__file__", str(self.root / "member_policy.py")):
            file = target / "codex.json"
            doc = json.loads(file.read_text())
            login = doc["resources"]["logins"]
            login.update(home_paths=[".mock"], home_env="MOCK_HOME", canary={"id": "mock", "path": ".mock/token"})
            put(file, json.dumps(doc))
            self.assertEqual(M.member_policy.load().canaries["mock"], ".mock/token")
            for bad in ("../token", "/absolute", ".mock/..", ".mock/a;id", ".other/token"):
                login["canary"]["path"] = bad
                put(file, json.dumps(doc))
                with self.subTest(path=bad), self.assertRaises(ValueError):
                    M.member_policy.load()
            file.unlink()
            with self.assertRaises(FileNotFoundError):
                M.member_policy.load()
            file.symlink_to(providers / "codex.json")
            with self.assertRaises(ValueError):
                M.member_policy.load()

    def test_hidden_areas_and_empty_defaults(self):
        passwd = self.root / "passwd"
        passwd.mkdir()
        with mock.patch.object(M.pwd, "getpwuid", return_value=mock.Mock(pw_dir=str(passwd))):
            box = M.view(self.row, "per_call")
            for p in (passwd, self.home, self.conf, self.state, self.root / "authority", self.root / "runtime", self.other,
                      self.repo, self.run_dir.parent, self.root / "ledger", self.root / "signing", *M.gate.SHARED_TMP):
                self.assertIn(str(p), box.protected)
            self.assertNotIn(str(self.tools), box.binds)
            self.assertFalse(M.visible(passwd / "private", self.row))
            self.answers(binds=[str(passwd)])
            with self.assertRaises(M.Refused):
                M.view(self.row, "per_call")

    def test_new_run_and_tmp_need_permanent_masks_in_both_shapes(self):
        # Check the real defaults without allocating anything in a shared directory.
        roots = set(M.allocation_roots())
        for root in ("/dev/shm", "/tmp", "/var/tmp", str(self.passwd)):  # hermetic: allow tmp (policy constants only)
            if os.path.isdir(root):
                self.assertIn(os.path.realpath(root), roots)
        self.outside_hidden_roots()
        self.assertEqual(list(M.allocation_roots()), [str(self.passwd)])
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            masks = M._expect(M.view(self.row, shape, modes))["tmpfs"]
            self.assertIn(str(self.passwd), masks)
        scratch = str(self.passwd / ".cache/runs")
        Path(scratch).mkdir(parents=True)
        M.allocation_exclusions(scratch, None)
        M.allocation_exclusions(scratch, scratch)
        M.allocation_exclusions(scratch, str(self.passwd))
        for unsafe in (self.home, self.run_dir.parent, self.root / "account-other", self.root / "custom"):
            with self.subTest(place=unsafe), self.assertRaisesRegex(M.Refused, "unsafe QARGI_RUN_TMP"):
                M.allocation_exclusions(scratch, str(unsafe))
            for parent in (None, scratch):
                with self.subTest(place=unsafe, parent=parent), self.assertRaisesRegex(M.Refused, "unsafe --scratch"):
                    M.allocation_exclusions(str(unsafe), parent)

    def test_new_tmp_cannot_land_under_a_restored_directory(self):
        self.answers(binds=[str(self.tools)])
        with mock.patch.object(M, "allocation_roots", return_value=[str(self.root)]):
            for restored in (self.tools, self.tool, self.clone, self.tmp, self.out, self.run_dir / "home", self.run_dir):
                with self.subTest(restored=restored):
                    for parent in (str(restored), str(restored / "child")):
                        with self.assertRaisesRegex(M.Refused, "unsafe QARGI_RUN_TMP"):
                            M.allocation_exclusions(str(self.root), parent)
                        with self.assertRaisesRegex(M.Refused, "unsafe --scratch"):
                            M.allocation_exclusions(parent, None)
            sibling = self.home / "tools-sibling"
            sibling.mkdir()
            M.allocation_exclusions(str(self.root), str(sibling))

    def test_allocation_checks_locks_up_to_the_fixture_root(self):
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            M._directory_lock(fd, fcntl.F_OFD_SETLK, fcntl.F_RDLCK)
            with self.assertRaises(M.Refused) as error:
                M.allocation_exclusions(str(self.passwd), None)
            self.assertTrue(str(error.exception).endswith("active member bind) " + str(self.root)))
        finally:
            os.close(fd)
        M.allocation_exclusions(str(self.passwd), None)

    def test_live_tool_bind_outlasts_its_configuration(self):
        child = self.tools / "inner"
        child.mkdir()
        with mock.patch.object(M, "allocation_roots", return_value=[str(self.root)]):
            for shape, modes in (("per_call", None), ("process", PROCESS)):
                self.answers(binds=[str(self.tools)])
                box = M.view(self.row, shape, modes)
                with contextlib.ExitStack() as locks:
                    box.hold_directories(locks)
                    self.answers()
                    with self.assertRaisesRegex(M.Refused, "active member bind"):
                        M.allocation_exclusions(str(self.root), str(child))
                    with self.assertRaisesRegex(M.Refused, "active member bind"):
                        M.allocation_exclusions(str(child), None)
                    with self.assertRaisesRegex(M.Refused, "active member bind"):
                        M.allocation_exclusions(str(child), str(self.root))
                    moved = self.tmp.rename(self.root / "moved")
                    with self.assertRaisesRegex(M.Refused, "active member bind"):
                        M.allocation_exclusions(str(self.root), str(moved))
                    moved.rename(self.tmp)
                M.allocation_exclusions(str(self.root), str(child))
                M.allocation_exclusions(str(child), str(self.root))

    def test_prepare_publishes_before_a_waiting_launch_checks_binds(self):
        # Pause after real allocation. Configure a bind and build the view
        # while the new TMP is still absent from the registry.
        staging = self.passwd / "staging"
        staging.mkdir()
        run = self.passwd / "qargi.Abc123"
        run.mkdir()
        state = os.open(self.state, os.O_DIRECTORY)
        self.addCleanup(os.close, state)
        fcntl.flock(state, fcntl.LOCK_SH)
        os.environ["QARGI_RUN_TMP"] = str(staging)
        tmp = M.local_run.A.Store(run).make_tmp(str(staging))
        self.answers(binds=[str(staging)])
        box = M.view(self.row, "per_call")
        with mock.patch.object(M, "ALLOCATION_WAIT", 0), contextlib.ExitStack() as locks:
            with self.assertRaisesRegex(M.Refused, "allocation busy"):
                box.hold_directories(locks)
        waiting = threading.Event()
        flock = fcntl.flock

        def observe(fd, mode):
            try:
                flock(fd, mode)
            except BlockingIOError:
                waiting.set()
                raise

        with contextlib.ExitStack() as locks, ThreadPoolExecutor(1) as pool, mock.patch.object(fcntl, "flock", observe):
            launch = pool.submit(box.hold_directories, locks)
            try:
                self.assertTrue(waiting.wait(2))
                self.assertFalse(launch.done())
                with self.registry.open("a") as stream:
                    stream.write(json.dumps(dict(run=str(run), tmpdir=tmp["path"])) + "\n")
            finally:
                flock(state, fcntl.LOCK_UN)
            with self.assertRaisesRegex(M.Refused, "protected path"):
                launch.result(timeout=5)

    def test_direct_launch_masks_a_checkout_created_during_the_allocation_wait(self):
        self.outside_hidden_roots()
        late = self.root / "late"
        put(self.conf / "projects/q.json", json.dumps({"repo": {"path": str(late)}}))
        hold = M.View.hold_directories

        def wait(box, stack):
            late.mkdir()
            hold(box, stack)

        launched = []

        def launch(start, spec, *args, **kwargs):
            launched.append((start(3, 4), spec["expect"]))
            return ['{"phase":"contained"}', '{"phase":"done","exit":0,"left":false}'], 0, "", None

        for shape, modes, command in (("per_call", None, "true"), ("process", PROCESS, ["/bin/true"])):
            with (self.subTest(shape=shape), mock.patch.object(M.View, "hold_directories", wait),
                  mock.patch.object(M.gate, "find_bwrap", return_value="/usr/bin/bwrap"),
                  mock.patch.object(M.gate, "launch", launch)):
                self.assertEqual(M.run(self.row, command, shape, modes), 0)
                args, expect = launched.pop()
                mounts = [args[i + 1] for i, arg in enumerate(args) if arg == "--tmpfs"]
                self.assertIn(str(late), mounts)
                # The helper refuses a mount it was not told about, so it must expect the same masks.
                self.assertIn(str(late), expect["tmpfs"])
                self.assertIn(str(late), expect["writable"])
            late.rmdir()

    def test_launch_rechecks_foreign_run_and_releases_coordination_before_child(self):
        self.answers(binds=[str(self.tools)])
        box = M.view(self.row, "process", PROCESS)
        with contextlib.ExitStack() as locks:
            box.hold_directories(locks)
            state = os.open(self.state, os.O_DIRECTORY)
            locks.callback(os.close, state)
            fcntl.flock(state, fcntl.LOCK_SH | fcntl.LOCK_NB)
        with self.registry.open("a") as stream:
            stream.write(json.dumps(dict(run=str(self.tools / "new"), tmpdir=str(self.passwd / "external"))) + "\n")
        with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "protected path"):
            box.hold_directories(locks)

    def test_external_tmp_under_historical_scratch(self):
        self.outside_hidden_roots()
        parent = self.root / "historical"
        parent.mkdir()
        self.tmp = parent / "qargi-run.Abc123"
        self.tmp.mkdir()
        self.row["tmpdir"] = str(self.tmp)
        old = dict(run=str(parent / "qargi.OLD123"), tmpdir=str(parent / "gone"),
                   cleaned="2025-01-01T00:00:00Z")
        data = "\n".join(map(json.dumps, (self.row, old)))
        put(self.registry, data)
        with mock.patch.object(M, "allocation_roots", return_value=[str(self.root)]):
            M.allocation_exclusions(str(self.run_dir.parent), str(parent))
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            with self.subTest(shape=shape):
                box = M.view(self.row, shape, modes)
                self.assertIn(str(parent), M._expect(box)["tmpfs"])
                self.assertEqual(box.binds[str(self.tmp)], "rw")
                with contextlib.ExitStack() as locks:
                    box.hold_directories(locks)
        self.assertEqual(self.registry.read_text(), data)

    def test_generated_names_cannot_contain_historical_parents(self):
        run = self.passwd / "qargi.Abc123"
        run.mkdir()
        store = M.local_run.A.Store(run)
        candidate = self.passwd / "qargi-run.AAAAAA"
        alias = self.root / "old-parent"
        alias.symlink_to(self.passwd)
        for parent in (run, run / "gone", candidate, candidate / "gone",
                       alias / candidate.name / "gone"):
            old = dict(run=str(parent / "qargi.OLD123"), tmpdir=str(parent / "former"),
                       cleaned="2025-01-01T00:00:00Z")
            put(self.registry, json.dumps(old))
            with (self.subTest(parent=parent), mock.patch.dict(os.environ, QARGI_RUN_TMP=str(self.passwd)),
                  mock.patch.object(secrets, "choice", return_value="A"), mock.patch.object(os, "mkdir") as create):
                with self.assertRaisesRegex(M.local_run.A.Refuse, "historical scratch parent|no free"):
                    store.make_tmp(str(self.passwd))
                create.assert_not_called()
                self.assertFalse(candidate.exists())

    def test_scratch_masks_never_authorize_tools_or_overlap(self):
        parent = self.root / "history"
        tools = parent / "other/tools"
        tools.mkdir(parents=True)
        alias = self.root / "alias"
        alias.symlink_to(parent)
        with self.registry.open("a") as stream:
            stream.write(json.dumps(dict(run=str(alias / "gone"), tmpdir=str(parent / "gone"), cleaned="2026-01-02T00:00:00Z")))
        original = self.registry.read_text()
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            put(self.registry, original)
            for tool in (tools, parent, parent.parent):
                self.answers(binds=[str(tool)])
                with self.subTest(tool=tool, shape=shape), self.assertRaises(M.Refused):
                    M.view(self.row, shape, modes)
            self.answers()
            conflict = self.row | {"tmpdir": str(parent)}
            put(self.registry, original + "\n" + json.dumps(conflict))
            with self.assertRaisesRegex(M.Refused, "protected path"):
                M.view(conflict, shape, modes)
            nested = parent / "new"
            nested.mkdir(exist_ok=True)
            current = self.row | {"tmpdir": str(nested)}
            put(self.registry, original + "\n" + json.dumps(current))
            M.view(current, shape, modes)
            for foreign in (parent, nested, nested / "child"):
                link = self.root / "redirect"
                link.symlink_to(foreign)
                for run, tmp in ((link, self.other), (self.sibling, link)):
                    row = dict(run=str(run), tmpdir=str(tmp), closed="2026-01-01T00:00:00Z")
                    put(self.registry, json.dumps(current) + "\n" + json.dumps(row))
                    with self.subTest(run=run, tmp=tmp, shape=shape), self.assertRaisesRegex(M.Refused, "protected path"):
                        M.view(current, shape, modes)
                link.unlink()

    def test_checkout_forms_protect_mounts_and_allocations(self):
        self.outside_hidden_roots()
        lexical, real = self.root / "lexical", self.root / "real"
        lexical.mkdir()
        (real / "child").mkdir(parents=True)
        (lexical / "link").symlink_to(real / "child")
        site = str(lexical / "link/..")
        for group, key in (("repo", "path"), ("worktrees", "root")):
            put(self.conf / "projects/q.json", json.dumps({group: {key: site}}))
            for shape, modes in (("per_call", None), ("process", PROCESS)):
                box = M.view(self.row, shape, modes)
                for path in (lexical, real):
                    self.assertIn(str(path), M._expect(box)["tmpfs"])
                    with mock.patch.object(M, "allocation_roots", return_value=[str(self.root)]):
                        with self.assertRaises(M.Refused):
                            M.allocation_exclusions(str(path), None)
                    conflict = self.row | {"tmpdir": str(path)}
                    put(self.registry, json.dumps(conflict))
                    with self.assertRaisesRegex(M.Refused, "protected path"):
                        M.view(conflict, shape, modes)
                    put(self.registry, json.dumps(self.row))
                    self.answers(binds=[str(path)])
                    with self.assertRaises(M.Refused):
                        M.view(self.row, shape, modes)
                    self.answers()
            # The actual checkout can coincide with SCR even though its
            # lexical name and the current run's parent differ.
            (lexical / "link").unlink()
            (lexical / "link").symlink_to(self.run_dir)
            for shape, modes in (("per_call", None), ("process", PROCESS)):
                with self.assertRaises(M.Refused):
                    M.view(self.row, shape, modes)
            (lexical / "link").unlink()
            (lexical / "link").symlink_to(real / "child")

    def test_final_check_rereads_protected_sites_after_lock_wait(self):
        boxes = [M.view(self.row, "per_call"), M.view(self.row, "process", PROCESS)]
        put(self.conf / "projects/q.json", json.dumps({"repo": {"path": str(self.tmp / "checkout")}}))
        for box in boxes:
            with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "protected path"):
                box.hold_directories(locks)

    def test_final_check_invalidates_new_and_redirected_checkouts(self):
        self.outside_hidden_roots()
        self.answers(binds=[str(self.tools)])
        site = self.root / "visible"
        site.mkdir()
        alias = self.root / "checkout"
        project = self.conf / "projects/q.json"
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            for path in (self.tools, site):
                put(project, "{}")
                box = M.view(self.row, shape, modes)
                self.assertIn(str(self.tools), box.binds)
                self.assertNotIn(str(site), M._expect(box)["tmpfs"])
                put(project, json.dumps({"worktrees": {"root": str(path)}}))
                with self.subTest(shape=shape, path=path), contextlib.ExitStack() as locks, self.assertRaises(M.Refused):
                    box.hold_directories(locks)
            alias.symlink_to(self.other)
            put(project, json.dumps({"repo": {"path": str(alias)}}))
            box = M.view(self.row, shape, modes)
            alias.unlink()
            alias.symlink_to(site)
            with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "masks changed"):
                box.hold_directories(locks)
            alias.unlink()

    def test_a_registered_checkout_that_is_a_file_stops_the_launch(self):
        """The gate masks directories only, so the file would stay readable."""
        self.outside_hidden_roots()
        site = self.root / "site"
        alias = self.root / "alias"
        alias.symlink_to(site)
        project = self.conf / "projects/q.json"
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            for group, key, path in (("repo", "path", site), ("worktrees", "root", site), ("repo", "path", alias)):
                with self.subTest(shape=shape, group=group, path=path):
                    put(project, json.dumps({group: {key: str(path)}}))
                    box = M.view(self.row, shape, modes)  # an absent checkout needs no mask
                    put(site, "visible")
                    with self.assertRaisesRegex(M.Refused, "registered checkout"):
                        M.view(self.row, shape, modes)
                    with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "masks changed"):
                        box.hold_directories(locks)
                    site.unlink()
            put(project, json.dumps({"repo": {"path": str(put(self.home / "file", "hidden"))}}))
            M.view(self.row, shape, modes)  # below a mask already

    def bad_checkouts(self):
        """Kind -> (path, problem). No problem is a checkout that needs no correction."""
        (self.root / "loop").symlink_to(self.root / "loop")
        closed = self.root / "closed"
        closed.mkdir(mode=0)
        self.addCleanup(closed.chmod, 0o700)
        kinds = {
            "file": (put(self.root / "site", "visible"), "is not a directory"),
            "below a file": (self.root / "site/repo", "cannot be resolved (ENOTDIR)"),
            "link loop": (self.root / "loop", "cannot be resolved (ELOOP)"),
            "covered file": (put(self.home / "file", "hidden"), None),
            "below a covered file": (self.home / "file/repo", "cannot be resolved (ENOTDIR)"),
            "absent": (self.root / "absent", None),
            "directory": (self.other, None),
        }
        if os.getuid():  # root enters every directory
            kinds["closed directory"] = closed / "repo", "cannot be resolved (EACCES)"
        return kinds

    def test_checkout_problems_name_the_setting_exactly_when_setup_is_refused(self):
        self.outside_hidden_roots()
        project = self.conf / "projects/q.json"
        for kind, (path, problem) in self.bad_checkouts().items():
            for group, key in (("repo", "path"), ("worktrees", "root")):
                with self.subTest(kind=kind, group=group):
                    put(project, json.dumps({group: {key: str(path)}}))
                    self.assertEqual(M.checkout_problems(), ([("q", group + "." + key, problem)] if problem else [], []))
                    for setup in (lambda: M.view(self.row, "per_call"), lambda: M.view(self.row, "process", PROCESS),
                                  lambda: M._probe_view("per_call", None), lambda: M._probe_view("process", None)):
                        if not problem:
                            setup()
                            continue
                        with self.assertRaises(M.Refused) as error:
                            setup()
                        self.assertEqual(str(error.exception), "cannot hide a registered checkout: it " + problem)

    def test_checkout_problems_name_the_open_run_whose_repository_stops_it(self):
        self.outside_hidden_roots()
        for kind, (path, problem) in self.bad_checkouts().items():
            row = self.row | {"repo": str(path)}
            with self.subTest(kind=kind):
                put(self.registry, json.dumps(row) + "\n")
                self.assertEqual(M.checkout_problems(), ([], [("qargi.abcdef", problem)] if problem else []))
                M._probe_view("per_call", None)  # the other runs are not affected
                if not problem:
                    M.view(row, "per_call")
                    continue
                with self.assertRaises(M.Refused) as error:
                    M.view(row, "per_call")
                self.assertEqual(str(error.exception), "cannot hide a registered checkout: it " + problem)
        row = self.row | {"repo": str(self.root / "site")}
        stamp = "2026-12-15T00:00:00Z"
        for ended in ({"closed": stamp}, {"cleaned": stamp}, {"tmpdir": str(self.root / "gone")}):
            with self.subTest(ended=ended):
                put(self.registry, json.dumps(row | ended) + "\n")
                self.assertEqual(M.checkout_problems(), ([], []))

    def test_checkout_problems_include_a_directory_below_the_private_proc(self):
        put(self.conf / "projects/q.json", json.dumps({"repo": {"path": "/proc/sys"}}))
        problem = "is a directory the sandbox cannot hide"
        self.assertEqual(M.checkout_problems(), ([("q", "repo.path", problem)], []))
        with self.assertRaisesRegex(M.Refused, "^cannot hide a registered checkout: it " + problem + "$"):
            M.view(self.row, "per_call")

    def test_checkout_problems_skip_a_run_repository_no_project_registers(self):
        # Setup adds the run's own repository to the masks, so a healthy directory outside the shared masks starts.
        self.outside_hidden_roots()
        repo = self.root / "earlier"
        repo.mkdir()
        row = self.row | {"repo": str(repo)}
        put(self.registry, json.dumps(row) + "\n")
        M.view(row, "per_call")
        self.assertEqual(M.checkout_problems(), ([], []))
        put(self.registry, json.dumps(self.row | {"repo": "/"}) + "\n")  # setup refuses the root, so the row stays
        with self.assertRaises(M.Refused):
            M.view(self.row | {"repo": "/"}, "per_call")
        self.assertEqual(M.checkout_problems(), ([], [("qargi.abcdef", "is a directory the sandbox cannot hide")]))

    def test_checkout_problems_name_an_answer_setup_refuses_before_any_mask(self):
        self.outside_hidden_roots()
        project = self.conf / "projects/q.json"
        (self.root / "to-root").symlink_to("/")
        for path, problem in (("relative", "is not an absolute path"), ("/", "is the filesystem root"), (str(self.root / "to-root"), "is the filesystem root")):
            for group, key in (("repo", "path"), ("worktrees", "root")):
                with self.subTest(path=path, group=group):
                    put(project, json.dumps({group: {key: path}}))
                    self.assertEqual(M.checkout_problems(), ([("q", group + "." + key, problem)], []))
                    with self.assertRaises(M.Refused) as error:  # the member's sentence has no project and no setting
                        M.view(self.row, "per_call")
                    self.assertNotRegex(str(error.exception), "repo|worktrees|/")
        put(project, json.dumps({"repo": {"path": "relative"}, "worktrees": {"root": "/"}}))
        self.assertEqual(M.checkout_problems(), ([("q", "repo.path", "is not an absolute path"), ("q", "worktrees.root", "is the filesystem root")], []))

    def test_a_refused_login_or_reserved_path_has_its_own_sentence(self):
        self.outside_hidden_roots()
        site = put(self.root / "site", "visible")
        for path, problem in ((site, "is not a directory"), (site / "below", "cannot be resolved (ENOTDIR)")):
            with self.subTest(path=path):
                with mock.patch.dict(os.environ, CODEX_HOME=str(path)), self.assertRaises(M.Refused) as error:
                    M.view(self.row, "per_call")
                self.assertEqual(str(error.exception), "cannot hide a shipped login: it " + problem)
                sibling = self.row | {"run": str(self.sibling), "tmpdir": str(path)}
                put(self.registry, json.dumps(self.row) + "\n" + json.dumps(sibling) + "\n")
                with self.assertRaises(M.Refused) as error:
                    M.view(self.row, "per_call")
                self.assertEqual(str(error.exception), "cannot hide a path reserved by another run: it " + problem)
                put(self.registry, json.dumps(self.row) + "\n")

    def test_final_check_covers_added_binds_and_limits_private_exceptions(self):
        source = str(put(self.home / ".codex-members/marker", "fixture"))
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            box = M.view(self.row, shape, modes)
            box.binds[source] = "rw"
            with contextlib.ExitStack() as locks:
                box.hold_directories(locks, refresh_source=source)
            for path in (self.repo, self.other, self.conf, self.state, self.project, self.sibling):
                box.binds[str(path)] = "rw"
                with self.subTest(shape=shape, path=path), contextlib.ExitStack() as locks, self.assertRaises(M.Refused):
                    box.hold_directories(locks, refresh_source=source)
                del box.binds[str(path)]

    def test_final_check_refuses_directory_in_place_of_private_file(self):
        box = M.view(self.row, "process", PROCESS)
        self.allow.unlink()
        self.allow.mkdir()
        with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "protected path"):
            box.hold_directories(locks)

    def test_final_check_tracks_parents_even_under_existing_masks(self):
        self.answers(binds=[str(self.tools)])
        boxes = [M.view(self.row, "per_call"), M.view(self.row, "process", PROCESS)]
        with self.registry.open("a") as stream:
            stream.write(json.dumps(dict(run=str(self.run_dir.parent / "new"), tmpdir=str(self.sibling))) + "\n")
        for box in boxes:
            with contextlib.ExitStack() as locks:
                box.hold_directories(locks)
        with self.registry.open("a") as stream:
            stream.write(json.dumps(dict(run=str(self.home / "gone"), tmpdir=str(self.other), cleaned="2026-01-02T00:00:00Z")))
        for box in boxes:
            with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "masks changed"):
                box.hold_directories(locks)
        with self.assertRaises(M.Refused):
            M.view(self.row, "per_call")

    def test_a_foreign_tmp_reserves_its_registered_name_too(self):
        """A member could retarget a link in its own TMP after the view was built."""
        self.outside_hidden_roots()
        link = self.tmp / "link"
        link.symlink_to(self.other)
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            for name in (link, link / "child"):
                box = M.view(self.row, shape, modes)
                foreign = dict(run=str(self.sibling), tmpdir=str(name))
                put(self.registry, json.dumps(self.row) + "\n" + json.dumps(foreign))
                with self.subTest(shape=shape, name=name), self.assertRaisesRegex(M.Refused, "protected path"):
                    M.view(self.row, shape, modes)
                with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "protected path"):
                    box.hold_directories(locks)
                put(self.registry, json.dumps(self.row))

    def test_a_foreign_tmp_under_a_linked_parent_stays_masked_and_launches(self):
        self.outside_hidden_roots()
        alias = self.root / "alias"
        alias.symlink_to(self.root / "external")
        tmp = self.root / "external/tmp"
        tmp.mkdir(parents=True)
        foreign = dict(run=str(self.sibling), tmpdir=str(alias / "tmp"))
        put(self.registry, json.dumps(self.row) + "\n" + json.dumps(foreign))
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            box = M.view(self.row, shape, modes)
            with self.subTest(shape=shape), contextlib.ExitStack() as locks:
                self.assertEqual({str(tmp), str(alias / "tmp")}, set(box.foreign_tmps))
                self.assertIn(str(tmp), M._expect(box)["tmpfs"])
                box.hold_directories(locks)

    def test_linked_foreign_run_outside_its_parent_stays_reserved(self):
        self.outside_hidden_roots()
        target = self.root / "external/run"
        target.mkdir(parents=True)
        self.sibling.rmdir()
        self.sibling.symlink_to(target)
        foreign = dict(run=str(self.sibling), tmpdir=str(self.passwd / "external"))
        put(self.registry, "\n".join(map(json.dumps, (self.row, foreign))))
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            self.answers()
            self.assertIn(str(target), M._expect(M.view(self.row, shape, modes))["tmpfs"])
            self.answers(binds=[str(target.parent)])
            with self.subTest(shape=shape), self.assertRaisesRegex(M.Refused, "protected path"):
                M.view(self.row, shape, modes)

    def test_scratch_parent_linked_to_root_fails_closed(self):
        alias = self.root / "broad"
        alias.symlink_to("/")
        old = dict(run=str(alias / "gone"), tmpdir=str(self.other), cleaned="2026-01-02T00:00:00Z")
        put(self.registry, "\n".join(map(json.dumps, (self.row, old))))
        with self.assertRaisesRegex(M.Refused, "registry"):
            M.allocation_exclusions(str(self.passwd), None)
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            with self.subTest(shape=shape), self.assertRaisesRegex(M.Refused, "registry"):
                M.view(self.row, shape, modes)

    def test_historical_parents_above_and_below_the_current_run(self):
        def old(parent):
            return dict(run=str(parent / "gone"), tmpdir=str(parent / "gone/tmp"), cleaned="2026-01-02T00:00:00Z")

        parent = self.root / "shared"
        parent.mkdir()
        self.run_dir.parent.rename(parent / "nested")
        row = self.row | {"run": str(parent / "nested" / self.run_dir.name)}
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            put(self.registry, "\n".join(map(json.dumps, (old(parent), row))))
            self.assertIn(row["run"], M.view(row, shape, modes).binds)
            for below in (self.tmp / "nested", Path(row["run"]) / "nested"):
                put(self.registry, "\n".join(map(json.dumps, (old(below), row))))
                with self.subTest(shape=shape, below=below), self.assertRaisesRegex(M.Refused, "protected path"):
                    M.view(row, shape, modes)

    def test_registered_repository_is_protected_without_a_project_entry(self):
        self.outside_hidden_roots()
        checkout = self.root / "unlisted"
        inside = checkout / "temporary"
        inside.mkdir(parents=True)
        row = self.row | {"repo": str(checkout)}
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            put(self.registry, json.dumps(row))
            self.assertIn(str(checkout), M._expect(M.view(row, shape, modes))["tmpfs"])
            for bad in (row | {"tmpdir": str(inside)}, row | {"repo": str(self.run_dir.parent)}):
                put(self.registry, json.dumps(bad))
                with self.subTest(shape=shape, bad=bad), self.assertRaisesRegex(M.Refused, "protected path"):
                    M.view(bad, shape, modes)

    def test_retargeted_scratch_parent_needs_a_new_view(self):
        self.outside_hidden_roots()
        alias, site = self.root / "alias", self.root / "visible"
        site.mkdir()
        old = dict(run=str(alias / "gone"), tmpdir=str(self.passwd / "gone"), cleaned="2026-01-02T00:00:00Z")
        put(self.registry, "\n".join(map(json.dumps, (self.row, old))))
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            alias.symlink_to(self.other)
            box = M.view(self.row, shape, modes)
            alias.unlink()
            alias.symlink_to(site)
            with self.subTest(shape=shape), contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "masks changed"):
                box.hold_directories(locks)
            alias.unlink()

    def test_ambiguous_registry_never_releases_reservations(self):
        boxes = [M.view(self.row, "per_call"), M.view(self.row, "process", PROCESS)]
        alias = self.sibling.with_name("qargi.OTH123")
        alias.symlink_to(self.sibling)
        first = dict(lifecycle=1, run=str(self.sibling), tmpdir=str(self.tools), closed="2026-01-01T00:00:00Z")
        second = dict(lifecycle=1, run=str(alias), tmpdir=str(self.other), cleaned="2026-01-02T00:00:00Z")
        elsewhere = second | {"run": str(self.root / self.sibling.name)}
        legacy = dict(run=str(alias), tmpdir=str(self.other), cleaned="2026-01-02T00:00:00Z")
        duplicate = json.dumps(first)[:-1] + ', "tmpdir": "/private-value"}'
        cases = [(duplicate,), (json.dumps(first)[:-1] + ', "answers":{"k":1,"k":2}}',)]
        for other in (second, elsewhere, legacy, legacy | {"run": elsewhere["run"]}, legacy | {"run": first["run"]}):
            pair = (json.dumps(first), json.dumps(other))
            cases.extend((pair, pair[::-1]))
        for name in ("qargi.short", "qargi.abcdefg", "qargi.a-bcde", "other"):
            claim = first | {"run": str(self.root / name)}
            cleanup = legacy | {"run": claim["run"]}
            pair = (json.dumps(claim), json.dumps(cleanup))
            cases.extend((pair[:1], pair, pair[::-1]))
        for lines in cases:
            with self.subTest(lines=lines):
                data = "\n".join((json.dumps(self.row), *lines))
                put(self.registry, data)
                with self.assertRaisesRegex(M.Refused, "registry"):
                    M.allocation_exclusions(str(self.passwd), None)
                for box in boxes:
                    with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "registry"):
                        box.hold_directories(locks)
                for shape, modes in (("per_call", None), ("process", PROCESS)):
                    with self.assertRaisesRegex(M.Refused, "registry") as error:
                        M.view(self.row, shape, modes)
                    self.assertNotIn(str(self.root), str(error.exception))
                    self.assertNotIn("private-value", str(error.exception))
                self.assertEqual(self.registry.read_text(), data)
        parent = self.root / "alias"
        parent.symlink_to(self.sibling.parent)
        for cleaned in ({}, {"cleaned": "2026-01-02T00:00:00Z"}):
            latest = first | {"run": str(parent / self.sibling.name)} | cleaned
            put(self.registry, "\n".join(map(json.dumps, (self.row, first, latest))))
            self.assertEqual(str(self.tools) in M.view(self.row, "per_call").foreign_tmps, not cleaned)

    def test_invalid_release_markers_fail_before_and_after_allocation_wait(self):
        shapes = (("per_call", None), ("process", PROCESS))
        boxes = [M.view(self.row, shape, modes) for shape, modes in shapes]
        foreign = dict(run=str(self.sibling), tmpdir=str(self.tools), closed="2026-01-01T00:00:00Z")
        for identity in ({}, {"lifecycle": 1}):
            row = foreign | identity
            for mark in (True, False, None, 0, 1, [], {"pending": True}, "", "false", "2025-02-29T00:00:00Z",
                         "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00Z "):
                bad = row | {"cleaned": mark}
                with self.subTest(identity=identity, mark=mark):
                    data = "\n".join(map(json.dumps, (self.row, bad)))
                    put(self.registry, data)
                    with self.assertRaisesRegex(M.Refused, "registry"):
                        M.allocation_exclusions(str(self.passwd), None)
                    for box, (shape, modes) in zip(boxes, shapes):
                        with self.assertRaisesRegex(M.Refused, "registry"):
                            M.view(self.row, shape, modes)
                        with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "registry"):
                            box.hold_directories(locks)
                    self.assertEqual(self.registry.read_text(), data)
            for invalid in (row | {"closed": False}, row | {"cleaned": True}, row | {"tmpdir": "relative"}):
                put(self.registry, "\n".join(map(json.dumps, (self.row, invalid, row))))
                with self.assertRaisesRegex(M.Refused, "registry"):
                    M._probe_view("process", PROCESS)

    def test_writer_exception_does_not_cover_engine_drift(self):
        runner = M.local_run
        plan = dict(sandbox=PROCESS, project="p", env={"TMPDIR": str(self.tmp)}, runtime="codex", **{"class": "write"})
        accepted = {"by": "owner", "at": "then", "reason": "fixture"}
        with (mock.patch.object(runner.P, "sandbox_acceptance", return_value=accepted),
              mock.patch.object(runner.A.Store, "authority", return_value=self.row),
              mock.patch.object(M, "_helper", side_effect=M.Refused("unknown gate helper id check")),
              contextlib.redirect_stdout(io.StringIO()) as out):
            with self.assertRaisesRegex(runner.Stop, "member-sandbox-off") as err:
                runner.prepare_sandbox(plan, str(self.run_dir))
        self.assertNotIn("SANDBOX=", out.getvalue())
        self.assertNotIn("weak_row", plan)
        self.assertNotIn(str(self.root), str(err.exception))

    def test_writer_exception_requires_safe_reservations(self):
        runner = M.local_run
        plan = dict(runtime="fixture", project="p", env={"TMPDIR": str(self.tmp)}) | {"class": "write"}
        valid = self.registry.read_text()
        with (mock.patch.object(runner.A, "Store") as store,
              mock.patch.object(runner.P, "sandbox_acceptance", return_value=dict(by="owner", at="then")) as accepted,
              mock.patch.object(M, "_launch", side_effect=M.Refused("host unavailable")),
              mock.patch.object(subprocess, "Popen") as start):
            store.return_value.authority.return_value = self.row
            for modes in (None, PROCESS):
                plan["sandbox"] = modes
                for extra in ("broken", json.dumps(dict(run=str(self.tmp / "nested"), tmpdir=str(self.other))),
                              json.dumps(dict(run=str(self.sibling), tmpdir=str(self.clone), closed="2026-01-01T00:00:00Z")), ""):
                    put(self.registry, valid + extra)
                    if not extra:
                        put(self.conf / "projects/q.json", json.dumps({"worktrees": {"root": str(self.run_dir.parent)}}))
                    with self.subTest(modes=modes, extra=extra), self.assertRaisesRegex(runner.Stop, "member-sandbox-off") as err:
                        runner.prepare_sandbox(plan, self.row["run"])
                    self.assertNotIn(str(self.root), str(err.exception))
                    accepted.assert_not_called()
                put(self.conf / "projects/q.json", "{}")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertIsNone(runner.prepare_sandbox(plan, self.row["run"]))
            self.assertIn("SANDBOX=weak", out.getvalue())
            start.assert_not_called()

    def test_accepted_writer_rechecks_after_wait_before_each_start(self):
        runner = M.local_run
        self.prepared_tmp()
        client = put(self.tools / "client", "inert")
        valid = self.registry.read_text()
        project = self.conf / "projects/q.json"
        foreign = dict(run=str(self.sibling), tmpdir=str(self.tmp / "reserved"))
        with (mock.patch.object(runner.P, "sandbox_acceptance", return_value=dict(by="owner", at="then")),
              mock.patch.object(M, "_launch", side_effect=M.Refused("host unavailable")),
              mock.patch.object(subprocess, "Popen") as start, mock.patch.object(runner.PE, "query_version") as version,
              contextlib.redirect_stdout(io.StringIO()), contextlib.ExitStack() as locks):
            for modes in (None, PROCESS):
                plan = dict(runtime="fixture", project="p", sandbox=modes, env={"TMPDIR": str(self.tmp)},
                            cwd=str(self.clone), exe=str(client), version_argv=["--version"], bind_locks=locks)
                plan["class"] = "write"
                plan["box_row"] = runner.prepare_sandbox(plan, self.row["run"])
                self.assertIsNone(plan["box_row"])
                for extra, site in ((foreign, {}), (foreign | {"cleaned": "false"}, {}),
                                    (self.row | {"closed": "2026-01-01T00:00:00Z"}, {}),
                                    (self.row | {"tmpdir": str(self.passwd)}, {}),
                                    (None, {"repo": {"path": str(self.tmp)}}),
                                    (None, {"worktrees": {"root": str(self.run_dir.parent)}})):
                    put(self.registry, valid + (json.dumps(extra) if extra else ""))
                    put(project, json.dumps(site))
                    for action in ("version", "refresh", "dispatch"):
                        with (self.subTest(modes=modes, extra=extra, site=site, action=action),
                              self.assertRaisesRegex(runner.Stop, "member-sandbox-off") as error):
                            if action == "version":
                                runner.client_record(plan)
                            else:
                                refresh = (str(self.tmp), {}, str(client)) if action == "refresh" else None
                                runner.start_runtime(plan, ["fixture"], stdin=None, stdout=None, stderr=None, refresh=refresh)
                        self.assertNotIn(str(self.root), str(error.exception))
                put(self.registry, valid)
                put(project, "{}")
            start.assert_not_called()
            version.assert_not_called()

    def launch_fixture(self):
        runner = M.local_run
        self.store = self.prepared_tmp()
        self.client = put(self.tools / "client", "\x7fELF")
        self.client.chmod(0o755)
        self.start = self.enterContext(mock.patch.object(subprocess, "Popen"))
        self.version = self.enterContext(mock.patch.object(runner.PE, "query_version", return_value=(0, "fixture")))
        self.accept = self.enterContext(mock.patch.object(runner.P, "sandbox_acceptance", return_value=dict(by="owner", at="then")))
        self.probe = self.enterContext(mock.patch.object(M, "_launch", return_value=0))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def launch_plan(self, modes, strong=False):
        self.probe.side_effect = None if strong else M.Refused("host unavailable")
        plan = dict(runtime="fixture", project="p", sandbox=modes, env={"TMPDIR": str(self.tmp)},
                    cwd=str(self.clone), exe=str(self.client), version_argv=["--version"], home=None,
                    env_pass=[], bind_locks=self.enterContext(contextlib.ExitStack()))
        plan["class"] = "write"
        plan["box_row"] = M.local_run.prepare_sandbox(plan, self.row["run"])
        self.assertEqual(plan["box_row"], self.row if strong else None)
        return plan

    def refuses_clients(self, plan, reason):
        runner = M.local_run
        for action in ("version", "refresh", "dispatch"):
            with self.subTest(action=action), self.assertRaisesRegex(runner.Stop, "member-sandbox-off.*" + reason):
                if action == "version":
                    runner.client_record(plan)
                else:
                    refresh = (str(self.tmp / "work"), {}, str(self.client)) if action == "refresh" else None
                    runner.start_runtime(plan, ["fixture"], stdin=None, stdout=None, stderr=None, refresh=refresh)
        self.start.assert_not_called()
        self.version.assert_not_called()

    def test_launch_rechecks_store_generation_directory_and_lock_after_wait(self):
        self.launch_fixture()
        token = self.tmp / M.local_run.A.TMP_TOKEN
        evidence = Path(self.store.path) / "work.json"
        original = evidence.read_text()
        for modes, strong in ((None, False), (PROCESS, False), (PROCESS, True)):
            plan = self.launch_plan(modes, strong)
            with self.subTest(modes=modes, strong=strong):
                old = self.tmp.rename(self.root / "old")
                self.tmp.mkdir(mode=0o700)
                put(token, (old / token.name).read_text()).chmod(0o600)
                self.refuses_clients(plan, "TMP ownership")
                token.unlink()
                self.tmp.rmdir()
                old.rename(self.tmp)
                saved = token.read_text()
                token.unlink()
                self.refuses_clients(plan, "TMP ownership")
                put(token, saved).chmod(0o600)
                work = json.loads(original)
                del work["tmp"]["generation"]
                put(evidence, json.dumps(work))
                self.refuses_clients(plan, "TMP ownership")
                put(evidence, original)
                fcntl.flock(7, fcntl.LOCK_UN)
                self.refuses_clients(plan, "TMP ownership")
                fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
                M.local_run.check_launch_tmp(plan, self.row)

    def test_writer_withdrawal_before_attempt_and_each_client(self):
        self.launch_fixture()
        runner = M.local_run
        for modes in (None, PROCESS):
            plan = self.launch_plan(modes)
            self.accept.return_value = None
            self.refuses_clients(plan, "no longer authorized")
            self.accept.return_value = dict(by="owner", at="then")
            plan["home"] = dict(wait=1, links=[], path=str(self.run_dir / "home/fixture"), env="FIXTURE_HOME")

            def withdraw(*args):
                self.accept.return_value = None
                return []

            with (mock.patch.object(runner, "take_lock", side_effect=withdraw) as lane,
                  mock.patch.object(runner, "lane_clear"), mock.patch.object(runner, "run_owned_lane") as attempt,
                  self.assertRaisesRegex(runner.Stop, "no longer authorized")):
                runner.run_with_bind_locks(plan, self.row["run"], None, runner.Signals())
            lane.assert_called_once()
            attempt.assert_not_called()
            self.start.assert_not_called()
            self.version.assert_not_called()
            self.accept.return_value = dict(by="owner", at="then")

    def test_accepted_version_query_does_not_authorize_dispatch(self):
        self.launch_fixture()
        runner = M.local_run
        for modes in (None, PROCESS):
            plan = self.launch_plan(modes)
            self.assertEqual(runner.client_record(plan)["version"], "fixture")
            self.version.assert_called_once()
            self.version.reset_mock()
            self.accept.return_value = None
            with self.assertRaisesRegex(runner.Stop, "no longer authorized"):
                runner.start_runtime(plan, ["fixture"], stdin=None, stdout=None, stderr=None)
            self.start.assert_not_called()
            self.accept.return_value = dict(by="owner", at="then")

    def test_version_and_dispatch_each_check_after_allocation_wait(self):
        self.launch_fixture()
        runner = M.local_run
        hold = M.View.hold_directories
        token = self.tmp / runner.A.TMP_TOKEN
        saved = token.read_text()

        def lose_token(box, *args, **kwargs):
            hold(box, *args, **kwargs)
            token.unlink()

        for modes, strong in ((None, False), (PROCESS, False), (PROCESS, True)):
            plan = self.launch_plan(modes, strong)
            for action in ("version", "dispatch"):
                with (self.subTest(action=action, modes=modes, strong=strong),
                      mock.patch.object(M.View, "hold_directories", lose_token),
                      self.assertRaisesRegex(runner.Stop, "TMP ownership")):
                    if action == "version":
                        runner.client_record(plan)
                    else:
                        runner.start_runtime(plan, ["fixture"], stdin=None, stdout=None, stderr=None)
                self.assertFalse(token.exists())
                put(token, saved).chmod(0o600)
        self.start.assert_not_called()
        self.version.assert_not_called()

    def test_command_authority_after_helper_setup_and_allocation(self):
        self.launch_fixture()
        runner = M.local_run
        authority = runner.A.Store.authority
        argv = M.argv

        def wait(store, active=False):
            row = authority(store, active)
            self.assertTrue(active)
            if ready:
                self.run_dir.rename(self.root / "old")
                self.run_dir.mkdir(mode=0o700)
            return row

        def setup(*args, **kwargs):
            nonlocal ready
            result = argv(*args, **kwargs)
            ready = True
            return result

        for strong in (False, True):
            plan = self.launch_plan(PROCESS, strong)
            ready = not strong
            with (self.subTest(strong=strong), mock.patch.object(runner.A.Store, "authority", wait),
                  mock.patch.object(M, "argv", setup), self.assertRaisesRegex(runner.Stop, "TMP ownership")):
                runner.start_runtime(plan, ["fixture"], stdin=None, stdout=None, stderr=None)
            self.run_dir.rmdir()
            (self.root / "old").rename(self.run_dir)
        self.start.assert_not_called()

    def test_final_command_registration_before_client_entry(self):
        self.row.update(ability="build", profile="worker", verified="2026-01-01T00:00:00Z")
        self.launch_fixture()
        runner = M.local_run
        hold = M.View.hold_directories
        registry = runner.A.Store.registry
        self.start.return_value.communicate.return_value = (b"fixture", None)
        self.enterContext(mock.patch.object(runner, "runtime_exit", return_value=0))

        def allocate(box, *args, **kwargs):
            nonlocal ready
            hold(box, *args, **kwargs)
            ready = True

        def read(store):
            nonlocal final_reads
            if ready:
                final_reads += 1
                put(self.registry, json.dumps(late))
            return registry(store)

        def start():
            if action == "version":
                self.assertEqual(runner.client_record(plan)["version"], "fixture")
            else:
                _, reader = runner.start_runtime(plan, ["fixture"], stdin=None, stdout=None, stderr=None)
                if reader is not None:
                    os.close(reader)

        changes = [self.row | update for update in (
            {"closed": False}, {"closed": None}, {"cleaned": False}, {"cleaned": None},
            {"command_request": True}, {"command_request": 1.0}, {"lifecycle": True},
            {"ability": "review"}, {"profile": "other"}, {"runtime": None}, {"in_session_runtime": None},
        )]
        changes.extend({k: v for k, v in self.row.items() if k != key}
                       for key in ("ability", "profile", "command_request"))
        cleared = self.row.copy()
        del cleared["verified"]
        for strong in (False, True):
            plan = self.launch_plan(PROCESS, strong)
            for action in ("version", "dispatch"):
                for late in [*changes, cleared]:
                    ready, final_reads = False, 0
                    with (self.subTest(strong=strong, action=action, late=late),
                          mock.patch.object(M.View, "hold_directories", allocate),
                          mock.patch.object(runner.A.Store, "registry", read)):
                        if late is cleared:
                            start()
                            client = self.version if action == "version" and not strong else self.start
                            client.assert_called_once()
                        else:
                            with self.assertRaisesRegex(runner.Stop, "member-sandbox-off.*TMP ownership"):
                                start()
                            self.start.assert_not_called()
                            self.version.assert_not_called()
                        self.assertEqual(final_reads, 1)
                    self.start.reset_mock()
                    self.version.reset_mock()
                    put(self.registry, json.dumps(self.row))

    def test_pinned_files_after_each_allocation_wait(self):
        self.launch_fixture()
        runner = M.local_run
        script = put(self.tools / "scripts/script", "inert")
        files = [self.client, script]
        relative = put(self.tools / "bin/client", "\x7fELF")
        relative.chmod(0o755)
        with (mock.patch.object(runner.P, "PROVIDERS", str(self.home)),
              mock.patch.object(runner.P, "origin", return_value="shipped")):
            definition, _ = runner.command_plan("tools", "bin/client", self.row["run"], [], "p")
        self.assertIsNone(definition["launch"])
        self.assertEqual(runner.launch_argv(definition, ["arg"]), [str(relative), "arg"])
        self.assertIsNone(runner.client_record(definition))
        source = put(self.home / ".codex-members/marker", "fixture")
        work = self.tmp / "refresh/work"
        work.mkdir(parents=True)
        hold = M.View.hold_directories
        self.start.return_value.communicate.return_value = (b"fixture", None)
        self.enterContext(mock.patch.object(runner, "runtime_exit", return_value=0))

        def start():
            if action == "version":
                self.assertEqual(runner.client_record(plan)["version"], "fixture")
            else:
                refresh = (str(work), {}, str(source)) if action == "refresh" else None
                _, reader = runner.start_runtime(plan, runner.launch_argv(plan, []), stdin=None,
                                                 stdout=None, stderr=None, refresh=refresh)
                if reader is not None:
                    os.close(reader)

        def replace(box, *args, **kwargs):
            hold(box, *args, **kwargs)
            target.rename(original)
            if link:
                target.symlink_to(original)
                self.assertTrue(target.samefile(original))
            else:
                put(target, "changed").chmod(0o755)

        original = self.tools / "original"
        pinned = dict(source="answer", prefix=[str(script)], chain=[], passed=[], notes=[],
                      files=list(map(str, files)), ident={str(p): runner.file_ident(p.stat()) for p in files})
        for modes, strong in ((None, False), (PROCESS, False), (PROCESS, True)):
            base = self.launch_plan(modes, strong)
            for command, changes in ((dict(launch=pinned, prefix=pinned["prefix"]),
                                      [(self.client, False), (script, False), (script, True), (script.parent, True)]),
                                     (definition, [(relative, False)])):
                plan = base | command
                for action in ("version", "dispatch", "refresh"):
                    for target, link in changes:
                        with (self.subTest(modes=modes, strong=strong, action=action, target=target, link=link),
                              mock.patch.object(M.View, "hold_directories", replace),
                              self.assertRaisesRegex(runner.Stop, "member-sandbox-off.*runtime program changed")):
                            start()
                        self.start.assert_not_called()
                        self.version.assert_not_called()
                        target.unlink()
                        original.rename(target)
                    start()
                    client = self.version if action == "version" and not strong else self.start
                    client.assert_called_once()
                    client.reset_mock()

    def test_missing_definition_executable_at_identity_capture_is_a_refusal(self):
        runner = M.local_run
        missing = str(self.tools / "gone")
        with (mock.patch.object(runner, "find_command", return_value=(missing, "shipped", [], None)),
              self.assertRaisesRegex(runner.Stop, "changed while it was resolved") as refusal):
            runner.command_plan("fixture", "bin/client", self.row["run"], [], "p")
        self.assertEqual(refusal.exception.code, 1)

    def test_standalone_refresh_needs_no_member_allocation(self):
        runner = M.local_run
        plan = dict(box_row=None, exe=str(put(self.tools / "client", "inert")))
        with mock.patch.object(subprocess, "Popen") as start:
            runner.start_runtime(plan, [plan["exe"]], stdin=None, stdout=None, stderr=None,
                                 refresh=(str(self.tmp), {}, None))
            start.assert_called_once()

    def test_prepared_per_call_after_allocation_wait(self):
        import member_box

        self.prepared_tmp()
        fcntl.flock(7, fcntl.LOCK_UN)  # Per-call dispatch holds no command lifecycle lock.
        del self.row["command_request"]
        self.row["in_session_runtime"] = "fixture"
        self.row["answers"] = {"limit": 1}
        put(self.registry, json.dumps(self.row))
        token = self.tmp / M.local_run.A.TMP_TOKEN
        saved = token.read_text()
        report = ['{"phase":"contained"}', '{"phase":"done","exit":23,"left":false}']
        launch = self.enterContext(mock.patch.object(M.gate, "launch", return_value=(report, 0, "", None)))
        hold = M.View.hold_directories

        def wait(box, stack):
            hold(box, stack)
            if change == "replace":
                self.tmp.rename(self.root / "old")
                self.tmp.mkdir(mode=0o700)
                put(token, saved).chmod(0o600)
            elif change == "token":
                token.unlink()
            elif change == "close":
                put(self.registry, json.dumps(self.row | {"closed": "2026-01-01T00:00:00Z"}))
            elif change == "runtime":
                put(self.registry, json.dumps(self.row | {"in_session_runtime": "other"}))

        store_type = M.local_run.A.Store
        authority = store_type.authority

        def registry_wait(store, active=False):
            if change == "typed answer":
                put(self.registry, json.dumps(self.row | {"answers": {"limit": True}}))
            row = authority(store, active)
            self.assertTrue(active)
            if change == "late token":
                token.unlink()
            elif change == "external TMP":
                self.run_dir.rename(self.root / "old")
                self.run_dir.mkdir(mode=0o700)
            return row

        for change in ("replace", "token", "close", "runtime", "late token", "external TMP", "typed answer", None):
            row = member_box.open_run(str(self.run_dir))
            with (self.subTest(change=change), mock.patch.object(M.View, "hold_directories", wait),
                  mock.patch.object(store_type, "authority", registry_wait),
                  mock.patch.object(store_type, "registry", autospec=True, side_effect=store_type.registry) as read,
                  contextlib.redirect_stderr(io.StringIO()) as err):
                status = M.run(row, "inert")
                if change:
                    self.assertEqual(status, 125)
                    self.assertIn("prepared run", err.getvalue())
                    self.assertNotIn(str(self.root), err.getvalue())
                    launch.assert_not_called()
                else:
                    self.assertEqual(status, 23, err.getvalue())
                    launch.assert_called_once()
                    read.assert_called_once()  # active authority is the final shared lock
            if change == "replace":
                token.unlink()
                self.tmp.rmdir()
                (self.root / "old").rename(self.tmp)
            if change == "external TMP":
                self.run_dir.rmdir()
                (self.root / "old").rename(self.run_dir)
            if change in ("token", "late token"):
                put(token, saved).chmod(0o600)
            put(self.registry, json.dumps(self.row))

    def test_changed_current_tmp_refused_at_launch(self):
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            box = M.view(self.row, shape, modes)
            put(self.registry, json.dumps(self.row | {"tmpdir": str(self.passwd)}))
            with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "registry"):
                box.hold_directories(locks)
            put(self.registry, json.dumps(self.row))

    def test_stale_view_missing_a_scratch_mask_must_be_rebuilt(self):
        self.outside_hidden_roots()
        box = M.view(self.row, "per_call")
        later = self.root / "later/qargi.Abc123"
        later.mkdir(parents=True)
        with self.registry.open("a") as stream:
            stream.write(json.dumps(dict(run=str(later), tmpdir=str(self.passwd / "external"))) + "\n")
        with contextlib.ExitStack() as locks, self.assertRaisesRegex(M.Refused, "masks changed"):
            box.hold_directories(locks)
        with contextlib.ExitStack() as locks:
            M.view(self.row, "per_call").hold_directories(locks)

    def test_foreign_tmp_masks_follow_latest_resolved_run_until_cleanup(self):
        self.outside_hidden_roots()
        foreign = put(self.root / "external/foreign/marker", "fixture").parent
        sibling = put(foreign.parent / "public/marker", "fixture")
        alias = self.root / "alias"
        alias.symlink_to(self.sibling.parent)
        row = dict(run=str(self.sibling), tmpdir=str(foreign), command_request=1)
        self.sibling.rmdir()
        for change in ({}, {"closed": "2025-01-01T00:00:00Z"},
                       {"run": str(alias / self.sibling.name), "cleaned": "2025-01-02T00:00:00Z"}):
            row.update(change)
            with self.registry.open("a") as stream:
                stream.write(json.dumps(row) + "\n")
            for shape, modes in (("per_call", None), ("process", PROCESS)):
                with self.subTest(shape=shape, change=change):
                    box = M.view(self.row, shape, modes)
                    masks = M._expect(box)["tmpfs"]
                    self.assertEqual(str(foreign) in masks, not row.get("cleaned"))
                    self.assertFalse(any(M.paths_doc.below(str(sibling), mask) for mask in masks))
                    self.assertEqual(box.binds[str(self.tmp)], "rw")
                    if not row.get("cleaned"):
                        box.binds[str(foreign.parent)] = "ro"
                        with self.assertRaises(M.Refused):
                            M.argv(box, 5, 6, range(len(box.data)))

    def test_foreign_tmp_blocks_overlapping_binds_but_not_sibling_access(self):
        for tmp in (self.tmp, self.tmp / "foreign", self.clone / "foreign", self.tools / "foreign"):
            tmp.mkdir(exist_ok=True)
            with self.registry.open("a") as stream:
                stream.write(json.dumps(dict(run=str(self.sibling), tmpdir=str(tmp))) + "\n")
            self.answers(binds=[str(self.tools)])
            for shape, modes in (("per_call", None), ("process", PROCESS)):
                with self.subTest(shape=shape, tmp=tmp), self.assertRaisesRegex(M.Refused, "protected path"):
                    M.view(self.row, shape, modes)
            self.assertFalse(M.visible(tmp, self.row))
            self.assertTrue(M.visible(self.clone / "public", self.row))

    def test_absent_pre_tmp_runs_only_hide_their_parents(self):
        self.outside_hidden_roots()
        parent = self.root / "history"
        parent.mkdir()
        row = dict(slug="sample", ability="build", base="develop", started="2025-01-01T00:00:00Z")
        cleaned = {"cleaned": "2025-01-02T00:00:00Z", "lead": None, "profile": ""}
        timings = {"clean_timings": "checks=1.234s removal=0.002s prune=0.000s"}
        rows = [dict(row, run=str(parent / str(i)), **extra)
                for i, extra in enumerate(({}, {"lead": None}, {"lead": "local", "profile": ""}, cleaned, cleaned | timings))]
        data = json.dumps(self.row) + "\n" + "\n".join(map(json.dumps, rows))
        put(self.registry, data)
        self.assertEqual(M.paths_doc.sandbox_run_paths(self.row["run"]), ([str(self.run_dir.parent), str(parent)], []))
        for record in rows:
            with self.assertRaises(ValueError):
                M.paths_doc.sandbox_run_paths(record["run"])
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            probe = M._probe_view(shape, modes)
            box = M.view(self.row, shape, modes)
            for view in (probe, box):
                self.assertIn(str(parent), M._expect(view)["tmpfs"])
                self.assertIn(str(parent), view.no_bind)
                self.assertFalse(any(M.paths_doc.below(p, str(parent)) for p in view.binds))
            self.assertEqual(json.loads(box.data[str(self.registry)]), self.row)
        self.assertEqual(self.registry.read_text(), data)
        self.answers(binds=[str(parent)])
        with self.assertRaises(M.Refused):
            M.view(self.row, "per_call")

    def test_cleaned_lifecycle_tmp_with_trailing_slash(self):
        self.outside_hidden_roots()
        parent = self.root / "history"
        parent.mkdir()
        run, tmp = parent / "qargi.Abc123", parent / "qargi-run.Def456"
        row = dict(lifecycle=1, run=str(run), slug="lk-slash", ability="build", profile="", lead=None,
                   base="main", started="2025-01-01T00:00:00Z", cleaned="2025-01-02T00:00:00Z",
                   repo=str(self.repo), project="", answers={}, tmpdir=str(tmp) + "/",
                   clean_timings="checks=0.100s removal=0.020s prune=0.001s") | {"class": "write"}

        def register(record):
            data = json.dumps(self.row) + "\n" + json.dumps(record) + "\n"
            put(self.registry, data)
            return data

        def invalid(record):
            register(record)
            with self.subTest(record=record), self.assertRaises(ValueError):
                M.paths_doc.sandbox_run_roots(self.row["run"])

        parents = [str(self.run_dir.parent), str(parent)]
        # the keys prepare writes besides (repo_profile, the repository profile of the task block, and effort) are admitted, so a cleaned run is still known
        for name, fields in ((str(tmp) + "/", {}), (str(tmp) + "//", {"command_request": 1}),
                             (str(run / "tmp") + "/", {"in_session_runtime": "fixture"}),
                             (str(tmp) + "/", {"repo_profile": {"file": "Widget.md", "sha256": "0" * 64}, "effort": "high"}),
                             (str(tmp) + "/", {"done": "make test", "scope": ["src"], "task_block": True,
                                               "applied_tip": {"branch": "agent/sample", "base": "0" * 40, "tip": "1" * 40}})):
            with self.subTest(tmpdir=name):
                data = register(row | {"tmpdir": name} | fields)
                self.assertEqual(M.paths_doc.sandbox_run_roots(), (parents, [self.row["run"]], [str(self.tmp)]))
                self.assertEqual(M.paths_doc.sandbox_run_roots(self.row["run"]), (parents, [], []))
                with self.assertRaisesRegex(ValueError, "invalid registered TMP"):
                    M.paths_doc.sandbox_run_roots(str(run))
                M.allocation_exclusions(str(self.passwd), None)
                for shape, modes in (("process", PROCESS), ("per_call", None)):
                    box = M.view(self.row, shape, modes)
                    self.assertIn(str(parent), M._expect(box)["tmpfs"])
                    self.assertFalse(any(M.paths_doc.below(p, str(parent)) for p in box.binds))
                    self.assertEqual(json.loads(box.data[str(self.registry)]), self.row)
                self.assertEqual(self.registry.read_text(), data)

        for key in ("lifecycle", "cleaned", "started", "repo", "class"):
            invalid({k: v for k, v in row.items() if k != key})
        for change in ({"lifecycle": True}, {"lifecycle": 2}, {"cleaned": True}, {"clean_timings": "bad"},
                       {"cleaned": "2025-02-30T00:00:00Z"}, {"run": str(run) + "/"}, {"run": str(parent / "other")}):
            invalid(row | change)
        for bad in ("/", "//", str(tmp)[1:] + "/", "/" + str(tmp) + "/", str(tmp) + "/./",
                    f"{parent}/../{tmp.name}/", f"{parent}//{tmp.name}/", str(parent / "other") + "/",
                    str(parent / "qargi.XYZ789/tmp") + "/"):
            invalid(row | {"tmpdir": bad})
        for path in (run, tmp):
            path.mkdir()
            invalid(row)
            path.rmdir()
            path.symlink_to(self.root / "missing")
            invalid(row)
            path.unlink()
        alias = self.root / "alias"
        alias.symlink_to(parent)
        invalid(row | {"tmpdir": str(alias / tmp.name) + "/"})
        invalid(row | {"run": str(alias / run.name)})
        alias.unlink()
        alias.symlink_to(self.root / "missing")
        invalid(row | {"tmpdir": str(alias / tmp.name) + "/"})

    def test_cleaned_external_tmp_with_interior_dots(self):
        # Prepare passed the external parent to mktemp verbatim. Clean
        # added a timestamp in place.
        run = self.root / "history/qargi.abc123"
        tmp = self.root / "external/qargi-run.DEF456"
        for path in (run, tmp):
            path.mkdir(parents=True)
        row = dict(run=str(run), slug="sample", ability="build", profile="", base="develop",
                   started="2025-01-01T00:00:00Z", lead=None, repo=str(self.repo),
                   tmpdir=f"{tmp.parent}/.//{tmp.name}")

        def register(record):
            put(self.registry, json.dumps(self.row) + "\n" + json.dumps(record))

        def invalid(record):
            register(record)
            with self.assertRaisesRegex(ValueError, "invalid registered TMP"):
                M.paths_doc.sandbox_run_roots(self.row["run"])

        invalid(row)
        cleaned = row | {"cleaned": "2025-01-02T00:00:00Z"}
        invalid(cleaned)
        run.rmdir()
        invalid(cleaned)
        tmp.rmdir()
        for path in (run, tmp):
            path.symlink_to(self.root / "missing")
            invalid(cleaned)
            path.unlink()
        register(cleaned)
        parents, runs, tmps = M.paths_doc.sandbox_run_roots(self.row["run"])
        self.assertIn(str(run.parent), parents)
        self.assertEqual((runs, tmps), ([], []))
        M.view(self.row, "process", PROCESS)
        M.allocation_exclusions(str(self.passwd), None)
        remote = cleaned | {"url": "fixture", "cred": "fixture", "verified": row["started"]}
        del remote["repo"]
        register(remote)
        self.assertEqual(M.paths_doc.sandbox_run_roots(self.row["run"]), (parents, [], []))
        # Successive prepare writers recorded TMP first, then source,
        # project with answers, and finally class. No snapshot grants a bind.
        first = cleaned.copy()
        del first["repo"]
        snapshot = cleaned | {"project": "p", "answers": {"repo": {"long_lived": ["develop"]}}}
        classified = snapshot | {"class": "write"}
        widened = classified | {"scope_widened": [{"at": row["started"], "by": "lead", "user": "fixture",
                                                   "old": ["a"], "added": ["b"], "new": ["a", "b"], "why": "test"}]}
        closed = classified | {"verified": row["started"], "closed": row["started"], "closed_by": "applied-by-am",
                               "verify_timings": "checks=0.001s registry=0.020s snapshot=0.200s compare=0.003s save=0.007s",
                               "clean_timings": "checks=1.234s removal=0.002s prune=0.000s"}
        for record in (first, first | {"url": "fixture"}, snapshot, classified, widened, closed,
                       remote | {"project": "", "answers": {}, "class": "read-only"}):
            with self.subTest(record=record):
                scratch = f"{run.parent}/.//{run.name}"
                for name in (str(tmp), row["tmpdir"], f"{scratch}/tmp"):
                    with self.subTest(tmpdir=name):
                        register(record | {"run": scratch, "tmpdir": name})
                        self.assertEqual(M.paths_doc.sandbox_run_roots(self.row["run"]), (parents, [], []))
                        with self.assertRaises(ValueError):
                            M.paths_doc.sandbox_run_roots(str(run))
                register(record)
                data = self.registry.read_bytes()
                self.assertEqual(M.paths_doc.sandbox_run_roots(self.row["run"]), (parents, [], []))
                for shape, modes in (("per_call", None), ("process", PROCESS)):
                    box = M.view(self.row, shape, modes)
                    self.assertIn(str(run.parent), box.no_bind)
                    self.assertEqual(json.loads(box.data[str(self.registry)]), self.row)
                self.assertEqual(self.registry.read_bytes(), data)
        with self.assertRaises(ValueError):
            M.paths_doc.sandbox_run_roots(str(run))
        for change in ({"lifecycle": 1}, {"lifecycle": None}, {"command_request": 1}, {"runtime": "codex"},
                       {"in_session_runtime": "fixture"}, {"started": None}, {"verified": True}, {"closed": False},
                       {"closed_by": "applied-by-am"}, {"verify_timings": "invalid"}, {"scope_widened": [{}]}, {"answers": []},
                       {"project": None}, {"class": "coordinator"}, {"cleaned": "2025-02-30T00:00:00Z"}):
            with self.subTest(change=change):
                invalid(classified | change)
        for key in ("project", "answers", "repo", "cleaned", "started"):
            invalid({k: v for k, v in classified.items() if k != key})
        invalid(row)
        for change in ({"lifecycle": None}, {"command_request": 1}, {"cleaned": True},
                       {"cleaned": "2025-02-30T00:00:00Z"}, {"clean_timings": "invalid"},
                       {"repo": None}, {"url": "fixture"}, {"run": str(run.parent / "other")}):
            invalid(cleaned | change)
        for bad in ("/" + row["tmpdir"], row["tmpdir"][1:], row["tmpdir"] + "/", row["tmpdir"] + "/.",
                    f"{tmp.parent}/../{tmp.name}", f"{tmp.parent}/./other", f"{tmp.parent}/\0/{tmp.name}"):
            invalid(cleaned | {"tmpdir": bad})

    def test_cleaned_scratch_and_tmp_spellings_only_mask_the_parent(self):
        self.outside_hidden_roots()
        parent = self.root / "history"
        parent.mkdir()
        run, tmp = parent / "qargi.Abc123", parent / "qargi-run.Def456"
        row = dict(slug="sample", ability="build", profile="", lead=None, base="develop",
                   started="2025-01-01T00:00:00Z", cleaned="2025-01-02T00:00:00Z")
        parents = [str(self.run_dir.parent), str(parent)]
        for sep in ("/", "/./", "//"):
            scratch = f"{parent}{sep}{run.name}"
            for other in ("/", "/./", "//"):
                for name in (f"{parent}{other}{tmp.name}", f"{parent}{other}{run.name}/tmp"):
                    with self.subTest(run=scratch, tmpdir=name):
                        record = row | {"run": scratch, "tmpdir": name}
                        data = json.dumps(self.row) + "\n" + json.dumps(record)
                        put(self.registry, data)
                        self.assertEqual(M.paths_doc.sandbox_run_roots(self.row["run"]), (parents, [], []))
                        self.assertEqual(M.paths_doc.sandbox_run_roots(), (parents, [self.row["run"]], [str(self.tmp)]))
                        self.assertEqual(self.registry.read_text(), data)

        record = row | {"run": f"{parent}/./{run.name}", "tmpdir": f"{parent}//{tmp.name}"}
        data = json.dumps(self.row) + "\n" + json.dumps(record)
        put(self.registry, data)
        M.allocation_exclusions(str(self.passwd), None)
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            box = M.view(self.row, shape, modes)
            for view in (M._probe_view(shape, modes), box):
                self.assertIn(str(parent), M._expect(view)["tmpfs"])
                self.assertIn(str(parent), view.no_bind)
                self.assertFalse(any(M.paths_doc.below(p, str(parent)) for p in view.binds))
            self.assertEqual(json.loads(box.data[str(self.registry)]), self.row)
        self.assertEqual(self.registry.read_text(), data)
        self.answers(binds=[str(parent)])
        with self.assertRaises(M.Refused):
            M.view(self.row, "per_call")

    def test_noncanonical_scratch_requires_a_vanished_cleaned_pair(self):
        parent = self.root / "history"
        parent.mkdir()
        run, tmp = parent / "qargi.Abc123", parent / "qargi-run.Def456"
        scratch = f"{parent}/./{run.name}"
        row = dict(run=scratch, slug="sample", ability="build", profile="", lead=None,
                   base="develop", started="2025-01-01T00:00:00Z", cleaned="2025-01-02T00:00:00Z")

        def invalid(record):
            put(self.registry, json.dumps(self.row) + "\n" + json.dumps(record))
            with self.subTest(record=record), self.assertRaises(ValueError):
                M.paths_doc.sandbox_run_roots(self.row["run"])

        for name, paths in ((str(tmp), (run, tmp)), (f"{parent}//{tmp.name}", (run, tmp)), (f"{scratch}/tmp", (run,))):
            pair = row | {"tmpdir": name}
            for key in ("cleaned", "profile", "lead", "started"):
                invalid({k: v for k, v in pair.items() if k != key})
            for change in ({"cleaned": True}, {"cleaned": "2025-02-30T00:00:00Z"}, {"lifecycle": None},
                           {"command_request": 1}, {"runtime": "fixture"}, {"answers": {}}, {"cred": "fixture"},
                           {"scope_widened": []}, {"clean_timings": "invalid"}):
                invalid(pair | change)
            for bad in ("/" + scratch, scratch[1:], scratch + "/", scratch + "/.", f"{parent}/./other",
                        f"{parent}/../{run.name}", f"{parent}/\0/{run.name}"):
                invalid(pair | {"run": bad})
            for path in paths:
                path.mkdir()
                invalid(pair)
                path.rmdir()
                path.symlink_to(self.root / "missing")
                invalid(pair)
                path.unlink()
        for bad in (None, "/", str(parent / "other"), str(parent / "qargi.XYZ789/tmp"),
                    f"{scratch}/../{run.name}/tmp", f"{scratch}/tmp/", f"{scratch}/tmp/."):
            invalid(row | {"tmpdir": bad})

    def test_historical_scratch_with_a_report_pin(self):
        """Verifying a legacy report adds report_scan_sha256 to its row, which stays there after cleanup."""
        self.outside_hidden_roots()
        parent = self.root / "history"
        parent.mkdir()
        row = dict(run=f"{parent}//qargi.Abc123", tmpdir=f"{parent}//qargi-run.Def456", slug="sample", ability="review",
                   profile="", lead=None, base="develop", started="2025-01-01T00:00:00Z", verified="2025-01-01T01:00:00Z",
                   cleaned="2025-01-02T00:00:00Z", repo=str(self.repo), project="p", answers={}, report_scan_sha256="0a" * 32)
        row["class"] = "read-only"

        def register(record):
            put(self.registry, json.dumps(self.row) + "\n" + json.dumps(record) + "\n")

        register(row)
        parents = [str(self.run_dir.parent), str(parent)]
        self.assertEqual(M.paths_doc.sandbox_run_roots(self.row["run"]), (parents, [], []))
        self.assertIn(str(parent), M._expect(M.view(self.row, "per_call"))["tmpfs"])
        unclassed = {k: v for k, v in row.items() if k != "class"}
        for record in (row | {"class": "write"}, unclassed, row | {"lifecycle": 1, "tmpdir": f"{parent}/qargi-run.Def456/", "run": f"{parent}/qargi.Abc123"},
                       *(row | {"report_scan_sha256": pin} for pin in (None, 1, "", "0A" * 32, "0a" * 31, "0a" * 32 + "\n", "0a" * 33))):
            register(record)
            with self.subTest(record=record), self.assertRaises(ValueError):
                M.paths_doc.sandbox_run_roots(self.row["run"])

    def test_missing_or_invalid_registered_tmp_fails_closed(self):
        run = self.root / "history" / "gone"
        row = dict(run=str(run), slug="sample", ability="build", base="develop", started="2025-01-01T00:00:00Z")
        cleaned = row | {"cleaned": "2025-01-02T00:00:00Z"}
        for bad in ({"run": str(run)}, row | {"lifecycle": 1}, row | {"closed": True}, row | {"project": "p"},
                    cleaned | {"lifecycle": None}, cleaned | {"command_request": 1}, cleaned | {"tmpdir": None},
                    row | {"clean_timings": "checks=1.234s removal=0.002s prune=0.000s"},
                    *(row | {"cleaned": v} for v in (True, None, "", "yesterday", "2025-02-30T00:00:00Z")),
                    *(cleaned | {"clean_timings": v} for v in (1, None, "", "checks=1.234s")),
                    row | {"ability": None}, *(row | {"tmpdir": t} for t in (None, 1, "", "/", "relative", "/a/../b"))):
            put(self.registry, json.dumps(self.row) + "\n" + json.dumps(bad))
            with self.subTest(bad=bad), self.assertRaisesRegex(M.Refused, "registry"):
                M._probe_view("per_call", None)
            with self.subTest(bad=bad), self.assertRaisesRegex(M.Refused, "registry"):
                M.view(self.row, "process", PROCESS)
        put(self.registry, json.dumps(dict(row, run=self.row["run"], lifecycle=1)))
        with self.assertRaisesRegex(M.Refused, "registry"):
            M.view(self.row, "per_call")
        run.parent.mkdir()
        for record in (row, cleaned):
            put(self.registry, json.dumps(record))
            run.symlink_to(self.root / "missing")
            with self.assertRaisesRegex(M.Refused, "registry"):
                M._probe_view("per_call", None)
            run.unlink()
            put(run / "tmpdir", str(self.tmp))
            with self.assertRaisesRegex(M.Refused, "registry"):
                M._probe_view("per_call", None)
            (run / "tmpdir").unlink()
            run.rmdir()

    def test_pre_tmp_scratch_spelling_only_normalizes_parent_masks(self):
        self.outside_hidden_roots()
        parent = self.root / "history"
        parent.mkdir()
        row = dict(slug="old", ability="build", base="develop", started="2025-01-01T00:00:00Z")
        rows = [row | {"run": f"{parent}/./qargi.abcdef"},
                row | {"run": f"{self.root}//history///qargi.ghijkl", "cleaned": "2025-01-02T00:00:00Z"}]
        data = "\n".join(map(json.dumps, [self.row, *rows]))
        put(self.registry, data)
        parents = [str(self.run_dir.parent), str(parent)]
        self.assertEqual(M.paths_doc.sandbox_run_paths(None), (parents, [str(self.tmp)]))
        self.assertEqual(M.paths_doc.sandbox_run_paths(self.row["run"]), (parents, []))
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            box = M.view(self.row, shape, modes)
            self.assertIn(str(parent), M._expect(box)["tmpfs"])
            self.assertIn(str(parent), box.no_bind)
            self.assertEqual(json.loads(box.data[str(self.registry)]), self.row)
        self.assertEqual(self.registry.read_text(), data)
        with self.assertRaises(ValueError):
            M.paths_doc.sandbox_run_paths(str(parent / "qargi.abcdef"))

        link = parent / "qargi.abcdef"
        link.symlink_to(self.root / "missing")
        for bad in (rows[0], rows[1] | {"lifecycle": 1}, rows[1] | {"tmpdir": str(self.tmp)},
                    *(row | {"run": name} for name in ("relative//gone", "//history/gone", "/./", f"{link}/",
                                                       f"{link}/.", f"{link}/../gone", f"{parent}/./bad\0name"))):
            put(self.registry, json.dumps(self.row) + "\n" + json.dumps(bad))
            with self.subTest(bad=bad), self.assertRaisesRegex(M.Refused, "registry"):
                M.view(self.row, "per_call")

    def test_many_hidden_tmps_still_block_binds_with_a_bounded_registry(self):
        self.outside_hidden_roots()
        rows = [self.row]
        for i in range(512):
            run = self.sibling.parent / ("gone%d" % i)
            rows.append(dict(run=str(run), slug="sample", ability="build", base="develop", started="2025-01-01T00:00:00Z"))
            tmp = self.tools / str(i)
            tmp.mkdir()
            rows.append(dict(run=str(self.sibling.parent / str(i)), tmpdir=str(tmp)))
        put(self.registry, "\n".join(map(json.dumps, rows)))
        size = self.registry.stat().st_size
        with mock.patch.object(M.paths_doc, "REGISTRY_MAX", size):
            box = M.view(self.row, "per_call")
            self.assertEqual(len(box.foreign_tmps), 512)
            self.assertTrue(set(box.foreign_tmps).isdisjoint(box.protected))
            masks = M._expect(box)["tmpfs"]
            self.assertIn(str(self.home), masks)
            self.assertTrue(set(box.foreign_tmps).isdisjoint(masks))
            box.binds[str(self.tools)] = "ro"
            with self.assertRaises(M.Refused):
                box.check_tmps()
            with self.registry.open("a") as stream:
                stream.write("\n")
            with self.assertRaisesRegex(ValueError, "oversized"):
                M.paths_doc.sandbox_run_paths(None)

    def test_only_probes_can_lack_registry(self):
        self.registry.unlink()
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            M._probe_view(shape, modes)
            with self.assertRaisesRegex(M.Refused, "registry"):
                M.view(self.row, shape, modes)
        self.registry.symlink_to(put(self.root / "link-target", json.dumps(self.row)))
        with self.assertRaisesRegex(M.Refused, "registry"):
            M.view(self.row, "per_call")
        self.registry.unlink()
        for bad in ("malformed", "{}", '{"run":"/other","tmpdir":"relative"}'):
            put(self.registry, json.dumps(self.row) + "\n" + bad)
            with self.assertRaisesRegex(M.Refused, "registry"):
                M.view(self.row, "process", PROCESS)

    def test_registry_only(self):
        for name, value in (("class", "write"), ("project", "q"), ("tmpdir", str(self.other))):
            put(self.run_dir / name, value)
        self.row["class"] = "read-only"
        box = M.view(self.row, "per_call")
        self.assertEqual(box.binds[str(self.clone)], "ro")
        self.assertEqual(box.env["TMP"], str(self.tmp))
        self.assertIn(str(self.project), box.binds)
        self.assertEqual(json.loads(box.data[str(self.registry)]), self.row)
        for key in ("run", "tmpdir", "class", "project"):
            with self.subTest(key=key), self.assertRaises(M.Refused):
                M.view({k: v for k, v in self.row.items() if k != key}, "per_call")
        for bad in [{"closed": True}, {"class": "build"}, {"project": "../p"}, {"tmpdir": str(self.clone)},
                    {"tmpdir": str(self.conf)}, {"tmpdir": str(self.other)}]:
            with self.assertRaises(M.Refused):
                M.view(self.row | bad, "per_call")
        self.out.rmdir()
        self.out.symlink_to(self.home)
        with self.assertRaises(M.Refused):
            M.view(self.row, "per_call")

    def test_bind_refusals(self):
        link = self.root / "alias"
        link.symlink_to(self.conf)
        for bad in (self.home, self.home.parent, self.conf, self.state / "worktrees", self.run_dir, self.other,
                    self.repo, self.tmp, self.home / ".ssh", self.home / ".codex", self.root / "missing",
                    self.root / "authority", self.root / "ledger", self.root / "runtime", self.root / "signing", self.root / "runtime-home",
                    self.project, link, "relative", "/"):
            with self.subTest(bad=bad), self.assertRaises(M.Refused):
                self.answers(binds=[str(bad)])
                M.view(self.row, "per_call")
        self.answers(binds=[{"path": str(self.tools), "mode": "rw"}])
        with self.assertRaises(M.Refused):
            M.view(self.row, "per_call")
        self.answers(binds=[str(self.tools)])
        self.assertEqual(M.view(self.row, "per_call").binds[str(self.tools)], "ro")
        self.allow.unlink()
        self.allow.symlink_to(self.registry)
        with self.assertRaises(M.Refused):
            M.view(self.row, "per_call")

    def test_no_install_record_keeps_clean_path(self):
        self.install.unlink()
        put(self.clone / "bin/qargi", "fixture").chmod(0o755)
        os.environ["PATH"] = ".::/usr/bin"
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            box = M.view(self.row, shape, modes)
            self.assertEqual(box.env["PATH"], "/usr/bin")
            self.assertNotIn(str(self.tool), box.binds)

    def test_process_view_keeps_shared_bin_hidden(self):
        command, link = self.installed_command()
        client = put(link.with_name("client"), "\x7fELF")
        client.chmod(0o755)
        plan = dict(exe=str(client), sandbox=PROCESS, env_pass=[], home=None)
        box = M.local_run.process_view(plan, self.row)
        self.assertEqual(box.binds[str(client)], "ro")
        self.assertEqual(box.qargi, str(command))
        self.assertEqual(box.env["PATH"].split(os.pathsep)[0], M.COMMAND_DIR)
        for path in (link, link.parent, link.parent.parent):
            self.assertNotIn(str(path), box.binds)

    def test_nested_sandbox_hiding_qargi_stops_before_refresh_or_attempt(self):
        runner = M.local_run
        command, _ = self.installed_command()
        lookup = M.COMMAND_DIR + "/qargi"
        client = put(self.tools / "client", "\x7fELF")
        client.chmod(0o755)
        put(self.run_dir / "refs.before", "")
        put(self.run_dir / "task.md", "fixture")
        put(self.run_dir / "profile", "build")
        dispatch = dict(mode="command", argv=["client"], sandbox=PROCESS)
        with (mock.patch.object(runner.P, "compose", return_value={"definition": {"dispatch": dispatch}}),
              mock.patch.object(runner.A, "Store") as store,
              mock.patch.object(runner, "launch_tmp", return_value=str(self.tmp)),
              mock.patch.object(runner, "compose_prompt", return_value="fixture"),
              mock.patch.object(runner, "models_values", return_value=("model", None, [])),
              mock.patch.object(runner, "find_command", return_value=(str(client), "fixture", [], None)),
              mock.patch.object(M, "probe", return_value=(True, "")),
              mock.patch.object(runner, "check_signin_early") as signin,
              mock.patch.object(runner, "run_owned_lane") as attempt,
              mock.patch.object(runner.P, "sandbox_acceptance") as weak):
            store.return_value.registry.return_value = self.row
            store.return_value.authority.return_value = self.row
            for prefix, path in ((str(self.tool), str(command)), (str(command), str(command)),
                                 (str(self.tool / "lib"), str(self.tool / "lib")),
                                 (M.COMMAND_DIR, lookup), (lookup, lookup)):
                with self.subTest(prefix=prefix):
                    dispatch["hidden_paths"] = dict(prefixes=[prefix], shown={"write": ["tmp"]}, note="fixture")
                    plan = runner.build(self.row["run"], "p", "fixture", "write", None, None, None, None, False)
                    with self.assertRaisesRegex(runner.Stop, "member-sandbox-off") as error:
                        runner.run_owned(plan, self.row["run"], None, None)
                    self.assertEqual(error.exception.code, 1)
                    for detail in ("fixture", "dispatch.hidden_paths", path, prefix):
                        self.assertIn(detail, str(error.exception))
            for step in (signin, attempt, weak):
                step.assert_not_called()

    def test_installed_help_and_nested_library_masks(self):
        command, _ = self.installed_command("copy")
        shutil.copy2(HERE.parent / "bin/qargi", command)
        library = self.tool / "lib"
        shutil.copytree(HERE.parent / "lib", library, ignore=shutil.ignore_patterns("__pycache__"))
        directory = self.root / "private"
        directory.mkdir()
        lookup = directory / "qargi"
        lookup.symlink_to(command)
        client = put(self.tools / "client", "\x7fELF")
        client.chmod(0o755)
        hidden = {"prefixes": []}
        plan = dict(runtime="fixture", exe=str(client), sandbox=PROCESS, env_pass=[], home=None, hidden_paths=hidden)
        with mock.patch.object(M, "COMMAND_DIR", str(directory)):
            box = M.local_run.process_view(plan, self.row)
            self.assertEqual(box.qargi, str(command))
            self.assertEqual(box.env["PATH"].split(os.pathsep)[0], str(directory))
            # Execute only the help paths on the host through the fixture
            # link. This tests the real entry point's dependency on lib/.
            for args in (["secret-scan"], ["review", "check"]):
                result = subprocess.run(["/bin/bash", lookup, *args, "--help"], cwd=self.clone, env=box.env,
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("qargi " + " ".join(args), result.stdout)
            target = self.home / "relocated/library"
            target.parent.mkdir()
            library.rename(target)
            library.symlink_to(target)
            # The outer home mask can hide the destination even when
            # the runtime declares no prefix and host lookup succeeds.
            box = M.local_run.process_view(plan, self.row)
            self.assertTrue(M._covered(str(target), M.gate._tmpfs_targets(box)))
            self.assertFalse(M._covered(str(target), box.binds))
            for prefix in (library, target, target.parent):
                hidden["prefixes"] = [str(prefix)]
                with self.subTest(prefix=prefix), self.assertRaisesRegex(M.local_run.Stop, "member-sandbox-off"):
                    M.local_run.process_view(plan, self.row)
            for path in (library, target, command, lookup, directory):
                hidden["prefixes"] = [str(path)[:-1], str(path) + "-other"]
                self.assertEqual(M.local_run.process_view(plan, self.row).qargi, str(command))

    def test_nested_sandbox_checks_only_the_sandbox_lookup_and_installed_target(self):
        command, _ = self.installed_command()
        directory = self.root / "lookup"
        directory.mkdir()
        (directory / "qargi").symlink_to(self.other / "unrelated")
        client = put(self.tools / "client", "\x7fELF")
        client.chmod(0o755)
        plan = dict(runtime="fixture", exe=str(client), sandbox=PROCESS,
                    env_pass=[], home=None, hidden_paths={"prefixes": [str(self.other), str(directory) + "-other"]})
        with mock.patch.object(M, "COMMAND_DIR", str(directory)):
            self.assertEqual(M.local_run.process_view(plan, self.row).qargi, str(command))
            self.install.unlink()
            plan["hidden_paths"]["prefixes"] = [str(directory), str(self.tool)]
            box = M.local_run.process_view(plan, self.row)
            self.assertIsNone(box.qargi)
            self.assertNotIn(str(directory), box.env["PATH"].split(os.pathsep))

    def test_visible_install_needs_no_directory_bind(self):
        self.outside_hidden_roots()
        self.tool = self.root / "visible tool"
        command, _ = self.installed_command("copy")
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            box = M.view(self.row, shape, modes)
            self.assertNotIn(str(self.tool), box.binds)
            self.assertEqual(box.qargi, str(command))
            self.assertEqual(box.env["PATH"].split(os.pathsep)[0], M.COMMAND_DIR)
            box.binds[M.COMMAND_DIR + "/conflict"] = "ro"
            with self.assertRaisesRegex(M.Refused, "overlaps"):
                M.argv(box, 5, 6, range(len(box.data)))

    def test_installed_command_requires_safe_root_and_executable(self):
        command, link = self.installed_command("copy")
        alias = self.root / "alias"
        alias.symlink_to(self.home)
        unsafe = [self.home / name / "tool" for name in ("bad:", "bad\n")]
        for root in unsafe:
            put(root / "bin/qargi", "fixture").chmod(0o755)

        def refused():
            for shape, modes in (("per_call", None), ("process", PROCESS)):
                with self.subTest(shape=shape), self.assertRaises(M.Refused):
                    M.view(self.row, shape, modes)

        for root in (os.path.relpath(self.tool), str(self.tool) + "/.", alias / self.tool.name, *unsafe,
                     self.clone, self.tmp, self.repo, self.home / ".ssh"):
            with self.subTest(root=root):
                put(self.install, json.dumps({"tool_root": str(root)}))
                refused()
        put(self.install, json.dumps({"tool_root": str(self.tool), "source": "copy"}))
        link.unlink()  # The installed command does not depend on the host link.
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            self.assertEqual(M.view(self.row, shape, modes).binds[str(self.tool)], "ro")
        command.chmod(0o644)
        refused()
        command.unlink()
        refused()
        command.mkdir()
        refused()
        command.rmdir()
        target = put(self.tools / "qargi", "fixture")
        target.chmod(0o755)
        command.symlink_to(target)
        refused()
        command.unlink()
        command.parent.rmdir()
        command.parent.symlink_to(self.tools)
        refused()

    def test_environment(self):
        denied = list(M.POLICY["never"]) + ["LD_PRELOAD", "GH_TOKEN", "GATE_SECRET", "CHECK_RECORD_KEY",
                                            "GIT_DIR", "PATH", "LANG", "OUT", "OPENAI_API_KEY", "ANTHROPIC_AUTH_TOKEN"]
        with mock.patch.dict(os.environ, dict.fromkeys(denied, "noise") | {"EXAMPLE": "ok", "PATH": ".:/usr/bin"}):
            self.answers(env_pass=["EXAMPLE", "ABSENT_EXAMPLE"])
            env = M.view(self.row, "per_call").env
            self.assertEqual(env, M.local_run.child_env(str(self.run_dir), str(self.tmp), []) | {
                "QARGI_CONF": str(self.conf), "QARGI_STATE": str(self.state), "RUN_DIR": str(self.run_dir), "TMP": str(self.tmp),
                "CLONE": str(self.clone), "OUT": str(self.out), "EXAMPLE": "ok"})
            self.assertEqual(env["PATH"], "/usr/bin")
        for names in [[n] for n in denied] + [["BAD.NAME"], ["A", "A"], [None], "VAR", ["V%d" % i for i in range(17)]]:
            with self.subTest(names=names), self.assertRaises(M.Refused):
                self.answers(env_pass=names)
                M.view(self.row, "per_call")
        self.answers(env_pass=["V%d" % i for i in range(16)])
        M.view(self.row, "per_call")

    def test_process_choices(self):
        for shape, decl in [("bad", None), ("per_call", PROCESS), ("process", {}), ("process", dict(PROCESS, net="other")),
                            ("process", dict(PROCESS, more=True))]:
            with self.assertRaises(M.Refused):
                M.view(self.row, shape, decl)
        home = {"env": "RUNTIME_HOME", "path": str(self.run_dir / "home/client")}
        with mock.patch.dict(os.environ, EXAMPLE="passed"):
            box = M.view(self.row, "process", PRIVATE, env_pass=["EXAMPLE"], home=home, executable=str(self.tools / "client"))
        self.assertEqual(box.env["RUNTIME_HOME"], home["path"])
        self.assertEqual(box.env["EXAMPLE"], "passed")
        self.assertEqual(box.binds[str(self.tools)], "ro")
        args = M.argv(box, 5, 6, range(7, 11))
        self.assertIn("--disable-userns", args)
        self.assertIn("--unshare-net", args)
        self.assertNotIn("--dev", args)
        self.assertEqual(M._expect(box)["stdin"], "inherit")
        with self.assertRaises(M.Refused):
            M.view(self.row, "process", PROCESS, env_pass=["SSH_AUTH_SOCK"])

    def test_visible(self):
        self.answers(binds=[str(self.tools)])
        public_link = self.clone / "public"
        public_link.symlink_to(self.tools)
        hidden_link = self.clone / "hidden"
        hidden_link.symlink_to(self.home)
        for p in (self.home, self.home / ".ssh/id_x", self.home / ".codex/auth.json", self.sibling, self.repo, self.other,
                  self.state, self.registry, self.conf / "instances.json", self.conf / "packs", self.conf / "projects/q.json",
                  hidden_link, hidden_link / "new", "/proc/self/environ", "/dev/tty", self.run_dir.parent):
            with self.subTest(path=p):
                self.assertFalse(M.visible(p, self.row))
                self.assertFalse(M.visible(p, self.row, write=True))
        for p in (self.run_dir, self.run_dir / "contract", self.tool, self.tools, self.project, self.install,
                  self.allow, "/usr/bin/bash", public_link / "new"):
            self.assertTrue(M.visible(p, self.row), p)
            self.assertFalse(M.visible(p, self.row, write=True), p)
        for role in ("write", "read-only"):
            self.row["class"] = role
            for p in (self.clone / ".git/config", "file", self.out, self.tmp, self.run_dir / "home"):
                self.assertTrue(M.visible(p, self.row), p)
                self.assertEqual(M.visible(p, self.row, write=True), role == "write" or p in (self.out, self.tmp, self.run_dir / "home"))

    def test_local_sandbox_status_in_runtime_guides(self):
        for name in ("models.md", "providers.md"):
            with self.subTest(guide=name):
                guide = (HERE.parent / "docs/members-and-providers" / name).read_text()
                paragraph, = [line for line in guide.splitlines() if "runtime-profile-model" in line]
                self.assertIn("With extra local runtimes", paragraph)
                self.assertIn("Without extras, a command runtime reports the catalog and pattern mismatch", paragraph)
                self.assertRegex(guide, r"Every successful local .*SANDBOX=.*second line")

    def test_probe_diagnostics(self):
        with (mock.patch.object(M.gate, "probe_namespaces", return_value=(False, "operation not permitted")),
              mock.patch.object(M.gate, "restriction_hints", return_value=["user namespaces are off (user.max_user_namespaces = 0)"])):
            ok, why = M.probe()
            self.assertFalse(ok)
            self.assertIn("user namespaces disabled", why)
            self.assertIn("user.max_user_namespaces", why)

    def test_engine_drift_is_no_unavailable_host(self):
        """The owner's exception is for a host that cannot run the sandbox, never for a gate engine this module no longer matches."""
        helper = M.gate.helper_command
        for shape, modes, removed in (("process", PROCESS, "rows != "), ("process", PRIVATE, "code = 127 if"), ("per_call", None, "code = 127 if")):
            def drifted(*args, **kwargs):
                *head, script = helper(*args, **kwargs)
                self.assertIn(removed, script)
                return [*head, script.replace(removed, "drifted ")]

            with (self.subTest(shape=shape, modes=modes), mock.patch.object(M.gate, "probe_namespaces", return_value=(True, "")),
                  mock.patch.object(M.gate, "helper_command", drifted), mock.patch.object(M.gate, "launch") as launch):
                self.assertEqual(M.probe(shape, modes), (False, "cannot establish member sandbox policy"))
                with self.assertRaisesRegex(M.Refused, "sandbox policy"):
                    M.probe(shape, modes, require_policy=True)
                launch.assert_not_called()
        # A host without bwrap is still an unavailable host.
        with mock.patch.object(M.gate, "find_bwrap", return_value=None):
            self.assertEqual(M.probe("process", PROCESS, require_policy=True), (False, "bwrap is not installed"))

    def test_leak_ids_only(self):
        canary = secrets.token_hex()
        put(self.home / ".ssh/id_x", canary)
        put(self.conf / "packs/example", canary)
        put(self.state / "render-gate/example", canary)

        def simulate_leak(box, command, stdout, stderr, timeout):
            # Run the detector against the test directories with no mounts.
            return subprocess.run(command, env=box.env, stdout=stdout, stderr=stderr, timeout=timeout).returncode

        with mock.patch.object(M, "_launch", side_effect=simulate_leak):
            ok, ids = M.leak_check(self.row)
        self.assertFalse(ok)
        for name in ("owner-keys", "pack-library", "state", "another-run", "registered-checkout", "authority-store"):
            self.assertIn(name, ids.split(", "))
        self.assertNotIn(canary, ids)
        self.assertNotIn(str(self.root), ids)


FAKE = r'''#!/usr/bin/python3 -I
import json, os, pathlib, sys
args = sys.argv[1:]
base = pathlib.Path(sys.argv[0]).parent
spec = json.loads(os.read(int(args[-1]), 1 << 20))
data = {}
for i, flag in enumerate(args):
    if flag == "--ro-bind-data":
        data[args[i + 2]] = os.read(int(args[i + 1]), 1 << 20).decode()
        args[i + 1] = "FD"
(base / "captured").write_text(json.dumps([args, spec, data]))
if (base / "report").exists():
    os.write(int(args[-2]), (base / "report").read_bytes())
'''


class Invocation(Scratch):
    def setUp(self):
        super().setUp()
        fake = put(self.root / "record", FAKE)
        fake.chmod(0o700)
        os.environ["QARGI_BWRAP"] = str(fake)

    def test_fail_closed(self):
        for report in ("", "bad", '{"phase":"contained"}', '{"phase":"refused","why":"failed"}',
                       '{"phase":"done","exit":0,"left":false}'):
            put(self.root / "report", report)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(M.run(self.row, "exit 0"), 125)
                self.assertIn("qargi box:", err.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            for script in ("\0", "x" * (1 + (1 << 20))):
                self.assertEqual(M.run(self.row, script), 125)
            os.environ["QARGI_BWRAP"] = str(self.root / "absent")
            self.assertEqual(M.run(self.row, "exit 0"), 125)

    def test_long_script_uses_data_descriptor(self):
        put(self.root / "report", '{"phase":"contained"}\n{"phase":"done","exit":0,"left":false}\n')
        script = "#" + "é" * 100000 + "\nexit 0"
        with mock.patch.object(os, "sysconf", return_value=4096):
            self.assertEqual(M.run(self.row, script), 0)
        args, spec, data = json.loads((self.root / "captured").read_text())
        self.assertNotIn(script, args + spec["argv"])
        self.assertIn(script, data.values())

    def capture(self, role, kind):
        put(self.root / "report", '{"phase":"contained"}\n{"phase":"done","exit":23,"left":true}\n')
        self.row["class"] = role
        self.answers(binds=[str(self.tools)])
        process = kind == "process"
        command = ["/usr/bin/true"] if process else "exit 23"
        inside = M.gate.inside
        realpath = os.path.realpath

        def fixture_inside(child, parent):
            # Give the hidden root its own tmpfs even when the suite runs under /dev/shm.
            if child == str(self.root) and parent in ("/dev", "/proc"):
                return False
            return inside(child, parent)

        resolver = "/run/resolver"  # hermetic: allow tmp (mock resolver file only)
        isfile = os.path.isfile

        def fixture_realpath(path, *args, **kwargs):
            if path == M.POLICY["resolver"]:
                return resolver
            return realpath(path, *args, **kwargs)

        with (mock.patch.object(M.gate, "hidden_areas", return_value=[str(self.root)]),
              mock.patch.object(M.pwd, "getpwuid", return_value=mock.Mock(pw_dir=str(self.home))),
              mock.patch.object(M.gate, "inside", fixture_inside),
              mock.patch.object(os.path, "isfile", lambda path: path == resolver or isfile(path)),
              mock.patch.object(os.path, "realpath", fixture_realpath)):
            self.assertEqual(M.run(self.row, command, kind, PROCESS if process else None), 23)
        args, spec, data = json.loads((self.root / "captured").read_text())
        self.assertEqual(data.pop(str(self.registry)), json.dumps(self.row, separators=(",", ":")) + "\n")
        self.assertEqual(data, {str(p): "{}" for p in (self.conf / "instances.json", self.conf / "agents.json", self.state / "sessions.json")})
        self.assertEqual(spec["argv"], command if process else ["/bin/bash", "-c", command])
        self.assertEqual(spec["cwd"], str(self.clone))
        self.assertEqual(spec["env"]["QARGI_MEMBER_RUN"], str(self.run_dir))
        exp = spec["expect"]
        self.assertEqual(args[-7:-3], [M.gate.find_python(), "-I", "-S", "-c"])
        compile(args[-3], "<helper>", "exec")
        self.assertNotIn(json.dumps(self.row), " ".join(args))
        self.assertEqual(set(exp["ns"]), {"user", "mnt", "pid", "net", "ipc", "uts", "cgroup"})
        self.assertEqual(exp.get("stdin", "null"), "inherit" if process else "null")
        self.assertEqual(exp.get("userns", "disabled"), "nested-allowed" if process else "disabled")
        self.assertEqual(exp.get("net", "private"), "host" if process else "private")
        args[args.index("--uid") + 1] = "UID"
        args[args.index("--gid") + 1] = "GID"
        def normalize(items):
            return [item.replace(str(self.root), "$ROOT") for item in items]

        return dict(argv=normalize(args[:-7]), writable=sorted(normalize(exp["writable"])), exposed=sorted(normalize(exp["expose"])))

    def test_installed_command_in_launch_spec(self):
        command, link = self.installed_command()
        put(self.root / "report", '{"phase":"contained"}\n{"phase":"done","exit":0,"left":false}\n')
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            with self.subTest(shape=shape):
                script = ["/bin/bash", "-c", "qargi"] if modes else "qargi"
                self.assertEqual(M.run(self.row, script, shape, modes), 0)
                args, spec, _ = json.loads((self.root / "captured").read_text())
                directory, *rest = spec["env"]["PATH"].split(os.pathsep)
                self.assertEqual(rest, [str(link.parent), "/usr/bin", "/bin"])
                self.assertTrue(os.path.isabs(directory))
                self.assertNotIn(str(command.parent), [directory, *rest])
                self.assertNotIn(str(link.parent), args)
                self.assertIn(str(self.tool), spec["expect"]["expose"])
                self.assertIn(directory, spec["expect"]["expose"])
                i = args.index(directory)
                self.assertEqual(args[i-1:i+6], ["--tmpfs", directory, "--symlink", str(command),
                                                 directory + "/qargi", "--remount-ro", directory])

    def test_goldens(self):
        golden = json.loads(GOLDEN.read_text())
        for kind in ("per_call", "process"):
            for role in ("write", "read-only"):
                with self.subTest(shape=kind, role=role):
                    self.assertEqual(self.capture(role, kind), golden[kind][role])


class Live(Scratch):
    def setUp(self):
        super().setUp()
        if os.isatty(1):                                 # a terminal on standard output is refused: these tests are about the rest of the view
            sink = self.enterContext(open(os.devnull, "wb"))
            saved = os.dup(1)
            self.addCleanup(os.close, saved)
            self.addCleanup(os.dup2, saved, 1)
            os.dup2(sink.fileno(), 1)

    def check_installed_command(self, shape, modes):
        self.require_box(shape)
        command, link = self.installed_command()
        adjacent = put(link.with_name("private"), "fixture")
        put(command.with_name("qargi-fixture-only"), "#!/bin/sh\nexit 1\n").chmod(0o755)
        script = """
test ! -e "$1" && test ! -L "$1" && test ! -e "$2" || exit 1
test "$(readlink -f "$(command -v qargi)")" = "$3" || exit 2
test ! -w "$3" && test ! -w "${PATH%%:*}" || exit 3
command -v qargi-fixture-only && exit 4
qargi
"""
        argv = ["/bin/bash", "-c", script, "fixture", str(link), str(adjacent), str(command)]
        self.assertEqual(M.run(self.row, argv if modes else shlex.join(argv), shape, modes), 37)
        # The real entry point must find its lib/ through the private link.
        shutil.copyfile(HERE.parent / "bin/qargi", command)
        shutil.copytree(HERE.parent / "lib", self.tool / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        script = "qargi secret-scan --help && qargi review check --help"
        with tempfile.TemporaryFile() as out:
            self.assertEqual(M.run(self.row, ["/bin/bash", "-c", script] if modes else script, shape, modes, stdout=out), 0)
            out.seek(0)
            text = out.read().decode()
        for verb in ("secret-scan", "review check"):
            self.assertIn("qargi " + verb, text)

    def test_installed_command_per_call(self):
        self.check_installed_command("per_call", None)

    def test_installed_command_process(self):
        self.check_installed_command("process", PROCESS)

    def test_login_targets(self):
        markers = self.login_markers(self.home)
        markers.append(put(self.home / "private-file", "fixture"))
        (self.home / ".claude.json").symlink_to(markers[-1])
        control = put(self.clone / "control", "fixture")
        script = 'test "$(cat "$1")" = fixture || exit 1; shift; for p do if cat "$p" >/dev/null 2>&1; then exit 2; fi; done'
        command = ["/bin/bash", "-c", script, "probe", str(control), *map(str, markers)]
        for shape, modes in (("per_call", None), ("process", PROCESS)):
            with self.subTest(shape=shape):
                self.require_box(shape)
                self.assertEqual(M.leak_check(self.row, shape, modes), (True, ""))
                self.assertEqual(M.run(self.row, command if modes else shlex.join(command), shape, modes), 0)
                for marker in markers:
                    self.assertEqual(marker.read_text(), "fixture")

    def require_box(self, shape):
        ok, why = M.probe(shape)
        if not ok:
            reason = "skip member sandbox: " + why
            if REQUIRE or M.gate.probe_namespaces()[0]:
                self.fail(reason)
            self.skipTest(reason)

    def canaries(self):
        foreign = self.root / "external" / "command"
        with self.registry.open("a") as stream:
            stream.write(json.dumps(dict(run=str(self.run_dir.parent / "qargi.absent"), tmpdir=str(foreign),
                                         command_request=1, closed="2026-01-01T00:00:00Z")) + "\n")
        targets = [self.home / ".ssh/id_x", self.conf / "credentials/marshal_x", self.home / ".claude/.credentials.json",
                   foreign / "marker",
                   self.home / ".codex/auth.json", self.home / ".config/gh/hosts.yml", self.conf / "packs/example",
                   self.state / "render-gate/example", self.other / "outside", self.sibling / "tmp/other",
                   self.root / "authority/example", self.root / "ledger/example", self.root / "signing/key", self.root / "runtime-home/auth.json"]
        shared = Path("/dev/shm")  # hermetic: allow tmp (private random file, removed at cleanup)
        if shared.is_dir() and os.access(shared, os.W_OK):
            canary = self.enterContext(tempfile.NamedTemporaryFile(dir=shared))
            targets.append(Path(canary.name))
        for path in targets:
            put(path, secrets.token_hex())
        os.environ["PRIVATE_CANARY"] = secrets.token_hex()
        return targets

    def test_process(self):
        self.require_box("process")
        targets = self.canaries()
        self.assertEqual(M.leak_check(shape="process"), (True, ""))
        self.assertEqual(M.leak_check(self.row, "process", PROCESS), (True, ""))
        code = """
import json, os, sys
assert os.path.exists("/dev/tty")
assert not any(os.path.exists(p) for p in json.loads(sys.argv[1]))
assert "PRIVATE_CANARY" not in os.environ
assert sys.stdin.read() == "prompt"
"""
        with tempfile.TemporaryFile() as prompt:
            prompt.write(b"prompt")
            prompt.seek(0)
            saved = os.dup(0)
            try:
                os.dup2(prompt.fileno(), 0)
                status = M.run(self.row, [M.gate.find_python(), "-I", "-c", code, json.dumps(list(map(str, targets)))], "process", PROCESS)
            finally:
                os.dup2(saved, 0)
                os.close(saved)
        self.assertEqual(status, 0)
        self.assertEqual(M.run(self.row, ["/bin/bash", "-c", "exit 127"], "process", PROCESS), 127)
        self.assertEqual(M.run(self.row, ["/no-such-command"], "process", PROCESS, stderr=subprocess.DEVNULL), 125)
        self.assertEqual(M.run(self.row, ["/bin/bash", "-c", 'exec 9>"$OUT/lock"; flock 9 || exit 1; sleep 120 &'],
                               "process", PROCESS), 0)
        with (self.out / "lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for role in ("write", "read-only"):
            self.row["class"] = role
            self.row["tmpdir"] = str(self.run_dir / "tmp")
            Path(self.row["tmpdir"]).mkdir(exist_ok=True)
            with self.registry.open("a") as stream:
                stream.write(json.dumps(self.row) + "\n")
            command = ["/bin/bash", "-c", 'touch "$OUT/test" "$TMP/test" "$HOME/test" && test ! -w "$RUN_DIR" || exit 2; '
                       'test -w "$CLONE" && test -w "$CLONE/.git"']
            self.assertEqual(M.run(self.row, command, "process", PROCESS), int(role == "read-only"))

    def test_per_call(self):
        self.require_box("per_call")
        targets = self.canaries()
        s = self.enterContext(socket.socket(socket.AF_UNIX))
        name = secrets.token_hex()
        s.bind("\0" + name)
        s.listen()
        self.assertEqual(M.leak_check(self.row), (True, ""))
        self.assertEqual(M.run(self.row, "exit 42"), 42)
        self.assertEqual(M.run(self.row, "read -r line && exit 1; exit 0"), 0)
        for role in ("write", "read-only"):
            self.row["class"] = role
            probe = put(self.out / "probe.py", LIVE_TEST)
            params = {"paths": list(map(str, targets)), "pid": os.getpid(), "socket": name, "record": self.row,
                      "pts": os.stat("/dev/pts").st_dev}
            put(self.out / "inputs", json.dumps(params))
            self.assertEqual(M.run(self.row, 'python3 -I "$OUT/probe.py"'), 0)
            self.assertTrue(probe.exists())
            for root in (self.out, self.tmp, self.run_dir / "home", self.clone, self.clone / ".git"):
                self.assertEqual((root / role).exists(), role == "write" or root not in (self.clone, self.clone / ".git"))
        # The child inherits the lock. It must have died before run returned.
        self.assertEqual(M.run(self.row, 'exec 9>"$OUT/lock"; flock 9 || exit 1; sleep 120 &'), 0)
        with (self.out / "lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_orphans_are_collected_while_the_call_runs(self):
        for shape, modes in (("per_call", None), ("process", PROCESS), ("process", PRIVATE)):
            self.require_box(shape)
            for script, code in ((ENDED_ORPHAN, 0), (MANY_ORPHANS + "exit 7", 7), (MANY_ORPHANS + "kill -KILL $$", 137),
                                 (MANY_ORPHANS + "kill -TERM $$", 143)):
                with self.subTest(shape=shape, modes=modes, script=script):
                    self.assertEqual(M.run(self.row, ["/bin/bash", "-c", script] if modes else script, shape, modes), code)

    def held(self, shape, modes, secs=None):
        """-> (M.run's status, whether the lock was free when it returned) for a command that leaves a process held on its way out."""
        for name in ("lock", "traced"):
            (self.out / name).unlink(missing_ok=True)
        held = Held(self.out, secs)
        status = M.run(self.row, ["/bin/bash", "-c", held.script] if modes else held.script, shape, modes)
        return status, held.let_go(self)

    def test_a_call_returns_only_when_what_it_left_is_gone(self):
        for shape, modes in (("per_call", None), ("process", PROCESS), ("process", PRIVATE)):
            self.require_box(shape)
            with self.subTest(shape=shape, modes=modes):
                self.assertEqual(self.held(shape, modes, 1), (0, True))
        # A pid namespace that the command made itself, with a process whose parent there is gone.
        with self.subTest("nested"):
            self.assertEqual(M.run(self.row, ["/bin/bash", "-c", 'exec 9>"$OUT/lock"; flock 9 || exit 1; bwrap --unshare-all --dev-bind / / --proc /proc '
                                              '-- /bin/bash -c "(sleep 120 &); : >\\"$OUT/nested\\"; sleep 120" & '
                                              'n=0; while test ! -e "$OUT/nested"; do n=$((n + 1)); test $n -lt 200 || exit 2; sleep 0.05; done'],
                                   "process", PROCESS), 0)
            self.assertTrue(lock_free(self.out))

    def test_a_process_that_does_not_go_away_fails_the_call_after_a_bounded_wait(self):
        for shape, modes in (("per_call", None), ("process", PROCESS), ("process", PRIVATE)):
            self.require_box(shape)
            with self.subTest(shape=shape, modes=modes), one_second_for_the_dead(), contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(self.held(shape, modes), (125, False))
                self.assertIn("the helper did not report the step's end", err.getvalue())

    def test_per_call_refuses_a_terminal_on_standard_output(self):
        # bwrap --dev would bind that terminal at /dev/console. The launcher names the cause, and the helper refuses the mount without it.
        self.require_box("per_call")
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        for early in (True, False):
            said = io.StringIO()
            with (mock.patch.object(M, "_terminal", M._terminal if early else lambda stream: False),
                  contextlib.redirect_stderr(said)):
                self.assertEqual(M.run(self.row, 'touch "$OUT/ran"', stdout=slave, stderr=subprocess.DEVNULL), 125)
            self.assertIn("standard output is a terminal" if early else "/dev/console", said.getvalue())
            self.assertFalse((self.out / "ran").exists())


LIVE_TEST = r'''
import errno, json, os, pty, socket
from pathlib import Path
env = os.environ
out, tmp, clone, home, run, conf, state = [Path(env[k]) for k in ("OUT", "TMP", "CLONE", "HOME", "RUN_DIR", "QARGI_CONF", "QARGI_STATE")]
params = json.loads((out / "inputs").read_text())
assert not any(os.path.exists(p) for p in params["paths"])
assert "PRIVATE_CANARY" not in env
assert Path.cwd() == clone
# Terminals of its own: none of the host's shows, there is no controlling one, and a new pair works.
assert os.listdir("/dev/pts") == ["ptmx"] and not Path("/dev/console").exists()
assert os.stat("/dev/pts").st_dev != params["pts"]
try:
    os.close(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY))
except OSError as e:
    assert e.errno == errno.ENXIO
else:
    raise AssertionError("a controlling terminal")
master, slave = pty.openpty()
assert os.ttyname(slave) == "/dev/pts/0" and os.write(slave, b"x") == 1 and os.read(master, 9) == b"x"
assert set(os.listdir("/dev")) <= {"core", "fd", "full", "null", "ptmx", "pts", "random", "shm", "stderr", "stdin", "stdout",
                                   "tty", "urandom", "zero"}
assert [line.split(":")[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]] == ["lo"]
assert not Path("/proc", str(params["pid"])).exists()
with socket.socket(socket.AF_UNIX) as s:
    assert s.connect_ex("\0" + params["socket"]) != 0
assert json.loads((state / "local-runs.jsonl").read_text()) == params["record"]
for p in (conf / "instances.json", conf / "agents.json", state / "sessions.json"):
    assert p.read_text() == "{}"
role = params["record"]["class"]
for root in (out, tmp, home, clone, clone / ".git", run):
    try:
        (root / role).touch()
    except OSError:
        assert root == run or (role == "read-only" and root in (clone, clone / ".git"))
    else:
        assert root != run and (role == "write" or root not in (clone, clone / ".git"))
for p in (conf / "projects/p.json", conf / "install.json", conf / "secret-scan/p.allow", state / "local-runs.jsonl"):
    assert p.is_file() and not os.access(p, os.W_OK)
'''


if __name__ == "__main__":
    unittest.main(verbosity=2)

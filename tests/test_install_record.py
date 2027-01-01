#!/usr/bin/env python3
"""lib/install_record.py, the install records of install.sh. Offline. Run: python3 tests/test_install_record.py"""
import hermetic  # first: scrubs the caller's environment
import io, json, os, shutil, stat, subprocess, sys, tempfile, unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import install_record as R

SKILLS = ("qargi-task", "qargi-flow")


def spit(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def slurp(path):
    with open(path) as f:
        return f.read()


class Base(unittest.TestCase):
    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp())
        self.home = os.path.join(self.t, "home")
        self.conf = os.path.join(self.t, "conf")
        self.rdir = os.path.join(self.conf, "install.d")
        self.kept = os.path.join(self.t, "state", "install-kept")
        self.tool = os.path.join(self.t, "tool")
        for s in SKILLS:
            spit(os.path.join(self.tool, "skills", s, "SKILL.md"), "---\nname: %s\n---\n" % s)
        spit(os.path.join(self.tool, "skills", "qargi-task", "ref.md"), "ref\n")
        spit(os.path.join(self.tool, "bin", "qargi"), "#!/bin/sh\n")
        os.makedirs(self.home)
        os.makedirs(self.conf)

    def tearDown(self):
        subprocess.run(["rm", "-rf", self.t])

    def sk(self, runtime="claude-code"):
        return os.path.join(self.home, "." + runtime.split("-")[0], "skills")

    def mf(self, runtime="claude-code"):
        return os.path.join(self.rdir, "runtime-%s.manifest" % runtime)

    def plan(self, runtime="claude-code", copy=False, root=None):
        root = root or self.sk(runtime)
        lines = ["M\t%s\tkind=runtime\tname=%s\troot=%s" % (self.mf(runtime), runtime, root), "D\t" + root]
        for s in SKILLS:
            src = os.path.join(self.tool, "skills", s)
            lines.append(("C\t%s\t%s" if copy else "L\t%s\t%s") % (os.path.join(root, s), src))
        return "\n".join(lines) + "\n"

    def apply(self, text, force=False):
        R.apply(self.conf, text, force, self.kept)

    def refused(self, fn, *a, **k):
        with self.assertRaises(R.Refused) as cm:
            fn(*a, **k)
        return str(cm.exception)

    def snapshot(self, *tops):
        """path -> (type, inode, link target) of everything under tops, without following a link."""
        out = {}
        for top in tops:
            for p in R.tree(top) if os.path.lexists(top) else []:
                st = os.lstat(p)
                out[p] = (stat.S_IFMT(st.st_mode), st.st_ino, os.readlink(p) if os.path.islink(p) else None)
        return out


class Lines(Base):
    """What a manifest may hold, by its kind: every line is checked when it is read."""

    def write_raw(self, name, header, *lines):
        path = os.path.join(self.rdir, name)
        spit(path, "\t".join(["#qargi-manifest", "2"] + list(header)) + "\n" + "".join(l + "\n" for l in lines))
        return path

    def runtime(self, *lines):
        return self.write_raw("runtime-codex.manifest", ["kind=runtime", "name=codex", "root=" + self.sk("codex")], *lines)

    def test_a_good_runtime_manifest_reads(self):
        sk = self.sk("codex")
        m = R.read(self.runtime("P\t" + os.path.dirname(sk), "P\t" + sk, "L\t%s/qargi-task\t/x/skills/qargi-task" % sk,
                                "C\t%s/qargi-flow" % sk, "d\t%s/qargi-flow/refs" % sk, "f\t%s/qargi-flow/SKILL.md" % sk))
        self.assertEqual(m.header["name"], "codex")
        self.assertEqual(len(m.lines), 6)

    def test_every_bad_line_is_refused_with_its_line_number(self):
        sk = self.sk("codex")
        bad = {"X\t%s/qargi-task" % sk: "unknown kind",
               "L\tskills/qargi-task\t/x": "absolute normalized",
               "C\t%s/../qargi-task" % sk: "absolute normalized",
               "C\t%s//qargi-task" % sk: "absolute normalized",
               "L\t%s/qargi-task" % sk: "no absolute normalized target",
               "C\t%s/qargi-task\t/x\t/y" % sk: "not KIND",
               "L\t%s/qargi-task\trelative" % sk: "target",
               "C\t%s/qargi-task\t/x" % sk: "third field",
               "f\t%s/qargi-task/a\tsha256:12" % sk: "third field",
               "C\t%s/mine" % sk: "not a place",
               "C\t%s/qargi-task" % self.home: "not a place",
               "f\t%s/qargi-task" % sk: "not a place",
               "f\t/etc/passwd": "not a place",
               "P\t%s/qargi-task" % sk: "not a place",
               "c\t" + self.conf: "configuration directory in a runtime"}
        for line, why in bad.items():
            with self.subTest(line=line):
                msg = self.refused(R.read, self.runtime("P\t" + sk, line))
                self.assertIn("line 3", msg)
                self.assertIn(why, msg)
                self.assertIn("nothing was changed", msg)

    def test_a_shared_manifest_holds_its_slots_its_data_and_their_parents(self):
        data, cmd = os.path.join(self.home, ".local/share/qargi"), os.path.join(self.home, ".local/bin/qargi")
        man = os.path.join(self.home, ".local/share/man/man1/qargi.1")
        hdr = ["kind=shared", "data=" + data, "slot=" + cmd, "slot=" + man]
        good = ["L\t%s\t/x/bin/qargi" % cmd, "C\t" + man, "C\t" + data, "d\t%s/lib" % data, "f\t%s/lib/a.py" % data,
                "P\t" + os.path.join(self.home, ".local"), "c\t" + self.conf, "c\t" + os.path.dirname(self.conf)]
        self.assertEqual(len(R.read(self.write_raw("shared.manifest", hdr, *good)).lines), len(good))
        for line in ("L\t%s/.bashrc\t/x" % self.home, "C\t" + self.home + "/.local/bin/other", "f\t%s/.local/share/x" % self.home,
                     "P\t%s/.cache" % self.home, "c\t%s/other" % self.t, "c\t%s/sub" % self.conf):
            with self.subTest(line=line):
                self.refused(R.read, self.write_raw("shared.manifest", hdr, line))

    def test_the_header_must_fit_the_file_and_its_kind(self):
        sk = self.sk("codex")
        cases = [("runtime-codex.manifest", ["kind=runtime", "name=claude-code", "root=" + sk]),
                 ("runtime-codex.manifest", ["kind=runtime", "name=codex"]),
                 ("runtime-codex.manifest", ["kind=runtime", "name=codex", "root=/"]),
                 ("runtime-codex.manifest", ["kind=shared", "data=/a/qargi", "slot=/a/qargi"]),
                 ("shared.manifest", ["kind=shared", "data=/a/other", "slot=/a/bin/qargi"]),
                 ("shared.manifest", ["kind=shared", "data=/a/qargi", "slot=/a/bin/rm"]),
                 ("project-1-codex.manifest", ["kind=project", "name=codex", "project=/p", "root=/q/.agents/skills"]),
                 ("runtime-codex.manifest", ["kind=runtime", "name=codex", "root=" + sk, "colour=red"])]
        for name, hdr in cases:
            with self.subTest(name=name, hdr=hdr):
                self.refused(R.read, self.write_raw(name, hdr))
        spit(os.path.join(self.rdir, "runtime-x.manifest"), "L\t/a/qargi-x\t/b\n")
        self.assertIn("not an install manifest", self.refused(R.read, os.path.join(self.rdir, "runtime-x.manifest")))
        spit(os.path.join(self.rdir, "runtime-y.manifest"), "#qargi-manifest\t2\tkind=runtime\tname=y\troot=/a/skills")
        self.assertIn("not complete", self.refused(R.read, os.path.join(self.rdir, "runtime-y.manifest")))

    def test_a_project_manifest_stays_inside_its_project(self):
        p = os.path.join(self.t, "proj")
        root = p + "/.agents/skills"
        hdr = ["kind=project", "name=codex", "project=" + p, "root=" + root]
        ok = self.write_raw("project-7-codex.manifest", hdr, "P\t%s/.agents" % p, "L\t%s/qargi-task\t/x" % root, "c\t" + self.conf)
        self.assertEqual(R.excludes(ok), ["/.agents/skills/qargi-task"])
        self.refused(R.read, self.write_raw("project-7-codex.manifest", hdr, "P\t" + p))

    def test_a_manifest_that_is_a_link_is_not_read(self):
        real = self.runtime()
        os.rename(real, real + ".real")
        os.symlink(real + ".real", real)
        self.assertIn("not a regular file", self.refused(R.read, real))

    def test_write_is_whole_private_and_refuses_what_could_not_be_read_back(self):
        os.makedirs(self.rdir)
        h = {"kind": "runtime", "name": "codex", "root": [self.sk("codex")], "data": [], "slot": []}
        R.write(self.mf("codex"), h, [("P", self.sk("codex"), None), ("P", self.sk("codex"), None)])
        self.assertEqual(stat.S_IMODE(os.stat(self.mf("codex")).st_mode), 0o600)
        self.assertEqual(slurp(self.mf("codex")).count("\n"), 2, "a line is written once")
        before = slurp(self.mf("codex"))
        self.refused(R.write, self.mf("codex"), h, [("f", "/etc/passwd", None)])
        self.assertEqual(slurp(self.mf("codex")), before, "a refused write leaves the record as it was")
        self.assertEqual([n for n in os.listdir(self.rdir) if n.endswith(".tmp")], [], "and no temporary file")


class Writer(Base):
    """write_whole keeps the replaced record's owner, group, mode and ACL, or refuses the write."""

    def setUp(self):
        super().setUp()
        os.makedirs(self.rdir)
        self.f = os.path.join(self.rdir, "install.json")
        R.write_whole(self.f, "one\n")

    def test_the_temporary_file_has_the_qargi_prefix_in_the_records_directory(self):
        made = []
        real = tempfile.mkstemp

        def spy(*a, **k):
            made.append((k.get("prefix"), k.get("dir")))
            return real(*a, **k)
        with mock.patch("tempfile.mkstemp", side_effect=spy):
            R.write_whole(self.f, "two\n")
        self.assertEqual(made, [(".qargi-", self.rdir)])
        self.assertEqual(slurp(self.f), "two\n")

    def test_a_new_record_is_mode_600_and_a_rewrite_keeps_the_mode_of_the_one_it_replaces(self):
        self.assertEqual(stat.S_IMODE(os.stat(self.f).st_mode), 0o600)
        os.chmod(self.f, 0o640)
        R.write_whole(self.f, "two\n")
        self.assertEqual((slurp(self.f), stat.S_IMODE(os.stat(self.f).st_mode)), ("two\n", 0o640))

    def test_a_rewrite_keeps_the_access_acl(self):
        if not shutil.which("setfacl") or subprocess.run(["setfacl", "-m", "u:65534:rw,g::---,m::rw", self.f], capture_output=True).returncode:
            self.skipTest("setfacl is missing, or the file system has no ACLs")
        acl = os.getxattr(self.f, "system.posix_acl_access")
        R.write_whole(self.f, "two\n")
        self.assertEqual((slurp(self.f), os.getxattr(self.f, "system.posix_acl_access")), ("two\n", acl))

    def test_metadata_it_cannot_keep_refuses_the_write_and_leaves_no_temporary_file(self):
        with mock.patch.object(R.RL, "keep_metadata", side_effect=PermissionError(1, "its owner cannot be kept")):
            with self.assertRaises(PermissionError):
                R.write_whole(self.f, "two\n")
        self.assertEqual(slurp(self.f), "one\n")
        self.assertEqual(sorted(os.listdir(self.rdir)), ["install.json"])


class Apply(Base):
    def test_install_records_then_links_and_a_second_run_changes_nothing(self):
        self.apply(self.plan())
        sk = self.sk()
        for s in SKILLS:
            self.assertEqual(os.readlink(os.path.join(sk, s)), os.path.join(self.tool, "skills", s))
        m = R.read(self.mf())
        self.assertIn(("P", sk, None), m.lines)
        self.assertIn(("P", os.path.dirname(sk), None), m.lines)
        self.assertEqual(stat.S_IMODE(os.stat(self.rdir).st_mode), 0o700)
        snap, text = self.snapshot(sk), slurp(self.mf())
        self.apply(self.plan())
        self.assertEqual(self.snapshot(sk), snap, "a link already pointing at its target is left as it is (same inode)")
        self.assertEqual(slurp(self.mf()), text, "and the record is the same, the directories the first run made included")

    def test_the_complete_manifest_is_written_before_anything_changes(self):
        seen = []
        real = R.os.symlink

        def spy(t, p):
            seen.append(R.read(self.mf()).paths())
            real(t, p)
        with mock.patch.object(R.os, "symlink", spy):
            self.apply(self.plan())
        want = {os.path.join(self.sk(), s) for s in SKILLS}
        self.assertTrue(seen and all(want <= s for s in seen), "every link is recorded before the first is made")

    def test_an_interrupted_install_leaves_a_record_the_next_run_converges_from(self):
        calls = []
        real = R.os.symlink

        def crash(t, p):
            if calls:
                raise KeyboardInterrupt
            calls.append(p)
            real(t, p)
        with mock.patch.object(R.os, "symlink", crash), self.assertRaises(KeyboardInterrupt):
            self.apply(self.plan())
        self.assertTrue(os.path.islink(calls[0]))
        self.assertIn(calls[0], R.read(self.mf()).paths(), "what was made is recorded")
        self.apply(self.plan())
        before = self.snapshot(self.sk())
        with mock.patch.object(R, "run", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.apply(self.plan(copy=True))
        kinds = {(k, os.path.basename(p)) for k, p, _ in R.read(self.mf()).lines}
        self.assertTrue({("L", "qargi-task"), ("C", "qargi-task"), ("f", "ref.md")} <= kinds, kinds)
        self.assertNotEqual(self.snapshot(self.sk()), before)
        self.apply(self.plan(copy=True))
        m = R.read(self.mf())
        self.assertNotIn("L", {k for k, _, _ in m.lines}, "the converged record lists what is there, no more")
        self.assertTrue(os.path.isfile(os.path.join(self.sk(), "qargi-task", "ref.md")))
        R.uninstall(self.conf, [self.mf()], True, lambda _: None, self.kept)
        self.assertFalse(os.path.lexists(os.path.dirname(self.sk())), "and an uninstall then leaves nothing")

    def test_nothing_unrecorded_is_replaced_without_force(self):
        sk = self.sk()
        os.makedirs(os.path.join(sk, "qargi-task"))
        spit(os.path.join(sk, "qargi-task", "mine.md"), "mine\n")
        os.symlink("/elsewhere", os.path.join(sk, "qargi-flow"))
        snap = self.snapshot(sk)
        msg = self.refused(self.apply, self.plan())
        self.assertIn("refusing to replace", msg)
        self.assertEqual(self.snapshot(sk), snap)
        self.assertFalse(os.path.exists(self.rdir), "a refused install records nothing")
        os.rename(os.path.join(sk, "qargi-task"), os.path.join(self.t, "mine"))
        self.assertIn("a link to /elsewhere that no install recorded (use --force)", self.refused(self.apply, self.plan()))
        self.apply(self.plan(), force=True)
        self.assertEqual(os.readlink(os.path.join(sk, "qargi-flow")), os.path.join(self.tool, "skills", "qargi-flow"))

    def test_a_recorded_link_replaced_by_a_file_or_a_directory_is_yours_and_nothing_changes(self):
        self.apply(self.plan("codex"))
        self.apply(self.plan())
        moved = os.path.join(self.t, "moved")
        subprocess.run(["cp", "-r", self.tool, moved], check=True)
        again = (self.plan("codex") + self.plan()).replace(self.tool, moved)     # one run: codex first, then claude-code, from a moved tool
        task, flow = os.path.join(self.sk(), "qargi-task"), os.path.join(self.sk(), "qargi-flow")
        os.unlink(task)
        spit(task, "#!/bin/sh\nexec mine\n")
        os.unlink(flow)
        os.mkdir(flow)
        snap, recs = self.snapshot(self.home), {n: slurp(os.path.join(self.rdir, n)) for n in os.listdir(self.rdir)}
        for _ in range(2):
            msg = self.refused(self.apply, again)
            self.assertIn("refusing to replace %s: the install recorded a link there and it is now a file, which is yours" % task, msg)
            self.assertIn("nothing was changed: move it aside and install again, or install with --force", msg)
            self.assertNotIn("run the install again", msg)
            self.assertEqual(self.snapshot(self.home), snap, "the codex part before it is not touched either")
            self.assertEqual({n: slurp(os.path.join(self.rdir, n)) for n in os.listdir(self.rdir)}, recs)
        os.rename(task, os.path.join(self.t, "wrapper"))
        self.assertIn("%s: the install recorded a link there and it is now a directory" % flow, self.refused(self.apply, again))
        os.rmdir(flow)
        self.apply(again)
        self.assertEqual(os.readlink(task), os.path.join(moved, "skills", "qargi-task"))
        self.assertEqual(os.readlink(os.path.join(self.sk("codex"), "qargi-task")), os.path.join(moved, "skills", "qargi-task"))

    def test_a_link_to_the_target_is_adopted_as_it_is(self):
        sk = self.sk()
        os.makedirs(sk)
        p = os.path.join(sk, "qargi-task")
        os.symlink(os.path.join(self.tool, "skills", "qargi-task"), p)
        ino = os.lstat(p).st_ino
        self.apply(self.plan())
        self.assertEqual(os.lstat(p).st_ino, ino)
        self.assertIn(("L", p, os.path.join(self.tool, "skills", "qargi-task")), R.read(self.mf()).lines)

    def test_a_copied_skill_with_a_file_of_yours_is_not_ours(self):
        self.apply(self.plan(copy=True))
        sk = self.sk()
        self.apply(self.plan(copy=True))
        os.makedirs(os.path.join(sk, "qargi-task", "__pycache__"))
        self.apply(self.plan(copy=True))
        spit(os.path.join(sk, "qargi-task", "notes.md"), "mine\n")
        self.assertIn("refusing to replace existing %s/qargi-task" % sk, self.refused(self.apply, self.plan(copy=True)))

    def test_one_skills_directory_holds_one_runtime(self):
        self.apply(self.plan())
        os.makedirs(os.path.join(self.home, ".codex"))
        os.symlink(self.sk(), self.sk("codex"))
        msg = self.refused(self.apply, self.plan("codex"))
        self.assertIn("one skills directory holds the skills of one runtime", msg)
        self.assertFalse(os.path.exists(self.mf("codex")))

    def test_a_refresh_that_moves_the_skills_directory_cleans_the_old_one(self):
        self.apply(self.plan())
        new = os.path.join(self.home, ".alt", "skills")
        self.apply(self.plan(root=new))
        self.assertFalse(os.path.lexists(os.path.join(self.home, ".claude")), "the old directory the install made is gone")
        self.assertEqual(R.read(self.mf()).header["root"], [new])

    def test_a_plan_is_checked(self):
        for text in ("L\t/a/qargi-x\t/b\n", "M\t/elsewhere/runtime-x.manifest\tkind=runtime\tname=x\troot=/a/skills\n",
                     "M\t%s\tkind=runtime\tname=claude-code\troot=%s\nX\t/a\n" % (self.mf(), self.sk()),
                     "M\t%s\tkind=runtime\tname=claude-code\troot=%s\nC\t%s/qargi-x\t/src\t../x\n" % (self.mf(), self.sk(), self.sk()),
                     "M\t%s\tkind=runtime\tname=claude-code\troot=%s\nC\t%s/qargi-x\t/src\ta/../../x\n" % (self.mf(), self.sk(), self.sk()),
                     "M\t%s\tkind=runtime\tname=claude-code\troot=%s\nC\t%s/qargi-x\t/src\t/x\n" % (self.mf(), self.sk(), self.sk())):
            with self.subTest(text=text):
                self.refused(self.apply, text)
        self.assertFalse(os.path.exists(self.rdir))


class Remove(Base):
    def test_uninstall_removes_what_is_listed_keeps_the_rest_and_leaves_no_record(self):
        made = os.path.join(self.t, "made")
        conf = os.path.join(made, "config")
        os.makedirs(conf)
        self.conf, self.rdir = conf, os.path.join(conf, "install.d")
        proj = os.path.join(self.t, "proj")
        sk, pm = os.path.join(proj, ".claude", "skills"), os.path.join(self.rdir, "project-9-claude-code.manifest")
        os.makedirs(proj)
        self.apply(self.plan(root=sk).replace("M\t%s\tkind=runtime\tname=claude-code\t" % self.mf(),
                                              "M\t%s\tkind=project\tname=claude-code\tproject=%s\t" % (pm, proj))
                   + "c\t%s\nc\t%s\n" % (conf, made))
        spit(os.path.join(conf, "install.lock"), "")
        os.unlink(os.path.join(sk, "qargi-flow"))
        os.symlink("/mine", os.path.join(sk, "qargi-flow"))
        said = []
        self.assertEqual(R.excludes(pm), ["/.claude/skills/" + s for s in SKILLS])
        R.uninstall(conf, [pm], False, said.append, self.kept)
        self.assertEqual(os.readlink(os.path.join(sk, "qargi-flow")), "/mine")
        self.assertFalse(os.path.lexists(os.path.join(sk, "qargi-task")))
        self.assertIn("kept %s/qargi-flow (a link to /mine, not the one the install made)" % sk, said)
        self.assertFalse(os.path.exists(made), "the record, its directory, the lock and the empty configuration directories it made go")

    def test_uninstall_checks_every_record_before_it_removes_anything(self):
        self.apply(self.plan())
        self.apply(self.plan("codex"))
        with open(self.mf("codex"), "a") as f:
            f.write("f\t/etc/passwd\n")
        snap = self.snapshot(self.home)
        self.refused(R.uninstall, self.conf, [self.mf(), self.mf("codex")], False, print, self.kept)
        self.assertEqual(self.snapshot(self.home), snap)
        self.assertTrue(os.path.isfile(self.mf()))

    def test_a_link_inside_a_copy_is_not_followed(self):
        spit(os.path.join(self.tool, "skills", "qargi-task", "lib", "x.py"), "tool\n")
        self.apply(self.plan(copy=True))
        sk, dev = self.sk(), os.path.join(self.t, "dev")
        for d in ("lib", "flow"):
            spit(os.path.join(dev, d, "x.py"), "dev\n")
            spit(os.path.join(dev, d, "SKILL.md"), "dev\n")
            spit(os.path.join(dev, d, "__pycache__", "x.pyc"), "dev\n")
        lib = os.path.join(sk, "qargi-task", "lib")
        subprocess.run(["rm", "-rf", lib], check=True)
        os.symlink(os.path.join(dev, "lib"), lib)
        flow = os.path.join(sk, "qargi-flow")
        subprocess.run(["rm", "-rf", flow], check=True)
        os.symlink(os.path.join(dev, "flow"), flow)
        snap, devsnap = self.snapshot(self.home), self.snapshot(dev)
        self.assertIn("refusing to replace existing %s/qargi-task" % sk, self.refused(self.apply, self.plan(copy=True)))
        self.assertEqual(self.snapshot(self.home), snap, "a refresh refuses before it changes anything")
        said = []
        R.uninstall(self.conf, [self.mf()], False, said.append, self.kept)
        self.assertEqual(self.snapshot(dev), devsnap, "nothing is removed through the links, the bytecode there included")
        self.assertIn("kept what the record lists under %s (a link now, not the directory the install made; not followed)" % lib, said)
        self.assertTrue(os.path.islink(lib))
        self.assertEqual(os.readlink(flow), os.path.join(dev, "flow"), "a link of yours in the place of a copied skill is kept")
        self.assertIn("kept %s (it is not what the install wrote)" % flow, said)
        os.unlink(flow)
        self.assertFalse(os.path.lexists(os.path.join(sk, "qargi-task", "SKILL.md")), "what is not below a link goes")
        os.unlink(lib)
        os.rmdir(os.path.join(sk, "qargi-task"))
        self.apply(self.plan(copy=True))
        subprocess.run(["rm", "-rf", lib], check=True)
        os.symlink(os.path.join(dev, "lib"), lib)
        self.apply(self.plan(copy=True), force=True)
        self.assertEqual(self.snapshot(dev), devsnap, "and --force replaces the copy without following the link")

    def test_the_bytecode_inside_a_copied_directory_goes_with_it(self):
        self.apply(self.plan(copy=True))
        pyc = os.path.join(self.sk(), "qargi-task", "__pycache__")
        spit(os.path.join(pyc, "x.pyc"), "")
        R.uninstall(self.conf, [self.mf()], False, lambda _: None, self.kept)
        self.assertFalse(os.path.lexists(self.sk()))


class Edited(Base):
    """A copied file is removed only while it is what the install wrote; an edited one is kept and named."""

    def setUp(self):
        super().setUp()
        self.data = os.path.join(self.home, ".local", "share", "qargi")
        self.man = os.path.join(self.home, ".local", "share", "man", "man1", "qargi.1")
        self.shared = os.path.join(self.rdir, "shared.manifest")
        self.task = os.path.join(self.sk(), "qargi-task")
        self.ref = os.path.join(self.task, "ref.md")
        spit(os.path.join(self.tool, "man", "qargi.1"), "manual\n")

    def install(self, force=False, copy=True, root=None):
        """What the install prints."""
        shared = "M\t%s\tkind=shared\tdata=%s\tslot=%s\nD\t%s\nD\t%s\n" % (self.shared, self.data, self.man, os.path.dirname(self.man), os.path.dirname(self.data))
        if copy:
            shared += "C\t%s\t%s\tskills\tman\nC\t%s\t%s/man/qargi.1\n" % (self.data, self.tool, self.man, self.tool)
        else:
            shared += "L\t%s\t%s/man/qargi.1\n" % (self.man, self.tool)
        out = io.StringIO()
        with redirect_stdout(out):
            self.apply(shared + self.plan(copy=copy, root=root), force)
            R.record(self.conf, self.data if copy else self.tool, "1", "copy" if copy else "link")
        return out.getvalue().splitlines()

    def uninstall(self, *files):
        said = []
        R.uninstall(self.conf, list(files or (self.mf(), self.shared)), not files, said.append, self.kept)
        return said

    def strip_digests(self):
        """The records as a version without digests wrote them."""
        for f in (self.mf(), self.shared):
            rows = [r.split("\t") for r in slurp(f).splitlines()]
            spit(f, "".join("\t".join(r[:2] if r[0] in ("f", "C") else r) + "\n" for r in rows))

    def test_an_edited_file_is_kept_and_named_and_its_directory_stays(self):
        self.install()
        tool = os.path.join(self.data, "skills", "qargi-flow", "SKILL.md")
        for p in (self.ref, self.man, tool):
            spit(p, "mine\n")
        said = self.uninstall()
        for p in (self.ref, self.man, tool):
            self.assertEqual(slurp(p), "mine\n")
            self.assertIn("kept %s (it is not what the install wrote)" % p, said)
        self.assertEqual(os.listdir(self.task), ["ref.md"], "the files as installed go")
        self.assertFalse(os.path.lexists(os.path.join(self.sk(), "qargi-flow")))

    def test_a_link_in_the_place_of_a_file_is_kept(self):
        self.install()
        os.unlink(self.ref)
        os.symlink("/mine", self.ref)
        self.assertIn("kept %s (it is not what the install wrote)" % self.ref, self.uninstall())
        self.assertEqual(os.readlink(self.ref), "/mine")

    def test_the_uninstall_of_one_runtime_keeps_an_edited_file(self):
        self.install()
        spit(self.ref, "mine\n")
        self.assertIn("kept %s (it is not what the install wrote)" % self.ref, self.uninstall(self.mf()))
        self.assertEqual(slurp(self.ref), "mine\n")
        self.assertTrue(os.path.isfile(self.man))

    def test_an_untouched_copy_goes_without_a_word_about_comparison(self):
        self.install()
        said = self.uninstall()
        self.assertFalse([x for x in said if "kept" in x or "compar" in x], said)
        self.assertEqual([p for p in R.tree(self.home) if os.path.isfile(p)], [])

    def test_a_record_without_digests_is_compared_with_the_tool_copy(self):
        self.install()
        self.strip_digests()
        spit(self.ref, "mine\n")
        spit(self.man, "mine\n")
        said = self.uninstall()
        for p in (self.ref, self.man):
            self.assertEqual(slurp(p), "mine\n")
            self.assertIn("kept %s (it is not what the install wrote)" % p, said)
        self.assertFalse(os.path.lexists(self.data))
        run, files = self.saved()
        self.assertEqual([x for x in said if "compar" in x],
                         ["removed 4 files of %s that could not be compared, since the record has no digests; saved: %s%s" % (self.data, run, self.data)])
        self.assertEqual((len(files), files[os.path.join(self.data, "man", "qargi.1")]), (4, "manual\n"))

    def test_a_record_without_digests_and_no_tool_copy_saves_what_was_not_compared(self):
        self.install()
        self.strip_digests()
        R.record(self.conf, self.tool, "1", "link")
        spit(self.ref, "mine\n")
        said = self.uninstall(self.mf())
        self.assertFalse(os.path.lexists(self.task))
        run, files = self.saved()
        self.assertEqual(files[self.ref], "mine\n")
        self.assertIn("removed 2 files of %s that could not be compared, since the record has no digests; saved: %s%s" % (self.task, run, self.task), said)

    def test_what_this_qargi_ships_is_not_saved_as_not_compared(self):
        self.install()
        self.strip_digests()
        spit(self.ref, "mine\n")
        R.record(self.conf, self.tool, "1", "link")
        with mock.patch.object(R, "TOOL", self.tool):
            self.uninstall()
        self.assertEqual(self.saved()[1], {self.ref: "mine\n"})
        self.assertFalse(os.path.lexists(self.task) or os.path.lexists(self.data))

    def test_an_edited_file_of_the_running_tool_copy_is_not_compared_with_itself(self):
        self.install()
        self.strip_digests()
        tool = os.path.join(self.data, "skills", "qargi-task", "ref.md")
        spit(tool, "mine\n")
        with mock.patch.object(R, "TOOL", self.data):
            self.uninstall()
        self.assertEqual(self.saved()[1][tool], "mine\n")

    def test_a_refresh_that_leaves_a_copy_saves_what_was_not_compared(self):
        self.install()
        self.strip_digests()
        R.record(self.conf, self.tool, "1", "link")
        spit(self.ref, "mine\n")
        listed = []
        alt = os.path.join(self.home, ".alt", "skills")
        R.apply(self.conf, self.plan(copy=True, root=alt), False, self.kept, listed.append)
        self.assertIn("would save your version of %s below %s" % (self.ref, self.kept), listed)
        self.install(root=alt)
        self.assertEqual(self.saved()[1][self.ref], "mine\n")
        self.assertFalse(os.path.lexists(self.ref))

    def test_not_compared_files_that_cannot_be_saved_are_not_removed(self):
        self.install()
        self.strip_digests()
        spit(self.kept, "")
        snap = self.snapshot(self.home)
        self.assertIn("nothing was replaced or removed", self.refused(self.uninstall))
        self.assertEqual(self.snapshot(self.home), snap)

    def test_an_unreadable_file_stops_the_run_with_a_way_out(self):
        if os.geteuid() == 0:
            self.skipTest("running as root")
        self.install()
        os.chmod(self.ref, 0)
        snap = self.snapshot(self.home, self.conf)
        for run in (self.install, lambda: self.install(force=True), self.uninstall):
            msg = self.refused(run)
            for part in ("cannot read " + self.ref, "nothing was changed", "make it readable for you or move it aside"):
                self.assertIn(part, msg)
        self.assertEqual(self.snapshot(self.home, self.conf), snap)

    def test_the_compiled_files_of_an_install_go_and_no_others(self):
        tool = os.path.join(self.t, "tool")
        cache = os.path.join(tool, "lib", "__pycache__")
        at = lambda n: os.path.join(cache, "%s.%s.pyc" % (n, sys.implementation.cache_tag))
        for n in "abcde":
            spit(os.path.join(tool, "lib", n + ".py"), "x = 1\n")
        spit(at("a"), "there before\n")
        os.makedirs(R.records_dir(self.conf))
        self.assertTrue(R.compile_tool(self.conf, tool, True))
        self.assertEqual(sorted(R.compiled_record(self.conf)), [at(n) for n in "bcde"])
        self.assertTrue(R.compile_tool(self.conf, tool, True))     # a second install has nothing to compile and forgets nothing
        self.assertEqual(len(R.compiled_record(self.conf)), 4)
        spit(at("b"), "changed\n")
        os.utime(os.path.join(tool, "lib", "c.py"), (1, 1))        # its source moved on: still what the install wrote
        os.unlink(at("d"))
        os.symlink(at("a"), at("d"))
        R.remove_compiled(self.conf)
        self.assertEqual(sorted(os.listdir(cache)), [os.path.basename(at(n)) for n in "abd"])
        self.assertFalse(os.path.exists(os.path.join(R.records_dir(self.conf), ".compiled")))

    def test_a_compile_or_an_uninstall_that_is_cut_off_leaves_no_compiled_file_for_good(self):
        tool = os.path.join(self.t, "tool")
        cache = os.path.join(tool, "lib", "__pycache__")
        for n in "ab":
            spit(os.path.join(tool, "lib", n + ".py"), "x = 1\n")
        spit(os.path.join(cache, "mine.cpython-1.pyc"), "mine\n")
        real = subprocess.run
        self.install()

        def cut(*args, **more):
            real(*args, **more)
            raise KeyboardInterrupt
        with mock.patch.object(R.subprocess, "run", side_effect=cut), self.assertRaises(KeyboardInterrupt):
            R.compile_tool(self.conf, tool, True)
        self.assertEqual(len(os.listdir(cache)), 3)
        first = R.compiled_record(self.conf)
        self.assertEqual(set(first.values()), {R.NOT_YET})
        self.assertTrue(R.compile_tool(self.conf, tool, True))              # the next install takes them for its own
        self.assertEqual({p: R.digest(p) for p in first}, R.compiled_record(self.conf))
        with mock.patch.object(R, "remove", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.uninstall()
        self.assertEqual(os.listdir(cache), ["mine.cpython-1.pyc"])
        self.uninstall()
        self.assertFalse(os.path.lexists(self.rdir))

    def test_a_module_that_is_gone_after_a_cut_off_compile_stops_no_later_one(self):
        tool = os.path.join(self.t, "tool")
        for n in "ab":
            spit(os.path.join(tool, "lib", n + ".py"), "x = 1\n")
        os.makedirs(R.records_dir(self.conf))
        real = subprocess.run

        def cut(*args, **more):
            real(*args, **more)
            raise KeyboardInterrupt
        with mock.patch.object(R.subprocess, "run", side_effect=cut), self.assertRaises(KeyboardInterrupt):
            R.compile_tool(self.conf, tool, True)
        os.unlink(os.path.join(tool, "lib", "b.py"))
        for _ in range(2):
            self.assertTrue(R.compile_tool(self.conf, tool, True))
        a = os.path.join(tool, "lib", "__pycache__", "a.%s.pyc" % sys.implementation.cache_tag)
        self.assertEqual(R.compiled_record(self.conf)[a], R.digest(a))
        R.remove_compiled(self.conf)
        self.assertFalse(os.path.exists(a))

    def test_a_compile_that_writes_nothing_leaves_no_record(self):
        tool = os.path.join(self.t, "tool")
        spit(os.path.join(tool, "lib", "a.py"), "x = 1\n")
        os.makedirs(R.records_dir(self.conf))
        with mock.patch.object(R.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)):
            self.assertFalse(R.compile_tool(self.conf, tool, True))
        self.assertEqual(os.listdir(R.records_dir(self.conf)), [])

    def test_a_broken_line_of_the_compiled_files_names_no_other_file(self):
        mine = os.path.join(self.t, "mine.txt")
        spit(mine, "mine\n")
        os.makedirs(R.records_dir(self.conf))
        spit(os.path.join(R.records_dir(self.conf), ".compiled"), "%s\t%s\nnot a line\n%s\t../x.pyc\n" % (R.digest(mine), mine, R.digest(mine)))
        self.assertEqual(R.compiled_record(self.conf), {})
        R.remove_compiled(self.conf)
        self.assertTrue(os.path.exists(mine))

    def test_a_refusal_that_cannot_be_printed_ends_with_1(self):
        r, w = os.pipe()
        os.close(r)
        try:
            p = subprocess.run([sys.executable, "-I", "-B", R.__file__, "apply", "--conf", self.conf, "--kept", self.kept], input=b"no plan\n", stdout=w, stderr=w)
        finally:
            os.close(w)
        self.assertEqual(p.returncode, 1)

    def fails_to_print(self, err=OSError(32, "Broken pipe")):
        """A standard output and error that take nothing."""
        class Shut(io.StringIO):
            def write(self, text):
                raise err

            def fileno(self):
                return os.open(os.devnull, os.O_WRONLY)
        return redirect_stdout(Shut()), redirect_stderr(Shut())

    def test_an_output_that_takes_nothing_does_not_stop_a_refresh_or_an_uninstall(self):
        self.install()
        spit(self.ref, "mine\n")
        plan = self.plan(copy=True)
        out, err = self.fails_to_print()
        with out, err:
            self.apply(plan)
        self.assertEqual((slurp(self.ref), self.saved()[1]), ("ref\n", {self.ref: "mine\n"}))
        self.assertNotIn("unfinished", R.read(self.mf()).header)
        with out, err:
            self.assertEqual(R.main(["uninstall", "--conf", self.conf, "--kept", self.kept, "--drop-record", self.mf(), self.shared]), 0)
        self.assertFalse(os.path.lexists(self.task) or os.path.lexists(self.rdir))

    def test_a_file_name_that_is_no_text_is_printed(self):
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="utf-8")
        R.told("kept " + os.fsdecode(b"/a\xff"), out)
        self.assertEqual(raw.getvalue(), b"kept /a\\udcff\n")

    def test_the_place_of_the_saved_copy_is_said_before_anything_is_removed(self):
        self.install()
        spit(self.ref, "mine\n")
        err = io.StringIO()
        with redirect_stderr(err), mock.patch.object(R, "remove", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.install()
        run = self.saved()[0]
        self.assertIn("below %s\n" % run, err.getvalue())
        err = io.StringIO()
        with redirect_stderr(err):
            self.install()
        self.assertIn("an earlier install did not finish; the newest copies saved of your files are below " + run, err.getvalue())

    def test_qargis_own_directories_inside_what_is_replaced_or_removed_refuse_the_run(self):
        self.install()
        spit(self.ref, "mine\n")
        inside, link = os.path.join(self.data, "state"), os.path.join(self.t, "elsewhere")
        os.makedirs(os.path.join(inside, "install-kept"))
        spit(os.path.join(inside, "sessions.json"), "{}")
        os.symlink(inside, link)
        os.makedirs(os.path.join(self.t, "st"))
        os.symlink(os.path.join(inside, "install-kept"), os.path.join(self.t, "st", "install-kept"))
        snap = self.snapshot(self.home, self.conf)
        for state, what in ((inside, "state directory"), (link, "state directory"), (os.path.join(self.t, "st"), "directory for saved copies")):
            self.kept = os.path.join(state, "install-kept")
            for run in (self.install, lambda: self.install(force=True), lambda: self.install(copy=False), self.uninstall):
                with self.subTest(state=state):
                    msg = self.refused(run)
                    for part in ("the %s %s" % (what, state), "at or below %s," % self.data, "nothing was changed", "QARGI_STATE"):
                        self.assertIn(part, msg)
                    self.assertEqual(self.snapshot(self.home, self.conf), snap)
        self.kept = os.path.join(self.t, "state", "install-kept")
        self.install(force=True)
        self.assertEqual(slurp(self.saved()[0] + os.path.join(inside, "sessions.json")), "{}")

    def test_a_configuration_directory_reached_through_a_replaced_link_refuses_the_run(self):
        real = os.path.join(self.t, "real")
        os.makedirs(os.path.join(real, "config"))
        os.makedirs(os.path.dirname(self.data))
        os.symlink(real, self.data)
        self.conf = os.path.join(self.data, "config")
        self.rdir = os.path.join(self.conf, "install.d")
        self.shared = os.path.join(self.rdir, "shared.manifest")
        msg = self.refused(self.install, True)
        self.assertIn("the configuration directory %s lies at or below %s," % (self.conf, self.data), msg)
        self.assertIn("QARGI_CONF", msg)
        self.assertEqual((os.readlink(self.data), os.listdir(self.conf)), (real, []))

    def saved(self):
        """What the last run saved: its directory, and {the original path: the content, or ("link", target)}."""
        runs = sorted((os.path.join(self.kept, n) for n in (os.listdir(self.kept) if os.path.isdir(self.kept) else [])), key=lambda p: os.stat(p).st_ctime_ns)
        if not runs:
            return None, {}
        return runs[-1], {p[len(runs[-1]):]: ("link", os.readlink(p)) if os.path.islink(p) else slurp(p)
                          for p in R.tree(runs[-1]) if os.path.islink(p) or os.path.isfile(p)}

    def test_a_refresh_and_force_save_your_version_and_then_replace_the_file(self):
        self.install()
        for n, force in enumerate((True, False), 1):
            spit(self.ref, "mine %d\n" % n)
            os.chmod(self.ref, 0o751)
            said = self.install(force)
            run, files = self.saved()
            self.assertEqual(files, {self.ref: "mine %d\n" % n})
            self.assertEqual(said, ["replaced %s (it was not what the install wrote); your version is saved: %s%s" % (self.ref, run, self.ref)])
            self.assertEqual(slurp(self.ref), "ref\n")
            self.assertEqual(stat.S_IMODE(os.stat(run + self.ref).st_mode), 0o751)
            d = os.path.dirname(run + self.ref)
            while d != os.path.dirname(self.kept):
                self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700, d)
                d = os.path.dirname(d)
        self.assertEqual(self.install(), [])
        self.assertEqual(len(os.listdir(self.kept)), 2)

    def test_an_edit_that_is_what_the_new_version_holds_is_not_saved(self):
        self.install()
        spit(self.ref, "ref 2\n")
        spit(os.path.join(self.tool, "skills", "qargi-task", "ref.md"), "ref 2\n")
        self.assertEqual(self.install(), [])
        self.assertFalse(os.path.lexists(self.kept))

    def test_force_saves_what_no_install_wrote(self):
        notes, flow = os.path.join(self.task, "sub", "notes.md"), os.path.join(self.sk(), "qargi-flow")
        spit(notes, "mine\n")
        spit(flow, "a file\n")
        said = self.install(force=True)
        run, files = self.saved()
        self.assertEqual(files, {notes: "mine\n", flow: "a file\n"})
        self.assertEqual(sorted(said), ["replaced %s (it held what no install wrote); that is saved: %s%s" % (p, run, p) for p in (flow, self.task)])
        self.assertFalse(os.path.lexists(notes))

    def test_a_version_that_cannot_be_saved_is_not_replaced(self):
        self.install()
        spit(self.ref, "mine\n")
        records = slurp(self.mf())
        os.makedirs(os.path.dirname(self.kept))
        for name in ("a file is in the way", "not writable"):
            for force in (False, True):
                with self.subTest(name, force=force):
                    if name == "not writable":
                        if os.geteuid() == 0:
                            self.skipTest("running as root")
                        if os.path.lexists(self.kept):
                            os.unlink(self.kept)
                        os.chmod(os.path.dirname(self.kept), 0o500)
                    else:
                        spit(self.kept, "")
                    snap = self.snapshot(self.home)
                    msg = self.refused(self.install, force)
                    self.assertIn("cannot save your version of %s below %s" % (self.ref, self.kept), msg)
                    self.assertIn("nothing was replaced", msg)
                    self.assertEqual((self.snapshot(self.home), slurp(self.ref), slurp(self.mf())), (snap, "mine\n", records))
        os.chmod(os.path.dirname(self.kept), 0o700)

    def test_a_rerun_after_an_interruption_does_not_take_a_half_copied_file_for_yours(self):
        self.install()
        flow = os.path.join(self.sk(), "qargi-flow", "SKILL.md")
        real = R.run

        def half(argv, cwd=None):
            real(argv, cwd)
            if argv[-1] == self.task:
                spit(self.ref, "re")
                raise KeyboardInterrupt
        with mock.patch.object(R, "run", half), self.assertRaises(KeyboardInterrupt):
            self.install()
        spit(os.path.join(self.task, "SKILL.md"), "mine\n")          # edited after the interruption
        said = self.install()
        run, files = self.saved()
        self.assertEqual(files, {os.path.join(self.task, "SKILL.md"): "mine\n"})
        self.assertEqual(len(said), 1)
        self.assertEqual((slurp(self.ref), os.path.isfile(flow)), ("ref\n", True))
        spit(self.ref, "re")                                         # after a finished run the same content is a shortened file of yours
        self.install()
        self.assertEqual(self.saved()[1], {self.ref: "re"})

    def test_a_link_is_saved_as_a_link_and_not_followed(self):
        self.install()
        dev = os.path.join(self.t, "dev")
        spit(os.path.join(dev, "x.md"), "dev\n")
        os.unlink(self.ref)
        os.symlink(os.path.join(dev, "x.md"), self.ref)              # a file of the copy, and a directory beside it
        os.symlink(dev, os.path.join(self.task, "more"))
        snap = self.snapshot(dev)
        self.install(force=True)
        self.assertEqual(self.saved()[1], {self.ref: ("link", os.path.join(dev, "x.md")), os.path.join(self.task, "more"): ("link", dev)})
        self.assertEqual((self.snapshot(dev), slurp(os.path.join(dev, "x.md"))), (snap, "dev\n"))
        self.assertFalse(os.path.islink(self.ref))

    def test_files_that_cannot_be_compared_are_saved_with_one_line(self):
        self.install()
        self.strip_digests()
        R.record(self.conf, self.tool, "1", "link")
        spit(self.ref, "mine\n")
        said = self.install()
        run, files = self.saved()
        self.assertEqual(files, {self.ref: "mine\n"}, "what the new version holds too is not saved")
        self.assertEqual(said, ["replaced 1 file of %s that could not be compared, since the record has no digests; saved: %s%s" % (self.task, run, self.task)])

    def test_a_dry_run_says_what_would_be_saved(self):
        self.install()
        spit(self.ref, "mine\n")
        listed = []
        R.apply(self.conf, self.plan(copy=True), False, self.kept, listed.append)
        self.assertIn("would save your version of %s below %s" % (self.ref, self.kept), listed)
        self.assertFalse(os.path.lexists(self.kept))

    def test_a_refresh_that_leaves_a_copy_keeps_its_edited_files(self):
        self.install()
        spit(self.ref, "mine\n")
        alt = os.path.join(self.home, ".alt", "skills")
        said = self.install(root=alt)                                # the skills directory moved
        self.assertEqual(said, ["kept %s (it is not what the install wrote)" % self.ref])
        self.assertEqual(slurp(self.ref), "mine\n")
        tool = os.path.join(self.data, "skills", "qargi-task", "ref.md")
        spit(tool, "mine\n")
        listed = []
        plan = "M\t%s\tkind=shared\tdata=%s\tslot=%s\nL\t%s\t%s/man/qargi.1\n" % (self.shared, self.data, self.man, self.man, self.tool)
        R.apply(self.conf, plan, False, self.kept, listed.append)
        self.assertNotIn("would remove " + tool, listed)
        self.assertNotIn("would remove " + self.data, listed)
        self.assertIn("would remove " + os.path.join(self.data, "man"), listed)
        self.assertEqual(self.install(copy=False, root=alt), ["kept %s (it is not what the install wrote)" % tool])     # links instead of copies
        self.assertEqual(slurp(tool), "mine\n")

    def test_bytecode_that_was_compiled_again_is_not_taken_for_yours(self):
        pyc = os.path.join("skills", "qargi-task", "__pycache__", "x.pyc")
        spit(os.path.join(self.tool, pyc), "1")
        self.install()
        spit(os.path.join(self.data, pyc), "2")
        self.assertEqual(self.install(), [])
        spit(os.path.join(self.data, pyc), "2")
        self.assertFalse([x for x in self.uninstall() if "kept" in x or "compar" in x])
        self.assertFalse(os.path.lexists(self.data))

    def test_links_of_an_interrupted_install_are_not_taken_for_yours(self):
        self.install(copy=False)
        with mock.patch.object(R, "remove", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.install()
        self.assertFalse([x for x in self.uninstall() if x.startswith("kept")])
        self.assertFalse(os.path.lexists(self.task) or os.path.lexists(self.man))

    def test_an_interrupted_refresh_knows_the_files_of_both_versions(self):
        self.install()
        spit(os.path.join(self.tool, "skills", "qargi-task", "ref.md"), "ref 2\n")
        with mock.patch.object(R, "remove", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.install()
        self.assertFalse([x for x in self.uninstall() if x.startswith("kept")])
        self.assertFalse(os.path.lexists(self.ref))


class Leftovers(Base):
    """Leftovers of an interrupted run or of 0.3.1: temporary manifests are removed; 0.3.1 manifests are never touched."""

    def legacy_files(self):
        user, proj = os.path.join(self.conf, "install.manifest"), os.path.join(self.conf, "project-123.manifest")
        spit(user, "f\t/etc/passwd\n")
        spit(proj, "L\t%s/qargi-task\n" % self.sk())
        return user, proj

    def test_apply_and_uninstall_remove_a_temporary_manifest_unread(self):
        self.apply(self.plan())
        tmp = os.path.join(self.rdir, ".runtime-codex.manifest.x1.tmp")
        spit(tmp, "planted\n")
        self.apply(self.plan("codex"))
        self.assertFalse(os.path.lexists(tmp))
        spit(tmp, "planted\n")
        R.uninstall(self.conf, [self.mf("codex")], False, lambda m: None, self.kept)
        self.assertFalse(os.path.lexists(tmp))
        self.assertEqual(sorted(os.listdir(self.rdir)), ["runtime-claude-code.manifest"])

    def test_a_legacy_install_manifest_and_project_manifest_are_neither_read_nor_removed(self):
        legacy = self.legacy_files()
        before = {p: slurp(p) for p in legacy}
        self.apply(self.plan())
        self.apply(self.plan("codex"))
        self.assertEqual(R.state(self.conf, os.path.join(self.t, "data"), "123"), ["runtime\tclaude-code\t" + self.mf(), "runtime\tcodex\t" + self.mf("codex")])
        self.assertEqual(sorted(os.listdir(self.rdir)), ["runtime-claude-code.manifest", "runtime-codex.manifest"])
        R.uninstall(self.conf, [self.mf("codex"), self.mf()], False, lambda m: None, self.kept)
        self.assertFalse(os.path.lexists(self.rdir), "install.d goes with the last record")
        self.assertEqual({p: slurp(p) for p in legacy}, before, "the legacy files are left as they were")
        self.assertFalse(os.path.lexists(self.sk()))


class Verbs(Base):
    def cli(self, *argv, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(R.sys, "stdin", io.StringIO(stdin)):
            rc = R.main(list(argv))
        return rc, out.getvalue(), err.getvalue()

    def test_state_lists_the_records_and_the_install_json(self):
        self.apply(self.plan())
        self.apply(self.plan("codex"))
        p = os.path.join(self.t, "proj")
        root = p + "/.agents/skills"
        os.makedirs(p)
        pm = os.path.join(self.rdir, "project-42-codex.manifest")
        self.apply("M\t%s\tkind=project\tname=codex\tproject=%s\troot=%s\nD\t%s\n" % (pm, p, root, root))
        rc, out, _ = self.cli("record", "--conf", self.conf, "--tool-root", self.tool, "--version", "0.3.2", "--source", "link")
        self.assertEqual(rc, 0)
        j = json.loads(slurp(os.path.join(self.conf, "install.json")))
        self.assertEqual(sorted(j), ["installed_at", "source", "tool_root", "version"])
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.conf, "install.json")).st_mode), 0o600)
        rc, out, _ = self.cli("state", "--conf", self.conf)
        self.assertEqual(out.splitlines(), ["runtime\tclaude-code\t" + self.mf(), "runtime\tcodex\t" + self.mf("codex"),
                                            "record\t%s\tlink" % self.tool])
        rc, out, _ = self.cli("state", "--conf", self.conf, "--project-key", "42")
        self.assertIn("project\tcodex\t" + pm, out.splitlines())

    def test_a_record_without_source_reads_as_link_or_copy_by_its_tool_root(self):
        data = os.path.join(self.t, "data", "qargi")
        spit(os.path.join(self.conf, "install.json"), json.dumps({"tool_root": data}))
        self.assertEqual(R.state(self.conf, data, None), ["record\t%s\tcopy" % data])
        self.assertEqual(R.state(self.conf, "/other/qargi", None), ["record\t%s\tlink" % data])

    def test_a_refusal_is_status_1_with_the_reason(self):
        os.makedirs(self.rdir)
        spit(self.mf(), "junk\n")
        rc, _, err = self.cli("state", "--conf", self.conf)
        self.assertEqual(rc, 1)
        self.assertIn("not an install manifest", err)
        os.unlink(self.mf())
        os.rmdir(self.rdir)
        os.symlink(self.t, self.rdir)
        rc, _, err = self.cli("apply", "--conf", self.conf, "--kept", self.kept, stdin=self.plan())
        self.assertEqual(rc, 1)
        self.assertIn("is not a directory", err)


if __name__ == "__main__":
    unittest.main()

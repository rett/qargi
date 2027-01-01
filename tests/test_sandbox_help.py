#!/usr/bin/env python3
"""What a person is told where the sandbox cannot be set up, for each cause: with a fake bwrap and fake settings of the kernel. Run: python3 tests/test_sandbox_help.py"""
import hermetic  # first: scrubs the caller's environment
import os, re, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "lib"))
import sandbox_help as S

DENIED = "bwrap: setting up uid map: Permission denied"
PROC = "bwrap: Can't mount proc on /newroot/proc: Operation not permitted"
INTERNAL = re.compile(r"\b(?:expected|gate|profile|step sandbox|member|probe|exit [0-9])\b", re.I)


class Causes(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = t.name
        self.user = mock.patch.object(os, "getuid", return_value=1000)
        self.user.start()
        self.addCleanup(self.user.stop)

    def put(self, rel, text="\n"):
        path = os.path.join(self.t, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def said(self, why, bwrap="/usr/bin/bwrap"):
        lines = S.block(*S.explain(why, bwrap, proc_sys=os.path.join(self.t, "sys"), root=self.t))
        text = "\n".join(lines)
        self.assertIsNone(INTERNAL.search(text.split("\n  more ")[0].replace(why, "").replace("AppArmor profile", "")), text)
        self.assertLess(max(len(x) for x in lines[:-1] if x[11:13] != "  "), 80)
        self.assertEqual(lines[-1], "  more     %s (When the sandbox cannot be set up)" % os.path.join(ROOT, S.PAGE.split("#")[0]))
        return " ".join(text.split()), lines

    def test_each_setting_is_named_with_its_command(self):
        for key, bad, good in (("kernel.unprivileged_userns_clone", "0", "1"), ("user.max_user_namespaces", "0", "15000")):
            with self.subTest(key):
                path = self.put("sys/" + key.replace(".", "/", 1), good + "\n")
                self.assertNotIn(key, self.said(DENIED)[0])
                self.put("sys/" + key.replace(".", "/", 1), bad + "\n")
                text, lines = self.said(DENIED)
                self.assertIn("does not let an ordinary user make the namespaces", text)
                self.assertIn(DENIED, text)
                self.assertIn("(%s is %s)" % (key, bad), text)
                self.assertTrue(any(x.endswith("  sudo sysctl -w %s=%s" % (key, good)) for x in lines), lines)
                self.assertIn("holds until the machine starts again", text)
                os.unlink(path)

    def test_the_apparmor_limit_has_the_lines_of_ubuntu_24_04_only_there(self):
        self.put("sys/kernel/apparmor_restrict_unprivileged_userns", "1\n")
        ubuntu = 'PRETTY_NAME="Ubuntu 24.04.5 LTS"\nNAME="Ubuntu"\nVERSION_ID="24.04"\nID=ubuntu\nID_LIKE=debian\n'
        self.put("etc/os-release", ubuntu)
        text, lines = self.said(DENIED)
        self.assertIn("(kernel.apparmor_restrict_unprivileged_userns is 1)", text)
        commands = [x[2:] for x in S.UBUNTU_24_04 if x.startswith("$ ")]
        self.assertEqual([x[13:] for x in lines if x[11:13] == "  "], commands)
        self.assertNotIn("starts again", text)
        elsewhere = (("26.04", ubuntu.replace("24.04", "26.04"), "/usr/bin/bwrap"), ("a system made from it", ubuntu.replace("ID=ubuntu", "ID=other").replace("=debian", "=ubuntu"), "/usr/bin/bwrap"),
                     ("no os-release", "", "/usr/bin/bwrap"), ("another bwrap", ubuntu, "/opt/bwrap"))
        for name, release, bwrap in elsewhere:
            with self.subTest(name):
                self.put("etc/os-release", release)
                self.general(self.said(DENIED, bwrap)[0])
        self.put("etc/os-release", ubuntu)
        self.put("run/.containerenv")
        self.general(self.said(DENIED)[0])

    def test_what_will_stop_the_sandbox_is_known_before_bwrap_is_there(self):
        ahead = lambda: S.ahead(os.path.join(self.t, "sys"), self.t)
        self.assertEqual(ahead(), [])
        self.put("sys/kernel/apparmor_restrict_unprivileged_userns", "1\n")
        self.assertEqual(ahead(), [])                                       # no lines to type are known for this system
        self.put("etc/os-release", 'VERSION_ID="24.04"\nID=ubuntu\n')
        self.assertEqual(ahead(), [x for x in self.said(DENIED)[1] if x in ahead()])
        self.assertEqual([x[13:] for x in ahead() if x[11:13] == "  "], [x[2:] for x in S.UBUNTU_24_04 if x.startswith("$ ")])
        for there in (S.UBUNTU_RULE, ".dockerenv"):                         # done already, or a place where this is not all
            self.put(there)
            self.assertEqual(ahead(), [])
            os.unlink(os.path.join(self.t, there))
        os.unlink(os.path.join(self.t, "sys/kernel/apparmor_restrict_unprivileged_userns"))
        self.put("sys/user/max_user_namespaces", "0\n")
        self.assertTrue(any(x.endswith("    sudo sysctl -w user.max_user_namespaces=15000") for x in ahead()), ahead())
        p = subprocess.run([sys.executable, "-I", "-B", S.__file__, "--ahead"], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (0, ""))

    def general(self, text):
        self.assertIn("a rule (an AppArmor profile) for /usr/bin/bwrap", text)
        for word in ("Ubuntu", "sudo", "apt-get", "sysctl"):
            self.assertNotIn(word, text)

    def test_a_working_sandbox_is_no_problem_whatever_the_setting(self):
        self.put("sys/kernel/apparmor_restrict_unprivileged_userns", "1\n")
        with mock.patch.object(S.GS, "find_bwrap", return_value="/usr/bin/bwrap"), mock.patch.object(S.GS, "probe_namespaces", return_value=(True, "")), \
                mock.patch.object(S, "explain", side_effect=AssertionError("asked for a cause")):
            self.assertIsNone(S.problem())

    def test_a_container(self):
        self.put("run/.containerenv")
        text, lines = self.said(PROC)
        self.assertIn("This is a container.", text)
        self.assertTrue(any(x.endswith("  --security-opt unmask=/proc/*") for x in lines), lines)
        self.assertNotIn("sysctl", text)
        self.put("sys/user/max_user_namespaces", "0\n")
        self.assertRegex(self.said(PROC)[0], r"On the machine that the container runs on: sudo sysctl -w user\.max_user_namespaces=15000")

    def test_bwrap_missing_elsewhere_or_old(self):
        with mock.patch.object(S.shutil, "which", return_value=None):
            self.assertIn("bwrap is not installed. to do Install the package bubblewrap", self.said("", None)[0])
        with mock.patch.object(S.shutil, "which", return_value="/opt/x/bwrap"):
            self.assertIn("export QARGI_BWRAP=/opt/x/bwrap", self.said("", None)[0])
            with mock.patch.dict(os.environ, QARGI_BWRAP="/none"):
                self.assertIn("QARGI_BWRAP names /none, and no program is there", self.said("", None)[0])
        self.put("sys/kernel/apparmor_restrict_unprivileged_userns", "1\n")
        text = self.said("bwrap: Unknown option --disable-userns")[0]
        self.assertIn("0.8.0 or newer", text)
        self.assertNotIn("sysctl", text)
        self.assertIn("0.13 or newer", self.said("/proc/x (autofs) is mounted read-write and is not a writable part of the view")[0])

    def test_an_unknown_cause_points_to_the_page_and_shows_no_control_character(self):
        text = self.said("odd \x1b[2K answer")[0]
        self.assertIn("The answer was: odd ?[2K answer", text)
        self.assertIn("Read the page below", text)

    def test_a_percent_sign_in_the_answer_is_shown_as_it_is(self):
        for why in ("bwrap: Can't find source path /srv/a%b%s: No such file", "bwrap: Unknown option 100%", "x% mounted read-write"):
            with self.subTest(why=why):
                self.assertIn(why, S.explain(why, "/usr/bin/bwrap", proc_sys=os.path.join(self.t, "sys"), root=self.t)[0])

    def test_root_is_told_to_be_a_user(self):
        self.user.stop()
        with mock.patch.object(os, "getuid", return_value=0):
            self.assertIn("you are root", "\n".join(S.problem()))
        self.user.start()

    def test_the_page_has_every_cause(self):
        rel, anchor = S.PAGE.split("#")
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            text = f.read()
        part = text.split("### When the sandbox cannot be set up\n")[1].split("\n### ")[0]
        self.assertEqual(anchor, "when-the-sandbox-cannot-be-set-up")
        for key, _, _, lines in S.SETTINGS:
            self.assertIn("`%s`" % key, part)
            for x in (*lines, *S.UBUNTU_24_04):
                if x.startswith("$ "):
                    self.assertIn(x[2:], part)
        self.assertIn("--security-opt unmask=/proc/*", part)
        with mock.patch.object(S, "ROOT", self.t):
            self.assertEqual(S.page(S.PAGE), S.WEB + S.PAGE)

    def test_the_program_says_nothing_or_why(self):
        fake = self.put("bwrap", "#!/bin/sh\necho '%s' >&2\nexit 1\n" % DENIED)
        os.chmod(fake, 0o755)
        p = subprocess.run([sys.executable, "-I", "-B", S.__file__], env=dict(os.environ, QARGI_BWRAP=fake), capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stderr), (1, ""))
        self.assertIn(DENIED, " ".join(p.stdout.split()))
        with mock.patch.object(S.GS, "probe_namespaces", return_value=(True, "")), mock.patch.object(S.GS, "find_bwrap", return_value=fake):
            self.assertIsNone(S.problem())


if __name__ == "__main__":
    unittest.main()

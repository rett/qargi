#!/usr/bin/env python3
"""A usage error ends with exit 2, a refusal with exit 1 (the manual page promises both). In the shell scripts a usage error is
`usage_die` (lib/lib.sh); `die` is exit 1. This lints lib/*.sh: no plain `die` may carry a usage line (a message that begins with
`usage`), whatever its quotes. Offline. Run: python3 tests/test_usage_exit.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import glob, json, os, re, subprocess, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QARGI = os.path.join(ROOT, "bin", "qargi")
os.chdir(tempfile.gettempdir())   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
# `die` as a command word (not usage_die, not a name that ends in die) followed by a message that begins with "usage"
PLAIN_DIE_USAGE = re.compile(r"(?<![A-Za-z0-9_])die\s+[\"']?usage")


def offenders(text):
    """-> [(line number, line)] of the lines of text that hold a plain die with a usage line."""
    return [(n, line.strip()) for n, line in enumerate(text.splitlines(), 1)
            if not line.lstrip().startswith("#") and PLAIN_DIE_USAGE.search(line)]


def qargi(*argv, **kw):
    p = subprocess.run([QARGI, *argv], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True, timeout=60, **kw)
    return p.returncode, p.stdout


# a stub ant for qargi instances init --location cloud: a deployment with a budget whose name has no letters or digits
ANT = r'''#!/bin/sh
case "$1 $2" in
  "auth status") exit 0;;
  "beta:deployments retrieve") echo '{"id":"dep_x","name":"***","archived_at":null,"budget":{"type":"limit"},"agent":{"id":"agent_x","version":1},"environment_id":"env_x"}';;
  "beta:agents retrieve") echo '{"id":"agent_x","version":1,"model":{"id":"m"}}';;
  *) echo '{}';;
esac
'''


class UsageLint(unittest.TestCase):
    def test_the_pattern_finds_a_plain_die_with_a_usage_line_and_nothing_else(self):
        for bad in ('die "usage: x"', "  [ -n \"$a\" ] || die 'usage: x'", "a && die usage", "{ die \"usage takes no --advise\"; }"):
            self.assertTrue(offenders(bad), bad)
        for good in ('usage_die "usage: x"', 'die "no usage here"', 'die "the usage of x"', '# die "usage: x"', 'mydie "usage: x"'):
            self.assertEqual(offenders(good), [], good)

    def test_no_shell_script_ends_a_usage_line_with_a_plain_die(self):
        found = []
        for path in sorted(glob.glob(os.path.join(glob.escape(ROOT), "lib", "*.sh"))):
            with open(path, encoding="utf-8") as f:
                found += ["%s:%d: %s" % (os.path.relpath(path, ROOT), n, line) for n, line in offenders(f.read())]
        self.assertEqual(found, [], "a usage error is usage_die (exit 2), not die (exit 1)")


class MissingArgument(unittest.TestCase):
    """An argument or an option the command needs and was not given is a usage error: exit 2 with the message."""

    def assertUsage(self, argv, text, **kw):
        rc, out = qargi(*argv, **kw)
        self.assertEqual(rc, 2, "%s -> %s" % (" ".join(argv), out))
        self.assertIn(text, out)

    def test_packs_load_names_the_project(self):
        with tempfile.TemporaryDirectory() as cwd:   # a directory no project is inferred from
            self.assertUsage(["packs", "load", "--role", "build"], "load: name the project with --project P", cwd=cwd)

    def test_skill_import_needs_a_name_when_the_source_has_none(self):
        with tempfile.TemporaryDirectory() as t:
            src = os.path.join(t, "src")
            os.mkdir(src)
            with open(os.path.join(src, "SKILL.md"), "w") as f:
                f.write("no front matter\n")
            self.assertUsage(["skill", "import", src, "--compatible", "any"], "cannot work out a valid name; pass --name")

    def test_instances_init_cloud_needs_a_name_when_the_deployment_gives_none(self):
        with tempfile.TemporaryDirectory() as t:
            os.mkdir(os.path.join(t, "bin"))
            with open(os.path.join(t, "bin", "ant"), "w") as f:
                f.write(ANT)
            os.chmod(os.path.join(t, "bin", "ant"), 0o755)
            env = dict(os.environ, PATH=os.path.join(t, "bin") + ":" + os.environ["PATH"])
            self.assertUsage(["instances", "init", "--location", "cloud", "--deployment", "dep_x", "--asked", "a test"],
                             "empty instance name; pass --name", env=env)


class OptionValue(unittest.TestCase):
    """A value an option cannot take is a usage error: exit 2 with the message, nothing changed."""

    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.mkdtemp()
        cls.repo = os.path.join(cls.t, "repo")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-C", cls.repo]
        os.mkdir(cls.repo)
        for argv in (["init", "-q", "-b", "develop"], ["commit", "-q", "--allow-empty", "-m", "init"], ["branch", "master"]):
            subprocess.run(git + argv, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.makedirs(os.path.join(os.environ["QARGI_CONF"], "projects"), exist_ok=True)
        with open(os.path.join(os.environ["QARGI_CONF"], "projects", "demo.json"), "w") as f:
            json.dump({"schema": 1, "project": "demo", "repo": {"url": "https://github.com/example/demo", "path": cls.repo, "long_lived": ["main"]},
                       "roles": {"build": {"base": "main", "push": {"mode": "none"}}},
                       "models": {"provider": {"local": "claude-code", "cloud": "claude-platform"}}, "memory": {}, "budget_cents": 500}, f)
        os.makedirs(os.environ["QARGI_STATE"], exist_ok=True)
        with open(os.path.join(os.environ["QARGI_STATE"], "sessions.json"), "w") as f:
            json.dump({"sesn_x": {}}, f)

    @classmethod
    def tearDownClass(cls):
        subprocess.run(["rm", "-rf", cls.t])

    def assertUsage(self, argv, text):
        rc, out = qargi(*argv)
        self.assertEqual(rc, 2, "%s -> %s" % (" ".join(argv), out))
        self.assertIn(text, out)

    def test_canon_kind_and_path(self):
        self.assertUsage(["canon", "check", "demo", "--kind", "bogus"], "--kind memory|reference")
        self.assertUsage(["canon", "promote", "demo", "--kind", "memory", "--path", "bogus", "--approved", "x"], "--path must be /roles/")

    def test_agent_add_effort_model_and_roles(self):
        self.assertUsage(["agent", "add", "forge", "--effort", "bogus", "--project", "demo"], "--effort low|medium")
        self.assertUsage(["agent", "add", "forge", "--model", "BAD!", "--project", "demo"], "--model: a model alias or id")
        self.assertUsage(["agent", "add", "forge", "--roles", "nosuch", "--project", "demo"], "--roles: a comma-separated list of roles")

    def test_agent_for_profile_and_surface(self):
        self.assertUsage(["agent", "for", "build", "--profile", "BAD", "--project", "demo"], "--profile: a profile name")
        self.assertUsage(["agent", "for", "build", "--surface", "bogus", "--project", "demo"], "--surface: local or cloud")

    def test_instances_init_effort_model_and_budget(self):
        self.assertUsage(["instances", "init", "--location", "local", "--name", "x", "--effort", "bogus"], "--effort low|medium")
        self.assertUsage(["instances", "init", "--location", "local", "--name", "x", "--model", "BAD!"], "--model: a model alias or id")
        self.assertUsage(["instances", "init", "--location", "local", "--name", "x", "--budget", "abc"], "--budget CENTS must be a whole number")

    def test_provision_plan_budget_and_networking(self):
        self.assertUsage(["provision", "plan", "demo-build", "--budget", "abc"], "--budget CENTS must be a whole number")
        self.assertUsage(["provision", "plan", "demo-build", "--networking", "bogus"], "--networking unrestricted|limited")

    def test_packs_scope_and_load_role(self):
        rc, out = qargi("skill", "new", "scopetest", "--compatible", "any")
        self.assertEqual(rc, 0, out)
        self.assertUsage(["skill", "link", "scopetest", "--scope", "bogus"], "--scope user|user-role|project|project-role")
        self.assertUsage(["packs", "load", "--project", "demo", "--role", "nosuch"], "load: --role is one of")

    def test_session_mark_why_is_one_of_the_codes(self):
        self.assertUsage(["mark", "sesn_x", "applied", "--why", "bogus"], "--why is one of: wrong-scope")

    def test_watch_warn_is_a_whole_percent(self):
        self.assertUsage(["watch", "sesn_x", "--warn", "x"], "--warn is a whole percent")

    def test_release_plan_date_is_a_date(self):
        self.assertUsage(["release", "plan", "9.9.9", "--date", "x", "--project", "demo"], "--date YYYY-MM-DD")


class ActorLabelUsage(unittest.TestCase):
    """QARGI_ACTOR set and not of the form <lead-id>:coord:<feature>:<n> is a usage error (exit 2, the form shown) for every verb: it never counts as no label.
    Unset or empty is no label. (The narrowing itself is tested in tests/test_gates.py and tests/test_gates.sh.)"""
    FORM = "<lead-id>:coord:<feature>:<n>"

    def run_with(self, label, *argv):
        env = dict(os.environ)
        env.pop("QARGI_ACTOR", None)
        if label is not None:
            env["QARGI_ACTOR"] = label
        return qargi(*argv, env=env)

    def test_each_malformed_form_is_refused_by_every_kind_of_verb(self):
        # the forms are tested one by one in tests/test_gates.py; here each kind of route of bin/qargi (a script, a python module, campaign) is asked
        for bad in ("x", "lead:coord:alpha:0", "lead/x:coord:alpha:1", " "):
            for argv in (["feature", "list"], ["campaign", "show"], ["provider", "notes"], ["release", "push", "1.0.0"], ["doctor"]):
                rc, out = self.run_with(bad, *argv)
                self.assertEqual(rc, 2, (bad, argv, out))
                self.assertIn(self.FORM, out)
                self.assertIn("QARGI_ACTOR", out)
                self.assertIn("never /", out)

    def test_unset_and_empty_are_no_label_and_help_still_answers(self):
        for label in (None, ""):
            rc, out = self.run_with(label, "feature", "finish")
            self.assertEqual(rc, 2)                              # the usage error of the verb itself (no name), not the label's
            self.assertNotIn("coordinator", out)
            rc, out = self.run_with(label, "version")
            self.assertEqual(rc, 0)
        for argv in (["help"], ["version"], ["feature", "--help"], ["feature", "finish", "--help"]):
            rc, out = self.run_with("not a label", *argv)
            self.assertEqual(rc, 0, (argv, out))
            self.assertNotIn("is not a coordinator label", out)

    def test_a_valid_label_refuses_a_lead_verb_with_exit_2_and_the_stable_message(self):
        label = "lead-1:coord:alpha:2"
        rc, out = self.run_with(label, "feature", "finish", "alpha")
        self.assertEqual(rc, 2, out)
        self.assertEqual(out.strip(), "qargi: refused under the coordinator label %s: a coordinator does not run feature finish; the lead runs it. Nothing was changed (qargi help coordinator)" % label)
        rc, out = self.run_with(label, "campaign", "commit")
        self.assertEqual(rc, 2, out)
        self.assertIn("a coordinator does not run campaign commit; the lead runs it", out)
        rc, out = self.run_with(label, "version")
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()

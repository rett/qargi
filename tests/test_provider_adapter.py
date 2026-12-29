#!/usr/bin/env python3
"""The adapters of the claude runtimes: claude-code (local: resolve, dispatch-local, barrier-check) and claude-platform (cloud: resolve,
start-session), and the code that reaches them.
Hermetic: every changed definition lives in a copy of the tool tree in a temporary directory, never in the checkout.
Run: python3 tests/test_provider_adapter.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import json, os, re, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.realpath(os.path.join(HERE, ".."))
PROVIDERS = os.path.join(ROOT, "lib", "providers")
os.chdir(tempfile.gettempdir())   # not below the checkout: when that is a member's run directory, the verbs that are the lead's refuse
CODE = os.path.join(PROVIDERS, "claude-code", "adapter")          # the local runtime
PLATFORM = os.path.join(PROVIDERS, "claude-platform", "adapter")  # the cloud runtime
TEMPLATE = os.path.join(ROOT, "agents", "member.md")
TOOL = hermetic.TOOL_DIRS                                          # what a copy of the tool holds (tests/hermetic.sh)

with open(os.path.join(PROVIDERS, "catalogs", "claude.json")) as _f:
    CATALOG = json.load(_f)                                      # the models of both runtimes


BOTH = {"local": "claude-code", "cloud": "claude-platform"}     # what a project names to use the shipped runtimes


def run(adapter, verb, req, env=None, raw=None):
    """(exit code, parsed stdout) of one adapter call; raw replaces the JSON request."""
    r = subprocess.run([adapter, verb] if verb is not None else [adapter], input=raw if raw is not None else json.dumps(req),
                       capture_output=True, text=True, env=env)
    lines = r.stdout.strip().splitlines()
    assert len(lines) == 1, "the adapter prints ONE JSON object, got %r (stderr %r)" % (r.stdout, r.stderr)
    return r.returncode, json.loads(lines[0])


def sed_render(name, abilities, model, effort, cls, project=None):
    """What lib/agent.sh rendered with sed before the adapter did: the golden text. With a project, the hook command names the project and
    the roles of the member before its class, as guard_command of lib/agent.sh writes it."""
    ga = (" --project %s --roles %s" % (project, ",".join(abilities)) if project else "") + (" --class read-only" if cls == "read-only" else "")
    el = "/^{{EFFORT_LINE}}$/d" if not effort else "s/^{{EFFORT_LINE}}$/effort: %s/" % effort
    ab = ",".join(abilities).replace(",", ", ")
    out = subprocess.run(["sed", "-e", el, "-e", "s/{{GUARD_ARGS}}/%s/g" % ga, "-e", "s/{{NAME}}/%s/g" % name, "-e", "s/{{ABILITIES}}/%s/g" % ab,
                          "-e", "s/{{MODEL}}/%s/g" % model, TEMPLATE], capture_output=True, text=True, check=True)
    return out.stdout


class Tree(unittest.TestCase):
    """A copy of the tool tree in a temporary directory, so a descriptor can change without touching the checkout."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="adapter.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.tool = os.path.join(self.tmp, "tool")
        os.makedirs(self.tool)
        for n in TOOL:
            src = os.path.join(ROOT, n)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(self.tool, n), symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copy2(src, self.tool)
        hermetic.link_bytecode(self.tool)
        self.code = os.path.join(self.tool, "lib", "providers", "claude-code", "adapter")
        self.platform = os.path.join(self.tool, "lib", "providers", "claude-platform", "adapter")

    def runtime(self, name, mutate, base="claude-code"):
        """A runtime of another name: a copy of the shipped claude-code (or claude-platform) definition, in no family, changed by mutate, with
        a copy of its adapter directory (an adapter finds its definition by the name of its directory) unless mutate leaves it none."""
        with open(os.path.join(PROVIDERS, base + ".json")) as f:
            d = json.load(f)
        d.update(provider=name, family=None)
        mutate(d)
        with open(os.path.join(self.tool, "lib", "providers", name + ".json"), "w") as f:
            json.dump(d, f)
        if d.get("adapter"):
            shutil.copytree(os.path.join(PROVIDERS, base), os.path.join(self.tool, "lib", "providers", name), symlinks=True)

    def catalog(self, mutate):
        """Change the claude catalog, the models of both runtimes."""
        self.change(os.path.join("catalogs", "claude.json"), mutate)

    def definition(self, name, mutate):
        """Change the schema 2 definition of a runtime."""
        self.change(name + ".json", mutate)

    def change(self, rel, mutate):
        path = os.path.join(self.tool, "lib", "providers", rel)
        with open(path) as f:
            d = json.load(f)
        mutate(d)
        with open(path, "w") as f:
            json.dump(d, f)


class Resolve(Tree):
    SURFACES = (("local", CODE, "code"), ("cloud", PLATFORM, "platform"))

    def test_every_tier_on_every_surface(self):
        for surface, adapter, _ in self.SURFACES:
            for tier, row in CATALOG["tiers"].items():
                with self.subTest(surface=surface, tier=tier):
                    rc, out = run(adapter, "resolve", {"surface": surface, "tier": tier, "effort": "high", "profile": "build"})
                    self.assertEqual(rc, 0)
                    self.assertEqual(out, {"model": row["model"], "alias": row["alias"], "effort_native": "high", "notes": []})

    def test_the_effort_is_the_providers_own_value(self):
        self.catalog(lambda c: c["effort"].update(xhigh="extra"))
        for surface, _, attr in self.SURFACES:
            rc, out = run(getattr(self, attr), "resolve", {"surface": surface, "tier": "deep", "effort": "xhigh"})
            self.assertEqual((rc, out["effort_native"], out["notes"]), (0, "extra", []), surface)

    def test_an_effort_the_provider_has_no_control_for_is_null_with_a_note(self):
        self.catalog(lambda c: c["effort"].update(max=None))
        for surface, _, attr in self.SURFACES:
            with self.subTest(surface):
                rc, out = run(getattr(self, attr), "resolve", {"surface": surface, "tier": "deep", "effort": "max", "profile": "p"})
                self.assertEqual(rc, 0)
                self.assertIsNone(out["effort_native"])
                self.assertEqual(len(out["notes"]), 1)
                self.assertIn("no effort control", out["notes"][0])
                self.assertIn("max", out["notes"][0])
                self.assertEqual(out["model"], CATALOG["tiers"]["deep"]["model"])

    def test_inline_models_in_a_definition_are_read_too(self):
        def inline(d):
            d["models"] = {"pattern": CATALOG["pattern"], "tiers": CATALOG["tiers"], "effort": dict(CATALOG["effort"], max=None)}
        self.definition("claude-code", inline)
        rc, out = run(self.code, "resolve", {"surface": "local", "tier": "deep", "effort": "max"})
        self.assertEqual((rc, out["effort_native"], out["model"]), (0, None, CATALOG["tiers"]["deep"]["model"]))
        self.assertEqual(run(self.platform, "resolve", {"surface": "cloud", "tier": "deep", "effort": "max"})[1]["effort_native"], "max")

    def test_no_effort_asked_is_null_without_a_note(self):
        for surface, adapter, _ in self.SURFACES:
            for req in ({"surface": surface, "tier": "fast"}, {"surface": surface, "tier": "fast", "effort": None}, {"surface": surface, "tier": "fast", "effort": ""}):
                rc, out = run(adapter, "resolve", req)
                self.assertEqual((rc, out["effort_native"], out["notes"]), (0, None, []))

    def test_a_tier_with_no_alias_says_so(self):
        self.catalog(lambda c: c["tiers"]["fast"].update(alias=None))
        for surface, _, attr in self.SURFACES:
            rc, out = run(getattr(self, attr), "resolve", {"surface": surface, "tier": "fast"})
            self.assertEqual(rc, 0)
            self.assertIsNone(out["alias"])
            self.assertTrue(any("no alias" in n for n in out["notes"]))

    def test_an_unknown_tier_is_a_bad_request(self):
        for surface, adapter, _ in self.SURFACES:
            rc, out = run(adapter, "resolve", {"surface": surface, "tier": "ultra", "effort": "high"})
            self.assertEqual(rc, 1)
            self.assertIn("tier", out["error"])

    def test_a_missing_tier_surface_or_a_bad_effort_is_a_bad_request(self):
        for surface, adapter, _ in self.SURFACES:
            for req in ({"surface": surface}, {"tier": "fast"}, {"surface": "moon", "tier": "fast"}, {"surface": surface, "tier": "fast", "effort": "turbo"},
                        {"surface": surface, "tier": 3}, {"surface": 1, "tier": "fast"}, {"surface": surface, "tier": "fast", "profile": 7}):
                with self.subTest(req=req):
                    self.assertEqual(run(adapter, "resolve", req)[0], 1)

    def test_a_runtime_serves_its_own_surface_and_the_other_is_unsupported(self):
        rc, out = run(CODE, "resolve", {"surface": "cloud", "tier": "fast"})
        self.assertEqual(rc, 3)
        self.assertIn("claude-code does not list the surface 'cloud'", out["error"])
        rc, out = run(PLATFORM, "resolve", {"surface": "local", "tier": "fast"})
        self.assertEqual(rc, 3)
        self.assertIn("claude-platform does not list the surface 'local'", out["error"])

    def test_a_definition_that_names_another_surface_is_not_served_there(self):
        self.definition("claude-platform", lambda d: d.update(surface="local"))
        self.assertEqual(run(self.platform, "resolve", {"surface": "cloud", "tier": "fast"})[0], 3)
        self.assertEqual(run(self.platform, "resolve", {"surface": "local", "tier": "fast"})[0], 0)

    def test_a_definition_that_breaks_its_schema_is_a_bad_request(self):
        for name, attr, surface in (("claude-code", "code", "local"), ("claude-platform", "platform", "cloud")):
            with self.subTest(name):
                self.definition(name, lambda d: d.update(extra=1))
                rc, out = run(getattr(self, attr), "resolve", {"surface": surface, "tier": "fast"})
                self.assertEqual(rc, 1)
                self.assertIn("breaks its schema", out["error"])

    def test_a_catalog_that_is_missing_is_a_bad_request(self):
        os.remove(os.path.join(self.tool, "lib", "providers", "catalogs", "claude.json"))
        self.assertEqual(run(self.code, "resolve", {"surface": "local", "tier": "fast"})[0], 1)
        self.assertEqual(run(self.platform, "resolve", {"surface": "cloud", "tier": "fast"})[0], 1)


class Protocol(Tree):
    def test_not_built_verbs_are_unsupported_for_their_surface(self):
        for verb in ("provision", "status", "collect", "stop", "cost"):
            with self.subTest(verb=verb):
                self.assertEqual(run(CODE, verb, {}), (3, {"error": "not implemented for local"}))
                self.assertEqual(run(PLATFORM, verb, {}), (3, {"error": "not implemented for cloud"}))

    def test_a_verb_of_the_other_surface_is_unsupported(self):
        rc, out = run(CODE, "start-session", {})
        self.assertEqual(rc, 3)
        self.assertIn("start-session is a cloud verb", out["error"])
        for verb in ("dispatch-local", "barrier-check"):
            rc, out = run(PLATFORM, verb, {})
            self.assertEqual(rc, 3)
            self.assertIn("%s is a local verb" % verb, out["error"])

    def test_an_unknown_verb_or_none_is_a_bad_request(self):
        for adapter in (CODE, PLATFORM):
            self.assertEqual(run(adapter, "frobnicate", {})[0], 1)
            self.assertEqual(run(adapter, None, {})[0], 1)

    def test_a_request_that_is_not_a_json_object_is_a_bad_request(self):
        for adapter, verbs in ((CODE, ("resolve", "dispatch-local", "barrier-check")), (PLATFORM, ("resolve", "start-session"))):
            for verb in verbs:
                for raw in ("not json", "[]", "3", "", '"x"'):
                    with self.subTest(verb=verb, raw=raw):
                        self.assertEqual(run(adapter, verb, None, raw=raw)[0], 1)

    def test_the_adapters_are_executable_and_run_isolated_from_any_directory(self):
        env = dict(os.environ, PYTHONPATH=self.tmp)                      # a planted module is not imported
        with open(os.path.join(self.tmp, "json.py"), "w") as f:
            f.write("raise SystemExit(99)\n")
        for adapter, surface in ((self.code, "local"), (self.platform, "cloud")):
            self.assertTrue(os.access(adapter, os.X_OK))
            r = subprocess.run([adapter, "resolve"], input='{"surface":"%s","tier":"fast"}' % surface, capture_output=True, text=True, env=env, cwd=self.tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["model"], "claude-haiku-5-5")

    def test_the_definitions_name_the_adapters_and_the_verbs_they_serve(self):
        for name, verbs in (("claude-code", ["resolve", "dispatch-local", "barrier-check"]), ("claude-platform", ["resolve", "start-session"])):
            with open(os.path.join(PROVIDERS, name + ".json")) as f:
                d = json.load(f)
            self.assertEqual((d["adapter"], d["adapter_verbs"]), ("adapter", verbs), name)
            self.assertTrue(os.access(os.path.join(PROVIDERS, name, d["adapter"]), os.X_OK))


class Dispatch(Tree):
    def test_copied_barrier_uses_its_own_sandbox_exception(self):
        self.runtime("copied", lambda d: None)
        conf, state, cwd = (os.path.join(self.tmp, n) for n in ("conf", "state", "work"))
        os.makedirs(os.path.join(conf, "projects"))
        os.mkdir(state)
        os.mkdir(cwd)
        env = dict(os.environ, QARGI_CONF=conf, QARGI_STATE=state)
        for marker in ("ability", "refs.before"):
            with open(os.path.join(cwd, marker), "w") as f:
                f.write("build\n")

        def register(runtime):
            with open(os.path.join(state, "local-runs.jsonl"), "w") as f:
                json.dump({"run": cwd, "class": "write", "project": "alpha", "in_session_runtime": runtime}, f)

        accepted = {"by": "owner", "at": "2026-01-01T00:00:00Z", "reason": "fixture"}
        with open(os.path.join(conf, "projects", "alpha.json"), "w") as f:
            json.dump({"models": {"accept_no_sandbox": {"local": {"claude-code": accepted}}}}, f)
        req = {"surface": "local", "class": "write", "tool_call": {"tool": "Bash", "command": "true", "cwd": cwd}}
        register("claude-code")
        rc, out = run(self.code, "barrier-check", req, env)
        self.assertEqual((rc, out["decision"]), (0, "deny"))
        self.assertIn("[member-agent-id]", out["reason"], "past the sandbox by the exception, and a question names no agent")
        self.assertFalse(os.path.exists(os.path.join(state, "run-owners")))
        copied = os.path.join(self.tool, "lib", "providers", "copied", "adapter")
        rc, out = run(copied, "barrier-check", req, env)
        self.assertEqual((rc, out["decision"]), (0, "deny"))
        self.assertIn("[member-box-run]", out["reason"])

        register("copied")
        rc, out = run(copied, "barrier-check", req, env)
        self.assertEqual((rc, out["decision"]), (0, "deny"))
        self.assertIn("[member-box-envelope]", out["reason"])

    def test_the_definition_is_what_sed_rendered_for_a_worker(self):
        req = {"member": "forge", "abilities": ["build", "write", "test"], "class": "write", "model": "claude-sonnet-5-5", "effort": "high",
               "project": "alpha"}
        rc, out = run(CODE, "dispatch-local", req)
        self.assertEqual(rc, 0)
        self.assertEqual(out["definition"]["text"], sed_render("forge", ["build", "write", "test"], "claude-sonnet-5-5", "high", "write", "alpha"))
        self.assertIn('command: "qargi __guard --project alpha --roles build,write,test"', out["definition"]["text"])
        self.assertNotIn("--class", out["definition"]["text"])
        self.assertNotIn("{{", out["definition"]["text"])

    def test_the_definition_is_what_sed_rendered_for_a_reviewer(self):
        req = {"member": "judge", "abilities": ["review"], "class": "read-only", "model": "haiku", "effort": "low", "project": "alpha"}
        rc, out = run(CODE, "dispatch-local", req)
        self.assertEqual(rc, 0)
        self.assertEqual(out["definition"]["text"], sed_render("judge", ["review"], "haiku", "low", "read-only", "alpha"))
        self.assertIn('command: "qargi __guard --project alpha --roles review --class read-only"', out["definition"]["text"])

    def test_without_a_project_the_hook_names_only_the_class(self):
        """The hook of an older member file, as guard_command of lib/agent.sh writes it with no project: the guard refuses its calls in a run."""
        for cls, hook in (("write", 'command: "qargi __guard"'), ("read-only", 'command: "qargi __guard --class read-only"')):
            with self.subTest(cls):
                rc, out = run(CODE, "dispatch-local", {"member": "judge", "abilities": ["review"], "class": cls, "model": "haiku", "effort": "low"})
                self.assertEqual(rc, 0)
                self.assertEqual(out["definition"]["text"], sed_render("judge", ["review"], "haiku", "low", cls))
                self.assertIn(hook + "\n", out["definition"]["text"])
                self.assertNotIn("--project", out["definition"]["text"])

    def test_no_effort_drops_the_effort_line_as_sed_did(self):
        for effort in (None, ""):
            req = {"member": "judge", "abilities": ["review", "audit"], "class": "read-only", "model": "opus", "effort": effort}
            rc, out = run(CODE, "dispatch-local", req)
            self.assertEqual(rc, 0)
            self.assertEqual(out["definition"]["text"], sed_render("judge", ["review", "audit"], "opus", "", "read-only"))
            self.assertNotIn("effort:", out["definition"]["text"])

    def test_the_path_is_in_the_agents_directory(self):
        env = dict(os.environ, HOME="/h/user")
        req = {"member": "forge", "abilities": ["build"], "class": "write", "model": "sonnet", "effort": "high"}
        self.assertEqual(run(CODE, "dispatch-local", req, env=env)[1]["definition"]["path"], "/h/user/.claude/agents/forge.md")
        req["project_dir"] = "/work/repo"
        self.assertEqual(run(CODE, "dispatch-local", req, env=env)[1]["definition"]["path"], "/work/repo/.claude/agents/forge.md")

    def test_spawn_names_the_agent_type_the_model_alias_and_the_native_effort(self):
        base = {"member": "forge", "abilities": ["build"], "class": "write", "effort": "xhigh"}
        for model, alias in (("sonnet", "sonnet"), ("claude-opus-5-6", "opus"), ("claude-sonnet-5-6", "sonnet"),
                             ("claude-opus-5-5", None), ("claude-sonnet-5-5", None), ("claude-odd-9", None)):
            rc, out = run(CODE, "dispatch-local", dict(base, model=model))
            self.assertEqual((rc, out["spawn"]), (0, {"agent_type": "forge", "model_alias": alias, "effort": "xhigh"}), model)
        self.assertIsNone(run(CODE, "dispatch-local", dict(base, model="sonnet", effort=None))[1]["spawn"]["effort"])

    def test_a_bad_request_is_exit_1(self):
        ok = {"member": "forge", "abilities": ["build"], "class": "write", "model": "sonnet", "effort": "high"}
        for label, patch in (("name", {"member": "Forge"}), ("no name", {"member": None}), ("abilities", {"abilities": []}), ("ability", {"abilities": ["a b"]}),
                             ("class", {"class": "root"}), ("model", {"model": "a/b"}), ("effort", {"effort": "turbo"}), ("project_dir", {"project_dir": 3}),
                             ("project", {"project": "Alpha"}), ("project dash", {"project": "my-proj"}), ("project type", {"project": 3}), ("project newline", {"project": "alpha\n"}), ("ability newline", {"abilities": ["build\n"]}),
                             ("empty project", {"project": ""}), ("long project", {"project": "p" * 25})):
            with self.subTest(label):
                self.assertEqual(run(CODE, "dispatch-local", dict(ok, **patch))[0], 1)


class Barrier(unittest.TestCase):
    """A run directory as `qargi local prepare` leaves it, the calls of tests/test_guard.py's Review, through the adapter."""

    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="barrier.")
        self.addCleanup(shutil.rmtree, self.t, True)
        self.run = os.path.join(self.t, "qargi.x")
        for d in ("clone/src", "out"):
            os.makedirs(os.path.join(self.run, d))
        open(os.path.join(self.run, "refs.before"), "w").close()
        with open(os.path.join(self.run, "ability"), "w") as f:
            f.write("review\n")
        self.clone, self.out = os.path.join(self.run, "clone"), os.path.join(self.run, "out")

    def check(self, cls, tool, cwd=None, surface="local", **call):
        return run(CODE, "barrier-check", {"surface": surface, "class": cls, "tool_call": dict({"tool": tool, "cwd": cwd or self.clone}, **call)})

    def test_a_read_only_member_may_not_edit_outside_the_out_directory(self):
        rc, out = self.check("read-only", "Edit", path=os.path.join(self.clone, "src", "a.go"))
        self.assertEqual((rc, out["decision"]), (0, "deny"))
        self.assertIn("review", out["reason"])
        # A synthetic path outside every run. The test directory can itself be a member's writable TMP.
        self.assertEqual(self.check("read-only", "Write", path="/nonexistent/elsewhere.txt")[1]["decision"], "deny")

    def test_a_read_only_member_may_not_redirect_into_the_clone_or_change_the_history(self):
        for command in ("echo x > src/a.go", "printf y >> %s/README" % self.clone, "sed -i s/a/b/ src/a.go", "git commit -am fix", "git checkout -- ."):
            with self.subTest(command):
                rc, out = self.check("read-only", "Bash", command=command)
                self.assertEqual((rc, out["decision"]), (0, "deny"))
                self.assertTrue(out["reason"])

    def test_nobody_may_push(self):
        for cls in ("read-only", "write"):
            for command in ("git push", "git push origin main", "gh pr list", "ssh host ls"):
                with self.subTest(cls=cls, command=command):
                    out = self.check(cls, "Bash", command=command)[1]
                    self.assertEqual(out["decision"], "deny")
                    self.assertIn("never push", out["reason"])

    def test_a_read_only_member_may_read_and_write_its_report(self):
        for tool, call in (("Write", {"path": os.path.join(self.out, "report.md")}), ("Edit", {"path": os.path.join(self.out, "manifest.json")}),
                           ("Bash", {"command": "cat src/a.go"}), ("Bash", {"command": "git status"}), ("Bash", {"command": "git log --oneline && git diff HEAD~1"}),
                           ("Bash", {"command": "make test > %s/test.log 2>&1" % self.out}), ("Bash", {"command": "grep -rn x src 2>/dev/null"})):
            with self.subTest(tool=tool, call=call):
                rc, out = self.check("read-only", tool, **call)
                self.assertEqual((rc, out), (0, {"decision": "allow", "reason": ""}))

    def test_a_write_member_in_a_build_run_may_change_the_clone(self):
        with open(os.path.join(self.run, "ability"), "w") as f:
            f.write("build\n")
        for tool, call in (("Edit", {"path": os.path.join(self.clone, "src", "a.go")}), ("Bash", {"command": "echo x > src/a.go"}), ("Bash", {"command": "git commit -am fix"})):
            self.assertEqual(self.check("write", tool, **call)[1]["decision"], "allow", call)
        self.assertEqual(self.check("read-only", "Edit", path=os.path.join(self.clone, "src", "a.go"))[1]["decision"], "deny")

    def test_the_cloud_surface_has_no_barrier(self):
        rc, out = self.check("read-only", "Bash", surface="cloud", command="ls")
        self.assertEqual(rc, 3)
        self.assertIn("error", out)
        rc, out = run(PLATFORM, "barrier-check", {"surface": "cloud", "class": "read-only", "tool_call": {"tool": "Bash", "command": "ls", "cwd": self.clone}})
        self.assertEqual(rc, 3)
        self.assertIn("error", out)

    def test_a_bad_request_is_exit_1(self):
        good = {"surface": "local", "class": "write", "tool_call": {"tool": "Bash", "command": "ls", "cwd": self.t}}
        for label, patch in (("class", {"class": "root"}), ("surface", {"surface": "moon"}), ("no call", {"tool_call": "ls"}),
                             ("no tool", {"tool_call": {"command": "ls"}}), ("neither command nor path", {"tool_call": {"tool": "Bash", "cwd": self.t}}),
                             ("command type", {"tool_call": {"tool": "Bash", "command": 3}})):
            with self.subTest(label):
                self.assertEqual(run(CODE, "barrier-check", dict(good, **patch))[0], 1)
        self.assertEqual(run(CODE, "barrier-check", good)[0], 0)


class AgentAdd(Tree):
    """qargi agent add reaches the definition through the adapter the descriptor of the project's provider names. There is no default
    provider: alpha, the project every member belongs to, names the shipped runtimes unless a test says otherwise."""

    def setUp(self):
        super().setUp()
        self.env = dict(os.environ, HOME=os.path.join(self.tmp, "home"), QARGI_CONF=os.path.join(self.tmp, "c"), QARGI_STATE=os.path.join(self.tmp, "s"),
                        QARGI_PROJECT="alpha")
        os.makedirs(os.path.join(self.env["HOME"]))
        os.makedirs(os.path.join(self.env["QARGI_CONF"], "projects"))
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", self.repo], check=True)

    def project(self, provider=BOTH):
        p = {"schema": 1, "project": "alpha", "repo": {"url": "https://github.com/example/alpha", "path": self.repo, "long_lived": ["main"]},
             "roles": {"build": {"base": "main", "push": {"mode": "none"}, "model": "claude-sonnet-5-5", "effort": "high"}}, "memory": {}, "budget_cents": 500}
        if provider:
            p["models"] = {"provider": provider}
        with open(os.path.join(self.env["QARGI_CONF"], "projects", "alpha.json"), "w") as f:
            json.dump(p, f)

    def qargi(self, *args):
        r = subprocess.run([os.path.join(self.tool, "bin", "qargi")] + list(args), capture_output=True, text=True, env=self.env)
        return r.returncode, r.stdout + r.stderr

    def test_a_provider_without_a_member_renderer_cannot_add_a_member(self):
        self.runtime("plain", lambda d: (d.update(adapter=None, adapter_verbs=None), d["renderers"].pop("agent")))
        self.project("plain")
        rc, out = self.qargi("agent", "add", "forge", "--roles", "build", "--project", "alpha")
        self.assertNotEqual(rc, 0)
        self.assertIn("provider 'plain' has no member renderer", out)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".claude", "agents", "forge.md")))
        conf = os.path.join(self.env["QARGI_CONF"], "agents.json")
        if os.path.exists(conf):
            with open(conf) as f:
                self.assertNotIn("forge", json.load(f).get("projects", {}).get("alpha", {}))

    def test_copied_hook_matches_the_member_renderer(self):
        self.runtime("copied", lambda d: None)
        self.project(dict(BOTH, local="copied"))
        adapter = os.path.join(self.tool, "lib", "providers", "copied", "adapter")
        for member, role, cls in (("forge", "build", "write"), ("judge", "review", "read-only")):
            with self.subTest(cls=cls):
                rc, out = self.qargi("agent", "add", member, "--roles", role, "--project", "alpha")
                self.assertEqual(rc, 0, out)
                with open(os.path.join(self.repo, ".claude", "agents", member + ".md")) as f:
                    command = re.search(r'command: "?(qargi __guard[^"\n]+)', f.read()).group(1)
                self.assertIn("--provider copied", command)
                req = {"member": member, "abilities": [role], "class": cls, "model": "sonnet", "effort": "high", "project": "alpha"}
                rc, out = run(adapter, "dispatch-local", req, self.env)
                self.assertEqual(rc, 0, out)
                self.assertIn('command: "' + command + '"', out["definition"]["text"])

    def test_the_file_written_says_what_the_adapters_template_says(self):
        """The member file is made from the renderers.agent data of claude-code, no longer by the adapter's dispatch-local; the template
        (agents/member.md) stays for that verb. Both say the same: the same lines once the quotes the strict emitter leaves off are set aside."""
        def plain(text):
            return re.sub(r'(?m)^( *(?:- )?[A-Za-z]+: )"(.*)"$', r"\1\2", text)
        self.project()
        rc, out = self.qargi("agent", "add", "forge", "--roles", "build,test", "--project", "alpha")
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.repo, ".claude", "agents", "forge.md")) as f:
            self.assertEqual(plain(f.read()), plain(sed_render("forge", ["build", "test"], "claude-sonnet-5-5", "high", "write", "alpha")))
        rc, out = self.qargi("agent", "add", "judge", "--roles", "review", "--project", "alpha")
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.repo, ".claude", "agents", "judge.md")) as f:
            self.assertEqual(plain(f.read()), plain(sed_render("judge", ["review"], "claude-opus-5-6", "high", "read-only", "alpha")))

    def test_refresh_without_a_recorded_model_uses_the_balanced_alias_of_the_provider(self):
        self.project()
        self.assertEqual(self.qargi("agent", "add", "forge", "--roles", "build", "--project", "alpha")[0], 0)
        conf = os.path.join(self.env["QARGI_CONF"], "agents.json")
        with open(conf) as f:
            m = json.load(f)
        m["projects"]["alpha"]["forge"]["model"] = None
        with open(conf, "w") as f:
            json.dump(m, f)
        rc, out = self.qargi("agent", "refresh", "forge")
        self.assertEqual(rc, 0, out)
        with open(os.path.join(self.repo, ".claude", "agents", "forge.md")) as f:
            self.assertIn("\nmodel: sonnet\n", f.read())

    def test_the_reserved_names_come_from_the_descriptor(self):
        self.project()
        self.assertEqual(self.qargi("agent", "add", "plan", "--project", "alpha")[0], 1)
        self.definition("claude-code", lambda d: d["agents"].update(reserved_names=["plan", "mine"]))
        rc, out = self.qargi("agent", "add", "mine", "--project", "alpha")
        self.assertNotEqual(rc, 0)
        self.assertIn("built-in", out)
        rc, out = self.qargi("agent", "add", "explore", "--roles", "build", "--project", "alpha")
        self.assertEqual(rc, 0, out)

    def test_a_pinned_model_is_one_that_matches_the_model_pattern(self):
        self.project()
        self.assertEqual(self.qargi("agent", "add", "forge", "--roles", "build", "--model", "claude-opus-5-5", "--project", "alpha")[0], 0)
        self.assertEqual(self.qargi("agent", "add", "judge", "--roles", "review", "--model", "opus", "--project", "alpha")[0], 0)
        rc, out = self.qargi("agent", "models", "--json")
        self.assertEqual(rc, 0, out)
        pinned = {m["name"]: m["pinned"] for m in json.loads(out)["members"]}
        self.assertEqual(pinned, {"forge": True, "judge": False})
        self.catalog(lambda c: c.update(pattern="^zzz"))
        pinned = {m["name"]: m["pinned"] for m in json.loads(self.qargi("agent", "models", "--json")[1])["members"]}
        self.assertEqual(pinned, {"forge": False, "judge": False})


class Derived(Tree):
    """What was hardcoded for claude now follows the descriptor of the project's provider (models.provider; there is no default)."""

    def setUp(self):
        super().setUp()
        self.env = dict(os.environ, HOME=os.path.join(self.tmp, "home"), QARGI_CONF=os.path.join(self.tmp, "c"), QARGI_STATE=os.path.join(self.tmp, "s"))
        os.makedirs(os.path.join(self.env["HOME"]))
        os.makedirs(os.path.join(self.env["QARGI_CONF"], "projects"))
        os.makedirs(os.path.join(self.tmp, "bin"))
        with open(os.path.join(self.tmp, "bin", "ant"), "w") as f:         # a fake ant: logged in, empty lists
            f.write('#!/usr/bin/env bash\ncase "$1" in auth) exit 0;; *) echo "{}";; esac\n')
        os.chmod(os.path.join(self.tmp, "bin", "ant"), 0o755)
        self.env["PATH"] = os.path.join(self.tmp, "bin") + os.pathsep + self.env["PATH"]

    def other(self):
        """A runtime (local) whose ids look nothing like the claude ones: its own catalog, the family zeta."""
        cat = json.loads(json.dumps(CATALOG))
        cat["family"] = "zeta"
        cat["pattern"] = "^zeta-[0-9]+$"
        for i, t in enumerate(("fast", "balanced", "deep", "frontier"), 1):
            cat["tiers"][t].update(model="zeta-%d" % i, alias="z%d" % i)
        with open(os.path.join(self.tool, "lib", "providers", "catalogs", "zeta.json"), "w") as f:
            json.dump(cat, f)
        self.runtime("zeta", lambda d: d.update(adapter=None, adapter_verbs=None, family="zeta", models={"catalog": "zeta", "use": "alias"}))

    def qargi(self, *args):
        r = subprocess.run([os.path.join(self.tool, "bin", "qargi")] + list(args), capture_output=True, text=True, env=self.env)
        return r.returncode, r.stdout + r.stderr

    def answers(self, provider=None):
        rc, out = self.qargi("project", "template", "demo")
        self.assertEqual(rc, 0, out)
        a = json.loads(out)
        a["repo"]["url"] = "https://github.com/example/demo"
        if provider:
            a["models"] = {"provider": provider}
        path = os.path.join(self.tmp, "answers.json")
        with open(path, "w") as f:
            json.dump(a, f)
        return a, path

    def validate(self, a):
        path = os.path.join(self.tmp, "check.json")
        with open(path, "w") as f:
            json.dump(a, f)
        return self.qargi("project", "validate", path)

    def test_validate_names_the_balanced_model_of_the_projects_provider_in_its_messages(self):
        a, _ = self.answers(BOTH)
        self.assertEqual(self.validate(a)[0], 0)
        a["roles"]["build"]["model"] = "gpt"
        rc, out = self.validate(a)
        self.assertEqual(rc, 1)
        self.assertIn("roles.build.model: a model id like claude-sonnet-5-6", out)
        a["roles"]["build"]["model"] = "claude-sonnet-5-5"
        a["profiles"] = {"tiny": {"base": "worker", "model": "gpt"}}
        self.assertIn("profiles.tiny.model: haiku, sonnet, opus, fable or a model id like claude-sonnet-5-6", self.validate(a)[1])
        a["profiles"] = {"tiny": {"base": "worker", "model": "fable"}}
        self.assertEqual(self.validate(a)[0], 0)
        a["profiles"] = {"tiny": {"base": "worker", "tier": "ultra"}}
        self.assertIn("profiles.tiny.tier: one of fast, balanced, deep, frontier", self.validate(a)[1])
        a.pop("profiles")
        a["teams"] = {"duo": {"members": ["build", "write"]}}
        self.assertIn("lead.model: a model id like claude-opus-5-6", self.validate(a)[1])

    def test_validate_follows_the_model_pattern_and_aliases_of_the_projects_provider(self):
        self.other()
        a, _ = self.answers("zeta")
        self.assertEqual(self.validate(a)[0], 0)                      # the template names no model: nothing to refuse
        a["roles"]["build"]["model"] = "claude-sonnet-5-5"            # another family's id does not fit zeta's pattern
        rc, out = self.validate(a)
        self.assertEqual(rc, 1)
        self.assertIn("roles.build.model: a model id like zeta-2", out)
        for r in a["roles"].values():
            r["model"] = "zeta-7"
        self.assertEqual(self.validate(a)[0], 0, self.validate(a)[1])
        a["profiles"] = {"tiny": {"base": "worker", "model": "z3"}, "big": {"base": "worker", "model": "zeta-1"}}
        self.assertEqual(self.validate(a)[0], 0, self.validate(a)[1])
        a["profiles"] = {"tiny": {"base": "worker", "model": "sonnet"}}
        self.assertIn("profiles.tiny.model: z1, z2, z3, z4 or a model id like zeta-2", self.validate(a)[1])

    def test_an_unknown_provider_in_the_answers_validates_without_its_model_checks_and_with_a_finding(self):
        a, _ = self.answers("nope")
        rc, out = self.validate(a)
        self.assertEqual(rc, 0, out)
        self.assertIn("finding: models.provider 'nope' has no descriptor", out)
        a["roles"]["build"]["model"] = "any-model-1"
        self.assertEqual(self.validate(a)[0], 0)

    def test_no_provider_in_the_answers_validates_with_the_finding_and_never_names_one(self):
        a, _ = self.answers()
        a["models"] = {}
        rc, out = self.validate(a)
        self.assertEqual(rc, 0, out)
        self.assertIn("finding: models.provider is not set", out)
        a["roles"]["build"]["model"] = "gpt"
        self.assertEqual(self.validate(a)[0], 0)      # a model that looks like an id: only the provider's own pattern could refuse it
        a["roles"]["build"]["model"] = "NOT AN ID"
        rc, out = self.validate(a)
        self.assertEqual(rc, 1)
        self.assertNotIn("claude", out)

    def test_attach_proposes_the_balanced_model_of_the_descriptor(self):
        repo = os.path.join(self.tmp, "widget")
        subprocess.run(["git", "init", "-q", repo], check=True)
        def detect(*extra):
            r = subprocess.run([sys.executable, "-I", os.path.join(self.tool, "lib", "attach.py"), "detect", repo, "--name", "widget", "--methodology", "gitflow", *extra],
                               capture_output=True, text=True, env=self.env)
            self.assertEqual(r.returncode, 0, r.stderr)
            return json.loads(r.stdout)
        # no --provider: no provider is guessed, so no model and no models key are proposed
        a = detect()["answers"]
        self.assertNotIn("models", a)
        self.assertTrue(all("model" not in r for r in a["roles"].values()))
        a = detect("--provider-local", "claude-code", "--provider-cloud", "claude-platform")["answers"]
        self.assertEqual(a["models"], {"provider": BOTH})
        models = {r["model"] for r in a["roles"].values()}
        self.assertEqual(models, {"claude-sonnet-5-6"})
        self.catalog(lambda c: c["tiers"]["balanced"].update(model="claude-sonnet-9-9"))
        self.assertEqual({r["model"] for r in detect("--provider-local", "claude-code", "--provider-cloud", "claude-platform")["answers"]["roles"].values()}, {"claude-sonnet-9-9"})

    def test_provision_defaults_to_the_balanced_model_of_the_projects_provider(self):
        a, _ = self.answers(BOTH)
        a["project"] = "zed"
        for r in a["roles"].values():
            r["model"] = ""
        with open(os.path.join(self.env["QARGI_CONF"], "projects", "zed.json"), "w") as f:
            json.dump(a, f)
        def agent_model(name):
            rc, out = self.qargi("provision", "plan", name)
            self.assertEqual(rc, 0, out)
            with open(os.path.join(self.env["QARGI_STATE"], "provision", name, "agents", name, "agent.md")) as f:
                return re.search(r"^  id: .*$", f.read(), re.M).group(0)
        self.assertIn("claude-sonnet-5-6", agent_model("zed-build"))
        self.catalog(lambda c: c["tiers"]["balanced"].update(model="claude-sonnet-9-9"))
        self.assertIn("claude-sonnet-9-9", agent_model("zed-build"))

    def test_provision_names_a_project_provider_that_has_no_descriptor(self):
        a, _ = self.answers("nope")
        a["project"] = "zed"
        for r in a["roles"].values():
            r["model"] = ""
        with open(os.path.join(self.env["QARGI_CONF"], "projects", "zed.json"), "w") as f:
            json.dump(a, f)
        rc, out = self.qargi("provision", "plan", "--project", "zed", "--role", "build")
        self.assertEqual(rc, 2)                                           # a name that is no runtime or family is a refusal (exit 2), not a failure
        self.assertIn("no runtime or family 'nope' for the cloud surface", out)

FIXTURES = os.path.join(HERE, "providers", "claude-platform", "start-session")
sys.path.insert(0, os.path.join(HERE, "..", "lib", "conformance"))
import validate  # noqa: E402

with open(os.path.join(ROOT, "lib", "providers", "adapter-schema.json")) as _f:
    SCHEMA = json.load(_f)


def fixture(name):
    with open(os.path.join(FIXTURES, name + ".json")) as f:
        return json.load(f)


def keys_anywhere(v):
    """Every object key at any depth."""
    if isinstance(v, dict):
        return set(v) | set().union(*[keys_anywhere(x) for x in v.values()]) if v else set()
    if isinstance(v, list):
        return set().union(*[keys_anywhere(x) for x in v]) if v else set()
    return set()


class StartSession(Tree):
    """start-session on the cloud surface builds the sessions-create body and makes no call: a pure request builder."""

    def req(self, **patch):
        r = fixture("worker.request")
        r.update(patch)
        return {k: v for k, v in r.items() if v is not None}

    def call(self, req, adapter=None, env=None):
        r = subprocess.run([adapter or PLATFORM, "start-session"], input=json.dumps(req), capture_output=True, text=True, env=env)
        lines = r.stdout.strip().splitlines()
        self.assertEqual(len(lines), 1, (r.stdout, r.stderr))
        return r.returncode, json.loads(lines[0]), r.stderr

    def test_the_worker_body_is_the_golden_one(self):
        rc, out, _ = self.call(fixture("worker.request"))
        self.assertEqual((rc, out), (0, fixture("worker.body")))

    def test_the_reviewer_with_the_acceptance_is_the_golden_one(self):
        rc, out, _ = self.call(fixture("reviewer-accepted.request"))
        self.assertEqual((rc, out), (0, fixture("reviewer-accepted.body")))

    def test_the_model_is_always_an_object_with_the_id_and_the_effort(self):
        for model in ("sonnet", "claude-sonnet-5-5", "fable", "claude-opus-5-5"):
            with self.subTest(model=model):
                rc, out, _ = self.call(self.req(model=model))
                self.assertEqual(rc, 0)
                m = out["agent"]["model"]
                self.assertIsInstance(m, dict)
                self.assertEqual(set(m), {"id", "effort"})
                self.assertTrue(m["id"].startswith("claude-"))
                if model.startswith("claude-"):
                    self.assertEqual(m["id"], model)

    def test_an_alias_becomes_the_id_of_its_tier(self):
        for tier, row in CATALOG["tiers"].items():
            with self.subTest(tier=tier):
                rc, out, _ = self.call(self.req(model=row["alias"]))
                self.assertEqual((rc, out["agent"]["model"]["id"]), (0, row["model"]))

    def test_the_effort_comes_from_the_effort_map_of_the_adapter(self):
        self.catalog(lambda c: c["effort"].update(xhigh="extra"))
        rc, out, _ = self.call(self.req(effort="xhigh"), adapter=self.platform)
        self.assertEqual((rc, out["agent"]["model"]["effort"]), (0, "extra"))

    def test_an_effort_with_no_control_is_refused_not_dropped(self):
        self.catalog(lambda c: c["effort"].update(max=None))
        rc, out, err = self.call(self.req(effort="max"), adapter=self.platform)
        self.assertEqual(rc, 2)
        self.assertIn("max", out["error"])
        self.assertIn("max", err)

    def test_optional_parts_are_left_out_or_empty(self):
        rc, out, _ = self.call(self.req(resources=None, vault_ids=None, initial_events=None, budget=None, metadata=None))
        self.assertEqual(rc, 0)
        self.assertEqual((out["resources"], out["vault_ids"], out["metadata"]), ([], [], {}))
        self.assertNotIn("budget", out)
        self.assertNotIn("initial_events", out)

    def test_the_body_never_carries_tools_skills_or_mcp_servers(self):
        for name in ("worker.request", "reviewer-accepted.request"):
            rc, out, _ = self.call(fixture(name))
            self.assertEqual(rc, 0)
            self.assertEqual(keys_anywhere(out["agent"]) & {"tools", "skills", "mcp_servers"}, set())
            self.assertEqual(set(out) & {"tools", "skills", "mcp_servers"}, set())

    def test_a_request_with_tools_skills_or_mcp_servers_is_refused(self):
        for name, key in (("tools", "tools"), ("skills", "skills"), ("mcp-servers", "mcp_servers")):
            with self.subTest(key=key):
                rc, out, err = self.call(fixture("refused/%s.request" % name))
                self.assertEqual(rc, 2)
                self.assertIn(key, out["error"])
                self.assertIn(key, err)

    def test_a_missing_model_effort_or_system_is_refused(self):
        for name, key in (("no-model", "model"), ("no-effort", "effort"), ("no-system", "system")):
            with self.subTest(key=key):
                rc, out, err = self.call(fixture("refused/%s.request" % name))
                self.assertEqual(rc, 2)
                self.assertIn(key, out["error"])
                self.assertIn(key, err)
        for key in ("model", "effort", "system"):
            for empty in (None, ""):
                with self.subTest(key=key, empty=empty):
                    r = self.req()
                    r[key] = empty
                    self.assertEqual(self.call(r)[0], 2)

    def test_a_system_over_100000_characters_is_refused(self):
        rc, out, _ = self.call(self.req(system="x" * 100000))
        self.assertEqual((rc, len(out["agent"]["system"])), (0, 100000))
        rc, out, err = self.call(self.req(system="x" * 100001))
        self.assertEqual(rc, 2)
        self.assertIn("100000", out["error"])
        self.assertIn("100000", err)
        rc, _, _ = self.call(self.req(system="\u00e9" * 100000))          # characters, not bytes
        self.assertEqual(rc, 0)

    def test_a_read_only_base_or_profile_needs_the_acceptance(self):
        for role, profile in (("reviewer", "review"), ("reviewer", None), ("reviewer", "researcher"), ("review", None), ("worker", "auditor"), ("advisor", None)):
            with self.subTest(role=role, profile=profile):
                rc, out, err = self.call(self.req(role=role, profile=profile))
                self.assertEqual(rc, 2)
                self.assertIn("accept", out["error"])
                self.assertIn("qargi provider accept", err)
                rc, out, _ = self.call(self.req(role=role, profile=profile, accept_no_barrier=True))
                self.assertEqual(rc, 0)

    def test_the_reviewer_fixture_without_the_acceptance_is_refused_with_the_command(self):
        rc, out, err = self.call(fixture("refused/reviewer-no-acceptance.request"))
        self.assertEqual(rc, 2)
        self.assertIn("provider accept claude-platform --surface cloud --no-barrier", out["error"])
        self.assertEqual(err, "qargi: " + out["error"] + "\n")

    def test_an_unknown_role_fails_closed_as_read_only(self):
        for role, profile in (("mystery", None), ("worker", "mystery"), ("lead", None)):
            with self.subTest(role=role, profile=profile):
                self.assertEqual(self.call(self.req(role=role, profile=profile))[0], 2)

    def test_a_write_role_needs_no_acceptance(self):
        for role, profile in (("worker", "build"), ("worker", None), ("write", None), ("test", None), ("build", None)):
            with self.subTest(role=role, profile=profile):
                self.assertEqual(self.call(self.req(role=role, profile=profile))[0], 0)

    def test_the_acceptance_must_be_the_boolean_true(self):
        for v in ("true", 1, "yes", {}):
            with self.subTest(v=v):
                self.assertEqual(self.call(self.req(role="reviewer", profile="review", accept_no_barrier=v))[0], 1)
        self.assertEqual(self.call(self.req(role="reviewer", profile="review", accept_no_barrier=False))[0], 2)

    def test_a_verified_barrier_on_cloud_needs_no_acceptance(self):
        def mutate(d):
            d["capabilities"]["read_only_barrier"] = {"value": "yes", "verified_on": "2026-10-31", "source": "test", "note": "a changed copy"}
            d["barrier"] = {"kind": "adapter"}                                   # a claimed barrier needs one behind it, or the adapter refuses the definition
        self.definition("claude-platform", mutate)
        rc, out, _ = self.call(self.req(role="reviewer", profile="review"), adapter=self.platform)
        self.assertEqual(rc, 0, out)

    def test_it_makes_no_transport_call(self):
        log = os.path.join(self.tmp, "calls")
        stub = os.path.join(self.tmp, "stub")
        with open(stub, "w") as f:
            f.write('#!/bin/sh\necho "$@" >> "%s"\nexit 4\n' % log)
        os.chmod(stub, 0o755)
        rc, out, _ = self.call(fixture("worker.request"), env=dict(os.environ, QARGI_TRANSPORT=stub))
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(log))

    def test_credentials_are_neither_needed_nor_echoed(self):
        rc, out, err = self.call(self.req(credentials={"api_key": "SECRET-TEST-VALUE"}))
        self.assertEqual(rc, 0)
        self.assertNotIn("SECRET-TEST-VALUE", json.dumps(out) + err)

    def test_the_local_surface_and_an_unlisted_cloud_are_unsupported(self):
        self.assertEqual(self.call(self.req(surface="local"))[0], 3)
        self.definition("claude-platform", lambda d: d.update(surface="local"))
        self.assertEqual(self.call(self.req(), adapter=self.platform)[0], 3)

    def test_a_bad_request_is_exit_1(self):
        bad = {"no surface": {"surface": None}, "moon": {"surface": "moon"}, "no role": {"role": None}, "role type": {"role": 3},
               "profile type": {"profile": 3}, "no agent id": {"agent_id": None}, "agent id type": {"agent_id": 7},
               "no version": {"agent_version": None}, "version type": {"agent_version": "3"}, "version bool": {"agent_version": True},
               "no environment": {"environment_id": None}, "model type": {"model": 5}, "effort enum": {"effort": "turbo"},
               "model pattern": {"model": "gpt-9"}, "system type": {"system": ["x"]}, "resources type": {"resources": {}},
               "resource item": {"resources": ["x"]}, "vault type": {"vault_ids": "v"}, "vault item": {"vault_ids": [1]},
               "events type": {"initial_events": {}}, "budget type": {"budget": 5}, "metadata type": {"metadata": []},
               "metadata value": {"metadata": {"a": 1}}, "unknown field": {"task": "do it"}, "legacy agent": {"agent": "x"}}
        for label, patch in bad.items():
            with self.subTest(label):
                self.assertEqual(self.call(self.req(**patch))[0], 1)
        for raw in ("not json", "[]", ""):
            r = subprocess.run([PLATFORM, "start-session"], input=raw, capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)


class StartSessionSchema(unittest.TestCase):
    """The request and the response of start-session, and the optional effort of provision, in lib/providers/adapter-schema.json."""

    def test_the_goldens_and_the_refusals_are_in_the_schema(self):
        for name in ("worker", "reviewer-accepted"):
            self.assertEqual(validate.problems(SCHEMA, "start-session", "request", fixture(name + ".request")), [])
            self.assertEqual(validate.problems(SCHEMA, "start-session", "response", fixture(name + ".body")), [])
        self.assertEqual(validate.problems(SCHEMA, "start-session", "error", {"error": "refused"}), [])

    def test_the_schema_keeps_the_old_session_shape_and_closes_the_new_one(self):
        old = {"surface": "cloud", "agent": "demo-build", "task": "t", "budget_cents": 100}
        self.assertEqual(validate.problems(SCHEMA, "start-session", "request", old), [])
        self.assertEqual(validate.problems(SCHEMA, "start-session", "response", {"session_id": "s", "state": "running"}), [])
        self.assertNotEqual(validate.problems(SCHEMA, "start-session", "request", dict(fixture("worker.request"), extra=1)), [])
        self.assertNotEqual(validate.problems(SCHEMA, "start-session", "request", {"surface": "cloud"}), [])
        body = fixture("worker.body")
        body["agent"]["model"] = "claude-sonnet-5-5"                  # a plain string would reset the effort
        self.assertNotEqual(validate.problems(SCHEMA, "start-session", "response", body), [])

    def test_provision_takes_an_optional_effort(self):
        req = {"surface": "cloud", "project": "p", "role": "worker", "mode": "plan"}
        self.assertEqual(validate.problems(SCHEMA, "provision", "request", req), [])
        self.assertEqual(validate.problems(SCHEMA, "provision", "request", dict(req, effort="high")), [])
        self.assertNotEqual(validate.problems(SCHEMA, "provision", "request", dict(req, effort="turbo")), [])
        self.assertNotEqual(validate.problems(SCHEMA, "provision", "request", dict(req, tools=[])), [])


class Hardcodes(unittest.TestCase):
    def test_no_model_id_outside_the_descriptors_and_the_command_table(self):
        pat = re.compile(r"claude-(haiku|sonnet|opus|fable)")
        found = []
        for top in ("lib", "bin"):
            for dp, dn, fn in os.walk(os.path.join(ROOT, top)):
                dn[:] = [d for d in dn if d != "__pycache__"]
                for f in fn:
                    p = os.path.join(dp, f)
                    rel = os.path.relpath(p, ROOT)
                    if rel.startswith("lib/providers/") or rel == "lib/commands.py":
                        continue
                    with open(p, errors="replace") as fh:
                        found += ["%s:%d" % (rel, i) for i, ln in enumerate(fh, 1) if pat.search(ln)]
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()

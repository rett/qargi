#!/usr/bin/env python3
"""The lead_session of a runtime definition (lib/providers/schema-2.json $defs/lead_session; lib/provider.py lead_session_of and the rules of
_lead_session_problems): the values the shipped definitions carry, and each rule broken once, on a copy of the shipped definition.
Run: python3 tests/test_lead_hooks.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import copy, json, os, shlex, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "lib")
sys.path.insert(0, LIB)
import provider as P  # noqa: E402
import supervise  # noqa: E402


def shipped(name):
    with open(os.path.join(LIB, "providers", name + ".json")) as f:
        return json.load(f)


CODE, CODEX = shipped("claude-code"), shipped("codex")


def fails(d, name):
    return [m for lvl, m in P.validate2(d, name) if lvl == "fail"]


def code(**over):
    """A copy of the shipped claude-code definition without its contract addenda (their files stay in the shipped directory), with the
    start hook keys in `over` set (a value of None deletes the key)."""
    d = copy.deepcopy(CODE)
    d["resources"].pop("contract_addenda", None)
    for k, v in over.items():
        if v is None:
            d["lead_session"]["start_hook"].pop(k, None)
        else:
            d["lead_session"]["start_hook"][k] = v
    return d


class Shipped(unittest.TestCase):
    def test_claude_code_has_the_start_hook_the_run_events_and_the_cap(self):
        ls = CODE["lead_session"]
        h = ls["start_hook"]
        self.assertEqual((h["event"], h["pointer"], h["env_file"], h["disable_pointer"]), ("SessionStart", "/hooks/SessionStart", "CLAUDE_ENV_FILE", "/disableAllHooks"))
        self.assertEqual((h["settings"], h["sources"]), (["user", "project", "project-local"], ["startup", "resume", "clear", "compact"]))
        self.assertEqual(h["entry"], {"hooks": [{"type": "command", "command": "{qargi} hook session-start --runtime {runtime}", "timeout": 30}]})
        self.assertEqual(h["input"], {"session_id_pointer": "/session_id", "source_pointer": "/source", "max_bytes": 65536})
        self.assertEqual(h["output"], {"message_pointer": "/systemMessage", "context_pointer": "/hookSpecificOutput/additionalContext",
                                       "event_pointer": "/hookSpecificOutput/hookEventName"})
        self.assertIsNone(h["verified_on"])                  # read in the runtime's documentation; no real session has shown it
        self.assertTrue(h["source"])
        self.assertEqual(ls["context_cap_chars"], 10000)
        self.assertIn("not verified on a real session", ls["cap_source"])

    def test_the_env_file_and_the_scopes_are_ones_of_the_definition(self):
        h = CODE["lead_session"]["start_hook"]
        self.assertIn(h["env_file"], CODE["resources"]["shell"]["file_env"])
        self.assertTrue(set(h["settings"]) <= {f["scope"] for f in CODE["resources"]["settings"]["files"]})

    def test_the_run_events_are_the_seven_verbs_of_the_hook_in_the_order_of_supervise(self):
        ev = CODE["lead_session"]["run_events"]
        self.assertEqual([e["verb"] for e in ev], list(supervise.EVENTS))
        self.assertEqual({e["event"]: e["verb"] for e in ev}, {"SubagentStart": "subagent-start", "SubagentStop": "subagent-stop", "PostToolUse": "tool-use",
                         "PostToolUseFailure": "tool-failure", "Notification": "notification", "StopFailure": "stop-failure", "PreCompact": "pre-compact"})
        self.assertEqual({e["timeout"] for e in ev}, {5})

    def test_the_schema_and_hook_sh_take_exactly_the_verbs_of_supervise(self):
        self.assertEqual(P.schema2()["$defs"]["lead_session"]["properties"]["run_events"]["items"]["properties"]["verb"]["enum"], list(supervise.EVENTS))
        with open(os.path.join(LIB, "hook.sh")) as f:
            arm = [l.strip() for l in f if l.startswith("  subagent-start|")]
        self.assertEqual(arm, ["|".join(supervise.EVENTS) + ")"])

    def test_the_start_command_of_each_definition_runs_as_it_stands(self):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t)
        repo, conf = os.path.join(t, "repo"), os.path.join(t, "home", ".qargi", "config", "projects")
        os.makedirs(conf)
        subprocess.run(["git", "init", "-q", repo], check=True)
        with open(os.path.join(conf, "demo.json"), "w") as f:
            json.dump({"schema": 1, "project": "demo", "repo": {"path": repo}}, f)
        env = {k: v for k, v in os.environ.items() if k not in ("QARGI_CONF", "QARGI_STATE")}      # those of hermetic, which win over HOME
        env["HOME"] = os.path.join(t, "home")
        ran = 0
        for name in P.names():
            for entry in ((P.lead_session_of(name).get("start_hook") or {}).get("entry") or {}).get("hooks", []):
                ran += 1
                command = entry["command"].replace("{qargi}", shlex.quote(os.path.join(HERE, "..", "bin", "qargi"))).replace("{runtime}", name)
                self.assertNotIn("{", command)
                r = subprocess.run(command, shell=True, cwd=repo, env=env, input="{}", capture_output=True, text=True, timeout=120)
                self.assertEqual((r.returncode, r.stderr), (0, ""), command)
                self.assertIn("The owner's rules for demo", json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"])
        self.assertGreater(ran, 0)

    def test_the_printed_hooks_are_the_run_events_of_the_definition(self):
        self.addCleanup(setattr, P, "lead_session_of", P.lead_session_of)
        P.lead_session_of = lambda name: {"run_events": [{"event": "Other", "verb": "tool-use", "timeout": 9}]}
        self.assertEqual(supervise.hooks_snippet("q"), {"hooks": {"Other": [{"hooks": [{"type": "command", "command": "q hook tool-use", "timeout": 9}]}]}})
        P.lead_session_of = lambda name: {}
        self.assertRaisesRegex(ValueError, "cannot be read", supervise.hooks_snippet)

    def test_codex_claims_no_start_hook_and_no_run_events(self):
        ls = CODEX["lead_session"]
        self.assertEqual((ls["start_hook"], ls["run_events"], ls["context_cap_chars"], ls["shell_markers"], ls["programs"]), (None, [], 7500, [], ["codex"]))
        self.assertIn("estimate", ls["cap_source"])

    def test_what_shows_a_session_is_required_and_is_a_list_of_names(self):
        for key in ("shell_markers", "programs"):
            for v in (None, "claude", [""], [7]):
                d = code()
                if v is None:
                    del d["lead_session"][key]
                else:
                    d["lead_session"][key] = v
                got = fails(d, "claude-code")
                self.assertTrue(got and all("lead_session" in m and key in m for m in got), (key, v, got))

    def test_both_shipped_definitions_are_valid(self):
        self.assertEqual(fails(code(), "claude-code"), [])
        self.assertEqual(fails(CODEX, "codex"), [])

    def test_the_shipped_cloud_runtime_has_none(self):
        self.assertNotIn("lead_session", shipped("claude-platform"))
        self.assertEqual(P.lead_session_of("claude-platform"), {})

    def test_lead_session_of_returns_a_copy_of_the_shipped_object(self):
        self.assertEqual(P.lead_session_of("claude-code"), CODE["lead_session"])
        self.assertEqual(P.lead_session_of("codex"), CODEX["lead_session"])
        got = P.lead_session_of("claude-code")
        got["context_cap_chars"] = 1
        self.assertEqual(P.lead_session_of("claude-code")["context_cap_chars"], 10000)

    def test_lead_session_of_refuses_a_name_that_is_no_runtime(self):
        with self.assertRaises(P.ProviderError):
            P.lead_session_of("no-such-runtime")


class Rules(unittest.TestCase):
    """Each rule broken once, and nothing else is reported."""

    def one(self, d, needle, name="claude-code"):
        f = fails(d, name)
        self.assertEqual(len(f), 1, f)
        self.assertIn(needle, f[0])

    def test_env_file_must_be_a_file_variable_of_the_shell_resource(self):
        self.one(code(env_file="HOME"), "lead_session.start_hook.env_file: 'HOME' is not one of resources.shell.file_env (CLAUDE_ENV_FILE)")

    def test_env_file_with_no_shell_resource_fails(self):
        d = code()
        del d["resources"]["shell"]
        self.one(d, "the definition has none")

    def test_a_file_env_that_is_no_list_is_reported_by_the_schema_alone(self):
        for v in (7, True, "CLAUDE_ENV_FILE", None):
            d = code()
            d["resources"]["shell"]["file_env"] = v
            self.one(d, "resources.shell.file_env: %s is not of type array" % P._show(v))

    def test_a_settings_files_value_that_is_no_list_breaks_no_rule_of_lead_session(self):
        # validate2 itself fails on such a value in an older rule of resources (on the backlog), so the rules are called alone here.
        for v in (7, True, "user", None):
            d = code()
            d["resources"]["settings"]["files"] = v
            self.assertEqual(P._lead_session_problems(d["lead_session"], d["resources"]), [], v)

    def test_a_resources_or_shell_that_is_no_object_is_reported_by_the_schema_alone(self):
        for v in (7, [], "shell"):
            with self.subTest("resources %r" % (v,)):
                d = code()
                d["resources"] = v
                self.one(d, "resources: %s is not of type object, null" % P._show(v))
            with self.subTest("shell %r" % (v,)):
                d = code()
                d["resources"]["shell"] = v
                self.one(d, "resources.shell: %s is not of type object, null" % P._show(v))

    def test_a_settings_resource_that_is_no_object_breaks_no_rule_of_lead_session(self):
        # an older rule of resources also reports the scopes of skills.exclusion then, so only the schema's error and the absence of a
        # lead_session failure are checked.
        for v in (7, [], "settings"):
            with self.subTest(v):
                d = code()
                d["resources"]["settings"] = v
                f = fails(d, "claude-code")
                self.assertIn("resources.settings: %s is not of type object, null" % P._show(v), f)
                self.assertEqual([m for m in f if m.startswith("lead_session")], [], f)

    def test_a_null_shell_or_settings_resource_has_none(self):
        d = code()
        d["resources"]["shell"] = None
        self.one(d, "lead_session.start_hook.env_file: 'CLAUDE_ENV_FILE' is not one of resources.shell.file_env (the definition has none)")
        d = code()
        d["resources"]["settings"] = None
        f = [m for m in fails(d, "claude-code") if m.startswith("lead_session")]
        self.assertEqual(len(f), 3, f)
        self.assertTrue(all("is not a scope of resources.settings.files (the definition has none)" in m for m in f), f)

    def test_a_settings_scope_must_be_a_scope_of_the_settings_files(self):
        self.one(code(settings=["user", "managed"]), "lead_session.start_hook.settings: 'managed' is not a scope of resources.settings.files (user, project, project-local)")

    def test_each_pointer_must_be_a_json_pointer(self):
        for key in ("pointer", "disable_pointer"):
            for bad in ("hooks/SessionStart", "/", "/a//b", ""):
                with self.subTest("%s %r" % (key, bad)):
                    self.one(code(**{key: bad}), "lead_session.start_hook.%s: %s is not a JSON pointer" % (key, repr(bad)))
        for blk, key in (("input", "session_id_pointer"), ("input", "source_pointer"), ("output", "message_pointer"), ("output", "context_pointer"), ("output", "event_pointer")):
            with self.subTest("%s %s" % (blk, key)):
                d = code()
                d["lead_session"]["start_hook"][blk][key] = "systemMessage"
                self.one(d, "lead_session.start_hook.%s.%s: 'systemMessage' is not a JSON pointer" % (blk, key))

    def test_a_null_disable_pointer_and_a_null_env_file_are_none(self):
        self.assertEqual(fails(code(disable_pointer=None, env_file=None), "claude-code"), [])
        d = code()
        d["lead_session"]["start_hook"]["disable_pointer"] = None
        d["lead_session"]["start_hook"]["env_file"] = None
        self.assertEqual(fails(d, "claude-code"), [])

    def test_the_entry_command_must_hold_the_qargi_placeholder(self):
        self.one(code(entry={"hooks": [{"type": "command", "command": "qargi hook session-start", "timeout": 30}]}), "does not hold {qargi} and `hook session-start`")

    def test_the_entry_command_must_call_hook_session_start(self):
        self.one(code(entry={"hooks": [{"type": "command", "command": "{qargi} lead start", "timeout": 30}]}), "does not hold {qargi} and `hook session-start`")

    def test_every_command_of_the_entry_is_held_to_it(self):
        good = {"type": "command", "command": "{qargi} hook session-start", "timeout": 30}
        self.one(code(entry={"hooks": [good, {"type": "command", "command": "{qargi} hook tool-use"}]}), "'{qargi} hook tool-use' does not hold")

    def test_an_entry_with_no_command_fails(self):
        good = {"type": "command", "command": "{qargi} hook session-start", "timeout": 30}
        for entry in ({"hooks": []}, {"hooks": [{"type": "command"}]}, {"hooks": [{"command": 7}]}, {"matcher": "x"},
                      {"hooks": ["junk", good]}, {"hooks": [good, 7]}, {"hooks": [good, None]}):
            with self.subTest(entry):
                self.one(code(entry=entry), "lead_session.start_hook.entry: it needs a hooks list whose items each have a command")

    def test_a_run_event_verb_must_be_one_of_the_seven(self):
        d = code()
        d["lead_session"]["run_events"][0]["verb"] = "session-start"
        self.one(d, "lead_session.run_events[0].verb: 'session-start' is not one of subagent-start, subagent-stop, tool-use,")

    def test_a_run_event_verb_is_listed_once(self):
        d = code()
        d["lead_session"]["run_events"].append(dict(d["lead_session"]["run_events"][2]))
        self.one(d, "lead_session.run_events[7].verb: 'tool-use' is listed twice")

    def test_a_run_event_timeout_is_a_bounded_whole_number(self):
        for bad in (0, 601, -5):
            with self.subTest(bad):
                d = code()
                d["lead_session"]["run_events"][1]["timeout"] = bad
                self.one(d, "lead_session.run_events[1].timeout: %d is not a whole number of seconds from 1 to 600" % bad)

    def test_the_input_limit_is_a_bounded_whole_number(self):
        for bad in (0, 1023, 1048577):
            with self.subTest(bad):
                d = code()
                d["lead_session"]["start_hook"]["input"]["max_bytes"] = bad
                self.one(d, "lead_session.start_hook.input.max_bytes: %d is not a whole number from 1024 to 1048576" % bad)

    def test_the_cap_is_a_whole_number_from_2000_to_100000_or_null(self):
        for bad in (0, 1999, 100001, -1):
            with self.subTest(bad):
                d = code()
                d["lead_session"]["context_cap_chars"] = bad
                self.one(d, "lead_session.context_cap_chars: %d is not a whole number from 2000 to 100000, or null" % bad)
        for ok in (2000, 100000, None):
            with self.subTest(ok):
                d = code()
                d["lead_session"]["context_cap_chars"] = ok
                self.assertEqual(fails(d, "claude-code"), [])

    def test_a_cap_that_is_not_a_whole_number_fails_by_the_schema(self):
        for bad in (10000.5, "10000", True):
            with self.subTest(bad):
                d = code()
                d["lead_session"]["context_cap_chars"] = bad
                self.one(d, "lead_session.context_cap_chars: %s is not of type integer, null" % P._show(bad))

    def test_the_schema_holds_the_shape(self):
        d = code()
        d["lead_session"]["start_hook"]["extra"] = 1
        self.one(d, "lead_session.start_hook.extra: additional property is not allowed")
        d = code()
        del d["lead_session"]["start_hook"]["verified_on"]
        self.one(d, "lead_session.start_hook: missing required property 'verified_on'")
        d = code()
        d["lead_session"]["start_hook"]["verified_on"] = "yesterday"
        self.one(d, "lead_session.start_hook.verified_on: 'yesterday' is not a date")
        d = code()
        d["lead_session"]["start_hook"]["sources"] = []
        self.one(d, "lead_session.start_hook.sources: needs at least 1 item")
        d = code()
        d["lead_session"]["run_events"][0]["extra"] = 1
        self.one(d, "lead_session.run_events[0].extra: additional property is not allowed")
        d = code()
        d["lead_session"]["unknown"] = 1
        self.one(d, "lead_session.unknown: additional property is not allowed")
        d = code()
        d["lead_session"] = "none"
        self.one(d, "lead_session: 'none' is not of type object")

    def test_an_extension_cannot_add_it(self):
        ext = {"schema": 2, "kind": "extension", "extension": "addon", "extends": "claude-code", "surface": "local", "provides": [],
               "adds": {"capabilities": {}, "lead_session": {"context_cap_chars": 5000}}}
        f = [m for lvl, m in P.validate2(ext, "addon") if lvl == "fail"]
        self.assertTrue(any("adds.lead_session" in m and "additional property is not allowed" in m for m in f), f)

    def test_a_definition_without_it_is_valid(self):
        d = code()
        del d["lead_session"]
        self.assertEqual(fails(d, "claude-code"), [])


class Reader(unittest.TestCase):
    """lead_session_of(name, root=...) on a providers directory of a test."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lh.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "providers")
        os.makedirs(self.root)
        shutil.copy(os.path.join(LIB, "providers", "schema-2.json"), self.root)

    def put(self, d, name="claude-code"):
        with open(os.path.join(self.root, name + ".json"), "w") as f:
            json.dump(d, f)

    def test_a_definition_with_none_gives_an_empty_object(self):
        d = code()
        del d["lead_session"]
        self.put(d)
        self.assertEqual(P.lead_session_of("claude-code", root=self.root), {})

    def test_a_valid_object_is_returned(self):
        self.put(code())
        self.assertEqual(P.lead_session_of("claude-code", root=self.root), CODE["lead_session"])

    def test_a_rule_that_is_broken_is_an_error_and_never_an_empty_answer(self):
        self.put(code(env_file="HOME"))
        with self.assertRaises(P.ProviderError) as c:
            P.lead_session_of("claude-code", root=self.root)
        self.assertIn("provider claude-code is invalid: lead_session.start_hook.env_file: 'HOME' is not one of resources.shell.file_env", str(c.exception))

    def test_an_explicit_null_is_an_error_and_never_an_empty_answer(self):
        d = code()
        d["lead_session"] = None
        self.put(d)
        with self.assertRaises(P.ProviderError) as c:
            P.lead_session_of("claude-code", root=self.root)
        self.assertIn("lead_session: null is not of type object", str(c.exception))

    def test_a_shape_that_is_wrong_is_an_error_too(self):
        d = code()
        d["lead_session"]["context_cap_chars"] = "10000"
        self.put(d)
        with self.assertRaises(P.ProviderError) as c:
            P.lead_session_of("claude-code", root=self.root)
        self.assertIn("lead_session.context_cap_chars: '10000' is not of type integer, null", str(c.exception))
        d = code()
        d["lead_session"] = []
        self.put(d)
        with self.assertRaises(P.ProviderError):
            P.lead_session_of("claude-code", root=self.root)


if __name__ == "__main__":
    unittest.main()

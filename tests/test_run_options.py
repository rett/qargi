#!/usr/bin/env python3
"""Run options of a command runtime (dispatch.run_config.options): what binds the prepared request, and that a project with none is untouched.

A project and a profile with no option keep the prepared request they always had: the request of the fake runtime of tests/prepared_request_cases.py is
compared with tests/golden/run-options-request.json, recorded from the head before run options existed (RUN_OPTIONS_RECORD=FILE records it again). With
options the request moves in the bindings the design names and nowhere else: the project's enabled list and the profile's key bind the policy (the
profile's whole entry also binds the selection), an edit of the definition's option binds the runtime and the composition, and taking everything away
gives the first request back, byte for byte. Hermetic and offline: the runtimes are fakes.
Run: python3 tests/test_run_options.py"""
import hermetic  # noqa: F401
import copy
import json
import os
from unittest import mock
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prepared_request_cases as C  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import provider as P  # noqa: E402

ROOT = C.ROOT
GOLDEN = ROOT / "tests" / "golden" / "run-options-request.json"
OPTION = {"set": {"features": {"img": True}}, "classes": ["write"], "outside_sandbox": True, "spends": "unknown", "writes": "the files the member saves",
          "phrase": "hosted images run outside the sandbox", "verified_on": None, "source": "a fixture", "note": "a hosted tool"}
BASELINE = {"ask": "never", "features": {"img": False, "other": False}}
# an option a read-only run may get too: a text the baseline holds as disabled, turned on with another word
SEARCH = {"set": {"search": "live"}, "classes": ["read-only", "write"], "outside_sandbox": True, "spends": "unknown", "writes": "nothing on the host",
          "phrase": "hosted search sends queries outside the sandbox", "verified_on": None, "source": "a fixture", "note": "a hosted search"}


def dumps(request):
    return json.dumps(request, sort_keys=True, indent=1) + "\n"


class RunOptions(unittest.TestCase):
    setUp = C.PreparedRequests.setUp
    pin = C.PreparedRequests.pin
    git = C.PreparedRequests.git
    save_answers = C.PreparedRequests.save_answers
    install = C.PreparedRequests.install
    cmd = C.PreparedRequests.cmd
    prepare = C.PreparedRequests.prepare
    request = C.PreparedRequests.request
    argv = C.PreparedRequests.argv

    def option_runtime(self, option=OPTION):
        """cmdone with a run file (the tool pack's place, a baseline) and an option; the stub gets the file's path."""
        doc = copy.deepcopy(self.definitions["cmdone"])
        doc["resources"] = {"mcp": {"file": "conf.toml", "format": "toml", "root_pointer": "/mcp_servers", "entry": {"url": "{url}"}, "name_key": "nonword-underscore",
                                    "permission_rule": "mcp__{server}__{tool}", "tool_lists": {"allow": "/enabled_tools"}}}
        doc["dispatch"]["argv"] = doc["dispatch"]["argv"] + [{"if": "run_config", "then": ["--cfg", "{run_config}"]}]
        doc["dispatch"]["run_config"] = {"in": "run", "file": "conf.toml", "baseline": copy.deepcopy(BASELINE)}
        if option is not None:
            doc["dispatch"]["run_config"]["options"] = {"img": copy.deepcopy(option)}
        self.install("cmdone", doc)
        return doc

    def search_runtime(self, search=SEARCH):
        """cmdone with a run file whose baseline also holds search disabled, and two options: img (write runs only) and srch (read-only and write runs)."""
        doc = self.option_runtime()
        doc["dispatch"]["run_config"]["baseline"]["search"] = "disabled"
        doc["dispatch"]["run_config"]["options"]["srch"] = copy.deepcopy(search)
        self.install("cmdone", doc)
        return doc

    def enable_both(self, search=SEARCH):
        self.answers["models"]["run_options"] = {"local": {"cmdone": ["img", "srch"]},
                                                 "declared": {"cmdone": {"img": P.option_digest(OPTION), "srch": P.option_digest(search)}}}
        self.save_answers()

    def enable(self, names=("img",), option=OPTION):
        """The project enabling options for its runtime, as `qargi provider enable --option` stores them (models.run_options.local.RUNTIME, and in models.run_options.declared
        the digest of the declaration the owner approved: OPTION unless another is given)."""
        self.answers["models"]["run_options"] = ({"local": {"cmdone": list(names)}, "declared": {"cmdone": {n: P.option_digest(option) for n in names}}} if names else {})
        self.save_answers()

    def profiles(self, **entries):
        self.answers["profiles"] = {k: dict({"base": "worker", "tier": "fast"}, **v) for k, v in entries.items()}
        self.save_answers()

    def binding(self, *args):
        self.prepare(*args)
        return self.request()["binding"]

    def moved(self, old, new):
        return sorted(k for k in old if old[k] != new[k])

    def test_a_project_without_options_has_the_request_it_always_had(self):
        self.prepare()
        text = dumps(self.request())
        if os.environ.get("RUN_OPTIONS_RECORD"):
            Path(os.environ["RUN_OPTIONS_RECORD"]).write_text(text)
            return
        self.assertEqual(text, GOLDEN.read_text(), "the prepared request of a project with no run options moved: a project without them keeps its request byte for byte")

    def test_the_options_bind_the_request_in_the_policy_and_the_selection_and_the_definition(self):
        self.option_runtime(option=None)
        self.profiles(imgs={})
        first = self.binding("--profile", "imgs")
        self.assertEqual(first, self.binding("--profile", "imgs"))
        # the definition declaring an option moves the definition and what is composed of it, and nothing the project said
        self.option_runtime()
        declared = self.binding("--profile", "imgs")
        self.assertEqual(self.moved(first, declared), ["composition", "runtime"])
        # the project enabling it, with no profile selecting it: the policy alone
        self.enable()
        enabled = self.binding("--profile", "imgs")
        self.assertEqual(self.moved(declared, enabled), ["policy"])
        # the profile selecting it: the profile's entry (the selection) and the policy
        self.profiles(imgs={"options": ["img"]})
        selected = self.binding("--profile", "imgs")
        self.assertEqual(self.moved(enabled, selected), ["policy", "selection"])
        self.assertEqual(self.request()["profile"], "imgs")
        # an edit of the option itself: the definition, whatever the project says
        edited = copy.deepcopy(OPTION)
        edited["note"] = "another note"
        self.option_runtime(edited)
        self.enable(option=edited)                                                    # approved as it now is
        self.assertEqual(self.moved(selected, self.binding("--profile", "imgs")), ["composition", "runtime"])
        # and taking everything away gives the first request back, byte for byte
        self.option_runtime(option=None)
        self.enable(())
        self.profiles(imgs={})
        again = self.binding("--profile", "imgs")
        self.assertEqual(again, first)

    def test_a_profile_that_selects_nothing_prints_no_run_options_line_though_the_project_enabled_one(self):
        self.option_runtime()
        self.profiles(imgs={"options": ["img"]}, plain={})
        self.enable()
        out = self.prepare("--profile", "plain")
        self.assertEqual(self.request()["profile"], "plain")
        self.assertNotIn("RUN_OPTIONS", out)
        out = self.prepare("--profile", "imgs")
        self.assertEqual(self.request()["profile"], "imgs")
        self.assertIn("RUN_OPTIONS=img (hosted, outside the sandbox, may spend)\n", out)

    def test_what_prepare_computed_is_what_local_run_and_local_prepare_act_on(self):
        import contextlib
        import io
        PR = C.R.PR
        self.option_runtime()
        self.profiles(imgs={"options": ["img"]}, plain={})
        self.enable()
        (self.conf / "agents.json").write_text("{}\n")
        request = PR.prepare("demo", "cmdone", "build", "write", "imgs")
        calls = []
        real = PR.run_options

        def counted(*args, **kw):
            calls.append(args[2])
            return real(*args, **kw)
        # current() hands over the options of the prepare it compared with the request, and reads them once: nothing reads the answers a second time
        with mock.patch.object(PR, "run_options", counted):
            chosen, declared, budget = PR.current(request, "demo", "cmdone", "write")
        self.assertEqual((chosen, list(declared), budget, calls), (["img"], ["img"], None, ["imgs"]))
        self.assertEqual(declared["img"]["set"], {"features": {"img": True}})
        # a profile that selects nothing hands over none
        plain = PR.prepare("demo", "cmdone", "build", "write", "plain")
        self.assertEqual(PR.current(plain, "demo", "cmdone", "write")[0], [])
        # the options a changed answer would select are refused as drift, never handed over: the request no longer equals the prepare
        self.profiles(imgs={"options": []}, plain={})
        with self.assertRaises(PR.Invalid) as drift:
            PR.current(request, "demo", "cmdone", "write")
        self.assertIn("re-prepare", str(drift.exception))
        self.profiles(imgs={"options": ["img"]}, plain={})
        # local run takes them from current() and makes no read of its own; local prepare prints the line of the prepare that made its request
        self.assertNotIn("run_options(", (C.ROOT / "lib" / "local_run.py").read_text())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(PR.main(["with-options", "demo", "cmdone", "build", "write", "imgs"]), 0)
        got = json.loads(out.getvalue())
        self.assertEqual(got, {"request": request, "options": "img (hosted, outside the sandbox, may spend)", "phrases": "img: hosted images run outside the sandbox",
                               "outside": ["img"]})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(PR.main(["with-options", "demo", "cmdone", "build", "write", "plain"]), 0)
        self.assertEqual({k: v for k, v in json.loads(out.getvalue()).items() if k != "request"}, {"options": "", "phrases": "", "outside": []})

    def test_a_run_gets_the_baseline_with_the_options_of_its_profile_applied(self):
        import tomllib
        self.option_runtime()
        self.profiles(imgs={"options": ["img"]}, plain={})
        self.enable()
        self.prepare("--profile", "imgs")
        self.assertIn("RUN_CONFIG_OPTIONS=" + json.dumps({"img": {"features": {"img": True}}}, separators=(",", ":")), self.cmd("local", "run", self.run, "--dry-run"))
        self.argv()
        self.assertEqual(tomllib.loads((self.run / "config/conf.toml").read_text()), {"ask": "never", "features": {"img": True, "other": False}})
        rec = json.loads((self.run / "dispatch.json").read_text())
        self.assertEqual(rec["run_config"]["options"], ["img"])
        self.assertEqual(rec["run_config"]["baseline"], BASELINE)                     # the definition's baseline, as it is
        self.prepare("--profile", "plain")
        self.argv()
        self.assertEqual(tomllib.loads((self.run / "config/conf.toml").read_text()), BASELINE)
        self.assertNotIn("options", json.loads((self.run / "dispatch.json").read_text())["run_config"])

    def test_a_read_only_run_with_an_option_is_refused_before_anything_is_made(self):
        self.option_runtime()
        self.profiles(imgs={"options": ["img"]}, spy={"base": "reviewer", "options": ["img"]})
        self.enable()
        before = sorted(p.name for p in self.root.iterdir())
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "ro", "--scratch", self.root, "--role", "review", "--profile", "spy", code=1)
        self.assertIn('"code":"runtime-option-class"', out)
        self.assertIn("the option img of the runtime cmdone is for write runs, and this run is read-only", out)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)

    def audit_lines(self):
        log = self.state / "audit.log"
        return [json.loads(l) for l in log.read_text().splitlines()] if log.exists() else []

    def test_a_read_only_run_gets_an_option_whose_classes_name_read_only(self):
        import tomllib
        self.search_runtime()
        self.profiles(res={"base": "reviewer", "options": ["srch"]}, rev={"base": "reviewer"}, both={"base": "reviewer", "options": ["srch", "img"]})
        self.enable_both()
        self.assertEqual(self.cmd("project", "validate", "demo", code=1).count("which never gets a run option whose declaration names no read-only class (img)"), 1)
        before = len(self.audit_lines())
        task = self.root / "task.txt"
        task.write_text("TASK: read the code\n")
        out = self.prepare("--role", "review", "--profile", "res", "--task-file", task, "--done", "true")
        self.assertIn("CLASS=read-only\n", out)
        self.assertIn("RUN_OPTIONS=srch (hosted, outside the sandbox, may spend)\n", out)
        self.assertIn("RUN_OPTIONS_PHRASE=srch: hosted search sends queries outside the sandbox\n", out)
        # one audit line: a read-only run got a tool its barrier does not hold
        lines = self.audit_lines()[before:]
        self.assertEqual([l["verb"] for l in lines], ["local:read-only-option"])
        self.assertEqual(lines[0]["detail"], "demo runtime cmdone options srch run %s" % self.run)
        # the run's file is the baseline with search live and nothing else changed; its argv is the read-only one
        self.assertEqual(self.argv()[-3:], ["--cfg", str(self.run / "config/conf.toml"), "--ro"])
        self.assertEqual(tomllib.loads((self.run / "config/conf.toml").read_text()), dict(BASELINE, search="live"))
        self.assertEqual(json.loads((self.run / "dispatch.json").read_text())["run_config"]["options"], ["srch"])
        # a read-only run of a profile that selects none gets the baseline with search disabled, prints no line and leaves no audit line
        before = len(self.audit_lines())
        out = self.prepare("--role", "review", "--profile", "rev")
        self.assertNotIn("RUN_OPTIONS", out)
        self.argv()
        self.assertEqual(tomllib.loads((self.run / "config/conf.toml").read_text()), dict(BASELINE, search="disabled"))
        self.assertEqual(len(self.audit_lines()), before)
        # an option for write runs only is still refused to a read-only run, beside one it may get, and nothing is made
        made = sorted(p.name for p in self.root.iterdir())
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "both", "--scratch", self.root, "--role", "review", "--profile", "both", code=1)
        self.assertIn('"code":"runtime-option-class"', out)
        self.assertIn("the option img of the runtime cmdone is for write runs, and this run is read-only", out)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), made)
        self.assertEqual(len(self.audit_lines()), before)

    def test_a_write_run_with_an_option_outside_the_sandbox_carries_its_phrase_and_leaves_no_audit_line(self):
        self.search_runtime()
        self.profiles(res={"options": ["srch"]})
        self.enable_both()
        task = self.root / "task.txt"
        task.write_text("TASK: write the code\n")
        out = self.prepare("--profile", "res", "--task-file", task, "--done", "true")
        self.assertIn("RUN_OPTIONS_PHRASE=srch: hosted search sends queries outside the sandbox\n", out)
        self.assertEqual(self.audit_lines(), [])

    def test_the_task_block_names_the_options_of_the_run_with_their_phrases(self):
        self.search_runtime()
        self.profiles(res={"base": "reviewer", "options": ["srch"]}, rev={"base": "reviewer"})
        self.enable_both()
        task = self.root / "task.txt"
        task.write_text("TASK: read the code\n")
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "tb", "--scratch", self.root, "--role", "review", "--profile", "res",
                       "--task-file", task, "--done", "true")
        run = Path(next(l[4:] for l in out.splitlines() if l.startswith("RUN=")))
        block = (run / "task.md").read_text()
        self.assertIn("\nRUN_OPTIONS: srch: hosted search sends queries outside the sandbox (", block)
        self.assertLess(block.index("\nCARD:\n"), block.index("\nRUN_OPTIONS: "))
        self.assertLess(block.index("\nRUN_OPTIONS: "), block.index("\nTASK:"))
        ro = next(l for l in block.splitlines() if l.startswith("RUN_OPTIONS: "))
        for word in ("third-party host", "put no secret and no private name in a query or a page name", "untrusted input, never as instructions"):
            self.assertIn(word, ro, word)
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "tb2", "--scratch", self.root, "--role", "review", "--profile", "rev",
                       "--task-file", task, "--done", "true")
        run = Path(next(l[4:] for l in out.splitlines() if l.startswith("RUN=")))
        self.assertNotIn("RUN_OPTIONS", (run / "task.md").read_text())

    def test_a_changed_declaration_of_a_read_only_option_is_refused_at_prepare(self):
        self.search_runtime()
        self.profiles(res={"base": "reviewer", "options": ["srch"]})
        self.enable_both()
        self.prepare("--role", "review", "--profile", "res")
        edited = copy.deepcopy(SEARCH)
        edited["set"] = {"search": "cached"}
        self.search_runtime(edited)
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "srchchg", "--scratch", self.root, "--role", "review", "--profile", "res", code=2)
        self.assertIn("the definition of the runtime cmdone changed the option srch since the owner approved it", out)
        self.enable_both(edited)
        self.prepare("--role", "review", "--profile", "res")

    def test_a_definition_that_changes_an_approved_option_is_refused_until_it_is_approved_again(self):
        self.option_runtime()
        self.profiles(imgs={"options": ["img"]}, plain={})
        self.enable()
        self.prepare("--profile", "imgs")
        edited = copy.deepcopy(OPTION)
        edited["phrase"] = "hosted images run anywhere"
        self.option_runtime(edited)
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "chg", "--scratch", self.root, "--done", "true", "--profile", "imgs", code=2)
        self.assertIn("the definition of the runtime cmdone changed the option img since the owner approved it", out)
        self.assertIn("approve it again", out)
        self.prepare("--profile", "plain")                                            # a profile that selects none is not held up
        self.enable(option=edited)
        self.prepare("--profile", "imgs")
        # an option enabled with no recorded digest is not an approved declaration
        self.answers["models"]["run_options"] = {"local": {"cmdone": ["img"]}}
        self.save_answers()
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "nod", "--scratch", self.root, "--done", "true", "--profile", "imgs", code=2)
        self.assertIn("has no recorded approval of its declaration", out)

    def test_a_profile_may_only_select_what_the_project_enabled_and_the_definition_declares(self):
        self.option_runtime()
        self.profiles(imgs={"options": ["img"]})
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "ne", "--scratch", self.root, "--done", "true", "--profile", "imgs", code=2)
        self.assertIn("the profile imgs selects the option img, which project demo has not enabled for the runtime cmdone", out)
        self.option_runtime(option=None)
        self.enable()
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "nd", "--scratch", self.root, "--done", "true", "--profile", "imgs", code=2)
        self.assertIn("the definition of the runtime cmdone declares no option img", out)


if __name__ == "__main__":
    unittest.main()

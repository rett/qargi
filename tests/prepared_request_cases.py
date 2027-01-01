#!/usr/bin/env python3
"""Prepare-to-run cases invoked by test_local_run.sh; all providers are fake.

The fakes' commands are scripts in self.bin, which a local run passes over on PATH (lib/runtime_exec.py starts a native program): each command
runtime of the fixture is pinned by the owner's answer models.runtime_exec.local.RUNTIME (pin()) to a native copy of bash and a script of its
own that hands over to the fake in self.bin, so a test may rewrite the fake and the pinned files stay as approved. save_answers() writes the
pins into the answers, unless a test sets models.runtime_exec itself. The fakes declare a member sandbox (dispatch.sandbox), and the member
box is the stand-in of tests/fakeprov.sh (fake_process_bwrap, QARGI_BWRAP): prepare and run probe it, and it starts the member unconfined."""
import hermetic  # noqa: F401
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import attempts as A
import handseal
import local_run as R
from attempt_fixture import as_run

as_run(R.PR)   # the tests that call the runner in their own process check its request as a run does (as_run of tests/attempt_fixture.py)

SANDBOX = {"net": "host", "userns": "nested", "dev": "full"}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stand_in_box(path):
    """The stand-in for the process-box launcher (fake_process_bwrap of tests/fakeprov.sh) at path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["bash", "-c", '. "$1" && fake_process_bwrap "$2"', "_", str(ROOT / "tests/fakeprov.sh"), str(path)], check=True, timeout=30)


class PreparedRequests(unittest.TestCase):
    """Actual prepare -> run argv, with independent offline command providers."""

    def pin(self, runtime, exe):
        """The owner's pin of runtime (kept in self.pins, written by save_answers): the native bash of the fixture and a script that hands over
        to the fake exe of self.bin. The pinned files lie outside self.root, the run's temporary parent, which a member box never binds."""
        bash = self.pindir / "bash"
        if not bash.exists():
            shutil.copyfile(os.path.realpath(shutil.which("bash")), bash)
            bash.chmod(0o755)
        script = self.pindir / exe
        script.write_text('#!/bin/sh\nexec "%s" "$@"\n' % (self.bin / exe))
        self.pins[runtime] = {"program": str(bash), "sha256": sha256(bash),
                              "script": {"path": str(script), "sha256": sha256(script)}, "by": "fixture", "at": "2026-12-15T00:00:00Z"}

    def pin_python(self, runtime, exe):
        """The owner's pin of runtime to another native program, a copy of python3, with a copy of the fake exe of self.bin as it is now as the
        pinned script (in the pin directory, outside self.root); save_answers writes it."""
        python = self.pindir / "python3"
        if not python.exists():
            shutil.copyfile(os.path.realpath(sys.executable), python)
            python.chmod(0o755)
        script = self.pindir / (exe + ".script")
        shutil.copyfile(self.bin / exe, script)
        self.pins[runtime] = {"program": str(python), "sha256": sha256(python), "script": {"path": str(script), "sha256": sha256(script)},
                              "by": "fixture", "at": "2026-12-15T00:00:00Z"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        pindir = tempfile.TemporaryDirectory(prefix="pin.")
        self.addCleanup(pindir.cleanup)
        self.pindir = Path(os.path.realpath(pindir.name))
        self.repo, self.conf, self.state = (self.root / n for n in ("repo", "conf", "state"))
        self.bin = self.root / "bin"
        self.lib = self.conf / "packs/providers"
        for path in (self.repo, self.conf / "projects", self.bin):
            path.mkdir(parents=True)
        self.pins, self.written_pins = {}, None
        for provider, exe in (("cmdone", "qfakeone"), ("cmdtwo", "qfaketwo")):
            self.pin(provider, exe)
        self.box = self.root / "box/bwrap"
        stand_in_box(self.box)
        self.env = dict(os.environ, QARGI_CONF=str(self.conf), QARGI_STATE=str(self.state), QARGI_BWRAP=str(self.box),
                        QARGI_RUN_TMP=str(self.root), PATH=str(self.bin) + os.pathsep + os.environ["PATH"])
        for key in list(self.env):
            if key.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_")):
                del self.env[key]
        patch = mock.patch.dict(os.environ, self.env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.git("init", "-q", "-b", "main")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "initial", "--allow-empty")
        self.answers = {"schema": 1, "project": "demo", "repo": {"path": str(self.repo), "long_lived": ["main"]},
                        "models": {"provider": {"local": "cmdone"}}, "roles": {}, "memory": {}}
        self.save_answers()
        self.models = {"pattern": "^fake-.+$", "tiers": {
            "*": {"model": "fake-balanced", "alias": "middle", "verified_on": None, "source": "fixture"},
            "fast": {"model": "fake-fast", "alias": None, "verified_on": None, "source": "fixture"},
            "deep": {"model": "fake-deep", "alias": "depth", "verified_on": None, "source": "fixture"}},
            "effort": {"low": "little", "medium": "normal", "high": "much", "xhigh": None, "max": None}}
        cell = {"value": "yes", "verified_on": None, "source": "fixture", "note": "offline fake"}
        self.definitions = {}
        for provider, exe in (("cmdone", "qfakeone"), ("cmdtwo", "qfaketwo")):
            (self.bin / exe).write_text('#!/usr/bin/env python3\nimport json,sys\nfrom pathlib import Path\n'
                                       'Path.cwd().parent.joinpath("out/report.md").write_text("DONE\\n")\n'
                                       'print(json.dumps(sys.argv[1:]))\n')
            (self.bin / exe).chmod(0o755)
            doc = {"schema": 2, "kind": "provider", "provider": provider, "family": None, "surface": "local",
                   "models": copy.deepcopy(self.models), "agents": None, "resources": {},
                   "capabilities": {k: copy.deepcopy(cell) for k in ("per_dispatch_model_override", "per_dispatch_effort_override", "read_only_barrier")},
                   "barrier": {"kind": "sandbox-args"}, "dispatch": {"mode": "command", "sandbox": copy.deepcopy(SANDBOX), "argv": [exe,
                       "--base", "{member}", "--model", "{model}", {"if": "effort", "then": ["--effort", "{effort}"]}],
                       "class_argv": {"read-only": ["--ro"]}, "prompt": {"via": "stdin"}, "output": {"format": "text"}}}
            self.definitions[provider] = doc
            self.install(provider, doc)
        self.sequence = 0

    def git(self, *args):
        p = subprocess.run(["git", "-C", str(self.repo), *args], env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def save_answers(self):
        """Write self.answers, with the pins of self.pins in them (models.runtime_exec), so a test's whole answers file has them as the project
        has them; a models.runtime_exec a test set itself is kept."""
        models = self.answers.setdefault("models", {})
        if self.pins and models.get("runtime_exec", self.written_pins) == self.written_pins:
            self.written_pins = models["runtime_exec"] = {"local": copy.deepcopy(self.pins)}
        (self.conf / "projects/demo.json").write_text(json.dumps(self.answers))

    def install(self, name, doc, verify=True):
        path = self.lib / name
        path.mkdir(parents=True, exist_ok=True)
        (path / "definition.json").write_text(json.dumps(doc))
        handseal.seal(str(path))
        if verify and doc["kind"] == "provider":
            P = R.P
            P.record_verification(name, {k: {"hash": P.definition_hash(name), "by": "attest", "at": "2026-11-02", "note": "fixture"}
                                         for k in doc["capabilities"]})

    def cmd(self, *args, code=0):
        p = subprocess.run([str(ROOT / "bin/qargi"), *map(str, args)], env=self.env, cwd=self.repo,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def prepare(self, *args):
        self.sequence += 1
        done = [] if {"review", "--done"} & set(args) else ["--done", "true"]
        out = self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "fixture-" + str(self.sequence),
                       "--scratch", self.root, *done, *args)
        self.run = Path(next(l[4:] for l in out.splitlines() if l.startswith("RUN=")))
        (self.run / "task.md").write_text("TASK: offline argv\nDONE: true\n")
        self.store = A.Store(self.run)
        self.record = Path(self.store.path) / "state.json"
        return out

    def request(self):
        return self.store.show()["prepared"]["request"]

    def argv(self, *args):
        self.cmd("local", "run", self.run, *args)
        return json.loads((self.run / "out/transcript").read_text())

    def test_ordinary_default_and_explicit_profile_run_two_providers(self):
        out = self.prepare()
        self.assertIn("MODEL=fake-balanced", out)
        self.assertEqual(self.argv(), ["--base", "worker", "--model", "fake-balanced", "--effort", "much"])
        self.answers["models"]["provider"]["local"] = "cmdtwo"
        self.answers["profiles"] = {"quick": {"base": "worker", "tier": "fast", "effort": "low"}}
        self.save_answers()
        out = self.prepare("--profile", "quick")
        self.assertIn("MODEL=fake-fast", out)
        self.assertEqual(self.argv(), ["--base", "worker", "--model", "fake-fast", "--effort", "little"])
        self.assertEqual(self.request()["runtime"], "cmdtwo")

    def test_alias_and_id_catalog_policy_and_unaliased_tier(self):
        catalog = dict(self.models, schema=2, kind="catalog", family="fakecat")
        self.install("fakecat", catalog)
        for use, model in (("alias", "depth"), ("id", "fake-deep")):
            doc = copy.deepcopy(self.definitions["cmdtwo"])
            doc["models"] = {"catalog": "fakecat", "use": use}
            self.install("cmdtwo", doc)
            self.answers["models"]["provider"]["local"] = "cmdtwo"
            self.save_answers()
            self.prepare("--role", "review")
            self.assertEqual(self.argv(), ["--base", "reviewer", "--model", model, "--effort", "much", "--ro"])
            self.prepare("--role", "review", "--profile", "auditor")
            self.assertEqual(self.argv(), ["--base", "reviewer", "--model", "fake-fast", "--effort", "little", "--ro"])

    def test_implicit_role_profile_and_class_fallback(self):
        role = self.conf / "roles/checker"
        role.mkdir(parents=True)
        (role / "role.json").write_text('{"class":"write","description":"fixture"}')
        (role / "ROLE.md").write_text("Fixture checker.\n")
        self.prepare("--role", "checker", "--done", "true")
        self.assertEqual(self.request()["profile"], "build")
        self.assertEqual(self.argv()[2:], ["--model", "fake-balanced", "--effort", "much"])
        self.answers["profiles"] = {"checker": {"base": "worker", "tier": "deep", "effort": "low"}}
        self.save_answers()
        self.prepare("--role", "checker", "--done", "true")
        self.assertEqual(self.request()["profile"], "checker")
        self.assertEqual(self.argv()[2:], ["--model", "fake-deep", "--effort", "little"])

    def test_explicit_overrides_null_controls_and_empty_values(self):
        self.prepare()
        original = self.request()
        self.assertEqual(self.argv("--model", "deep", "--effort", "low")[2:], ["--model", "fake-deep", "--effort", "little"])
        self.assertEqual(self.argv("--again", "--effort", "max")[2:], ["--model", "fake-balanced"])
        for flag in ("--model", "--effort"):
            self.assertIn("--" + flag[2:], self.cmd("local", "run", self.run, "--dry-run", flag, "", code=2))
        self.assertIn("current catalog", self.cmd("local", "run", self.run, "--dry-run", "--model", "other", code=2))
        self.assertEqual(self.request(), original)
        self.assertEqual(self.argv("--again")[2:], ["--model", "fake-balanced", "--effort", "much"])

    def test_prepared_null_effort_control_keeps_requested_level(self):
        doc = copy.deepcopy(self.definitions["cmdone"])
        doc["models"]["effort"] = None
        self.install("cmdone", doc)
        self.prepare()
        self.assertEqual(self.request()["effort"], "high")
        self.assertEqual(self.argv(), ["--base", "worker", "--model", "fake-balanced"])
        self.assertEqual(self.argv("--again", "--effort", "low"), ["--base", "worker", "--model", "fake-balanced"])
        self.assertEqual(self.request()["effort"], "high")

    def test_prefix_pattern_out_of_tier_model_omitted_and_repeated_controls(self):
        doc = copy.deepcopy(self.definitions["cmdone"])
        doc["models"]["pattern"] = "^fake-"
        self.install("cmdone", doc, verify=False)
        self.answers["profiles"] = {"build": {"model": "fake-custom", "effort": "low"}}
        self.save_answers()
        for controls in ((), ("--model", "fake-custom", "--effort", "low")):
            with self.subTest(controls=controls):
                self.prepare()
                original = self.request()
                self.assertEqual(original["model_id"], "fake-custom")
                self.assertEqual(self.argv(*controls),
                                 ["--base", "worker", "--model", "fake-custom", "--effort", "little"])
                self.assertEqual(self.request(), original)
        self.prepare()
        original = self.record.read_bytes()
        self.assertIn("current catalog/pattern", self.cmd("local", "run", self.run, "--model", "other-custom", code=2))
        self.assertFalse((self.run / "out/transcript").exists())
        self.assertFalse((self.run / "dispatch.json").exists())
        self.assertEqual(self.record.read_bytes(), original)

    def test_unverified_overrides_refuse_but_prepared_requests_are_not_claims(self):
        self.install("cmdone", self.definitions["cmdone"], verify=False)
        (self.state / "providers/cmdone/verified.json").unlink()
        self.prepare()
        self.assertEqual(self.argv()[2:], ["--model", "fake-balanced", "--effort", "much"])
        for args in (("--model", "deep"), ("--effort", "low")):
            self.assertIn("not supported", self.cmd("local", "run", self.run, "--dry-run", *args, code=2))
        self.assertEqual(self.argv("--again", "--model", "fake-balanced", "--effort", "high")[2:],
                         ["--model", "fake-balanced", "--effort", "much"])

    def test_mutated_run_mirrors_never_select_request_or_accept_drift(self):
        self.prepare("--role", "review", "--profile", "auditor")
        for name, text in (("profile", "researcher"), ("ability", "build"), ("class", "write"),
                           ("request.json", '{"runtime":"cmdtwo","model":"fake-deep"}')):
            (self.run / name).write_text(text)
        self.assertEqual(self.argv(), ["--base", "reviewer", "--model", "fake-fast", "--effort", "little", "--ro"])

    def test_saved_evidence_and_retry_retain_private_request_despite_forged_mirrors(self):
        self.prepare()
        request = self.request()
        self.argv()
        (self.run / "request.json").write_text('{"model":"forged"}')
        self.cmd("local", "verify", self.run)
        saved = self.state / "runs" / self.run.name
        self.assertEqual(json.loads((saved / "request.json").read_text()), request)
        (saved / "request.json").write_text('{"model":"also-forged"}')
        self.argv("--again", "--model", "fast", "--effort", "low")
        self.assertEqual(self.request(), request)
        self.assertEqual(json.loads((Path(self.store.path) / "a1.saved.1/request.json").read_text()), {"model": "also-forged"})
        # The saved mirror is evidence, not a source for a retry's selection.
        self.assertEqual(self.argv("--again")[2:], ["--model", "fake-balanced", "--effort", "much"])

    def tree(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file() and not p.is_symlink()}

    def test_dry_success_and_drift_leave_all_bytes_unchanged(self):
        self.prepare()
        before = self.tree()
        self.cmd("local", "run", self.run, "--dry-run")
        self.assertEqual(self.tree(), before)
        self.answers["profiles"] = {"build": {"tier": "fast"}}
        self.save_answers()
        before = self.tree()
        self.assertIn("re-prepare", self.cmd("local", "run", self.run, "--dry-run", code=2))
        self.assertEqual(self.tree(), before)

    def test_runtime_mode_catalog_profile_and_policy_drift_refuse_before_launch(self):
        for change in ("runtime", "mode", "catalog", "profile", "policy", "dispatch", "barrier", "hidden-paths", "definition"):
            with self.subTest(change=change):
                self.answers.pop("profiles", None)
                self.answers["models"] = {"provider": {"local": "cmdone"}}
                self.save_answers()
                self.install("cmdone", self.definitions["cmdone"])
                self.prepare(*(["--role", "review"] if change in ("barrier", "hidden-paths") else []))
                request = self.request()
                original = self.record.read_bytes()
                if change == "runtime":
                    self.answers["models"]["provider"]["local"] = "cmdtwo"
                elif change == "profile":
                    self.answers["profiles"] = {"build": {"effort": "low"}}
                elif change == "policy":
                    (self.state / "providers/cmdone/verified.json").unlink()
                else:
                    doc = copy.deepcopy(self.definitions["cmdone"])
                    if change == "mode":
                        doc["dispatch"] = {"mode": "in-session"}
                    elif change == "catalog":
                        doc["models"]["tiers"]["*"]["model"] = "fake-changed"
                    elif change == "barrier":
                        doc["barrier"] = {"kind": "none"}
                        doc["capabilities"].pop("read_only_barrier")
                    elif change == "hidden-paths":
                        doc["dispatch"]["hidden_paths"] = {"prefixes": [str(self.root)], "note": "offline hidden fixture"}
                    elif change == "definition":
                        doc["dispatch"]["argv"].append("{bogus}")
                    else:
                        doc["dispatch"]["argv"].append("changed")
                    self.install("cmdone", doc)
                self.save_answers()
                (self.run / "request.json").write_text(json.dumps(request))
                self.assertIn("re-prepare", self.cmd("local", "run", self.run, code=2))
                self.assertFalse((self.run / "out/transcript").exists())
                self.assertFalse((self.run / "dispatch.json").exists())
                self.assertEqual(self.record.read_bytes(), original)
                self.assertEqual(self.request(), request)

    def test_unavailable_configured_provider_preserves_private_request(self):
        self.prepare()
        original = self.record.read_bytes()
        (self.lib / "cmdone").rename(self.root / "unavailable-provider")
        for controls in ((), ("--dry-run",)):
            with self.subTest(controls=controls):
                out = self.cmd("local", "run", self.run, *controls, code=2)
                self.assertIn("prepared command runtime is unavailable; re-prepare with qargi local prepare before running", out)
                self.assertNotIn("unbound variable", out)
                self.assertFalse((self.run / "out/transcript").exists())
                self.assertFalse((self.run / "dispatch.json").exists())
                self.assertEqual(self.record.read_bytes(), original)

    def test_referenced_catalog_only_drift_preserves_previous_output(self):
        catalog = dict(self.models, schema=2, kind="catalog", family="fakecat")
        self.install("fakecat", catalog)
        doc = copy.deepcopy(self.definitions["cmdone"])
        doc["models"] = {"catalog": "fakecat", "use": "alias"}
        self.install("cmdone", doc)
        self.prepare()
        self.assertEqual(self.argv()[2:], ["--model", "middle", "--effort", "much"])
        transcript = (self.run / "out/transcript").read_bytes()
        catalog["tiers"]["deep"]["model"] = "fake-updated"
        self.install("fakecat", catalog)
        self.assertIn("re-prepare", self.cmd("local", "run", self.run, "--again", "--model", "fast", code=2))
        self.assertEqual((self.run / "out/transcript").read_bytes(), transcript)

    def test_missing_executable_and_unsupported_barrier(self):
        del self.pins["cmdone"]                 # the run looks on PATH for the command only when the owner pinned no program
        self.save_answers()
        self.prepare()
        (self.bin / "qfakeone").unlink()
        self.assertIn("not on PATH", self.cmd("local", "run", self.run, code=3))
        self.assertFalse((self.run / "dispatch.json").exists())
        doc = copy.deepcopy(self.definitions["cmdone"])
        doc["barrier"] = {"kind": "none"}
        doc["capabilities"].pop("read_only_barrier")
        self.install("cmdone", doc)
        before = set(self.root.glob("qargi.*"))
        self.assertIn("no read-only barrier", self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "refused",
                                                      "--scratch", self.root, "--role", "review", code=2))
        self.assertEqual(set(self.root.glob("qargi.*")), before)

    def test_a_wrong_seal_of_the_fixture_is_refused(self):
        """The product still refuses a record of other bytes, before and after prepare, and takes the one handseal.seal wrote."""
        prepare = ("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "sealed", "--scratch", self.root,
                   "--done", "true")
        self.prepare()
        with mock.patch.object(handseal.P, "tree_hash", return_value="0" * 64):
            handseal.seal(str(self.lib / "cmdone"))
        self.assertIn("changed since it was sealed", self.cmd("local", "run", self.run, code=2))
        before = set(self.root.glob("qargi.*"))
        self.assertIn("changed since it was sealed", self.cmd(*prepare, code=1))
        self.assertEqual(set(self.root.glob("qargi.*")), before)
        handseal.seal(str(self.lib / "cmdone"))
        self.cmd(*prepare)

    def test_malformed_profiles_and_private_requests_refuse_without_adoption(self):
        for entry in (None, [], {"effort": None}, {"tier": "unknown"}, {"base": "reviewer"}):
            self.answers["profiles"] = {"build": entry}
            self.save_answers()
            before = set(self.root.glob("qargi.*"))
            self.cmd("local", "prepare", "--repo", self.repo, "--base", "main", "--slug", "invalid", "--scratch", self.root,
                     "--done", "true", code=2)
            self.assertEqual(set(self.root.glob("qargi.*")), before)
        self.answers.pop("profiles")
        self.save_answers()
        self.prepare()
        original = self.record.read_bytes()
        for key, value in (("model", []), ("effort", None), ("mode", "in-session"), ("binding", {}), ("extra", True)):
            bad = json.loads(original)
            bad["prepared"]["request"][key] = value
            self.record.write_bytes(A.encode(bad))
            self.assertIn("prepared", self.cmd("local", "run", self.run, "--dry-run", code=2))
            self.assertEqual(self.record.read_bytes(), A.encode(bad))
        bad = json.loads(original)
        bad["prepared"].pop("request")
        self.record.write_bytes(A.encode(bad))
        self.assertIn("re-prepare", self.cmd("local", "run", self.run, "--dry-run", code=2))

    def direct(self, runtime, role, cls, selector=None):
        """prepared_request.prepare() in this process: qargi has not run, so the file of the members (which agent for reads) is made here."""
        (self.conf / "agents.json").write_text("{}\n")
        return R.PR.prepare("demo", runtime, role, cls, selector)

    def enable_second_runtime(self):
        """cmdtwo becomes an extra runtime of the project (its fast tier is another model), and a profile names it."""
        doc = copy.deepcopy(self.definitions["cmdtwo"])
        doc["models"]["tiers"]["fast"]["model"] = "fake-fast-two"
        self.install("cmdtwo", doc)
        self.answers["models"]["extra_runtimes"] = {"local": ["cmdtwo"]}
        self.answers["profiles"] = {"quick": {"base": "worker", "tier": "fast", "effort": "low", "runtime": "cmdtwo"}}
        self.save_answers()

    def test_request_of_the_own_runtime_is_the_request_it_was_without_extras(self):
        before = self.direct("cmdone", "build", "write")
        self.enable_second_runtime()
        self.assertEqual(self.direct("cmdone", "build", "write"), before)
        R.PR.current(before, "demo", "cmdone", "write")    # a run prepared before the enable is not stale

    def test_request_of_an_extra_runtime_is_bound_to_it_and_drifts_when_it_is_disabled(self):
        own = self.direct("cmdone", "build", "write")
        self.enable_second_runtime()
        extra = self.direct("cmdtwo", "build", "write", "quick")
        self.assertEqual((extra["runtime"], extra["model"], extra["effort"], extra["selector"]), ("cmdtwo", "fake-fast-two", "low", "quick"))
        for key in ("runtime", "policy"):
            self.assertNotEqual(extra["binding"][key], own["binding"][key])
        R.PR.current(extra, "demo", "cmdtwo", "write")
        # the task's own runtime beats the runtime the profile names, and the tier is resolved again in it
        chosen = self.direct("cmdone", "build", "write", "quick")
        self.assertEqual((chosen["runtime"], chosen["model"], chosen["profile"]), ("cmdone", "fake-fast", "quick"))
        self.assertEqual(chosen["binding"]["runtime"], own["binding"]["runtime"])
        self.answers["models"].pop("extra_runtimes")
        self.save_answers()
        with self.assertRaises(R.PR.Invalid) as drift:
            R.PR.current(extra, "demo", "cmdtwo", "write")
        self.assertIn("runtime-not-enabled", str(drift.exception))
        self.assertNotIn("qargi-refusal/1", str(drift.exception))
        self.assertIn("re-prepare", str(drift.exception))
        with self.assertRaises(R.PR.Invalid):
            self.direct("cmdtwo", "build", "write")
        R.PR.current(own, "demo", "cmdone", "write")


if __name__ == "__main__":
    unittest.main(verbosity=2)

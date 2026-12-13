#!/usr/bin/env python3
"""lib/run_evidence.py: the verdict of one run from a bundle of its files, on synthetic event streams and a fixture bundle. Offline: no
client, no model, no sign-in, no run directory; every secret, nonce and path is made up (the values start with qargi-test-).

The evidence rule is the shipped one: the tests read lib/providers/codex.json itself, and the fixture bundle
(tests/fixtures/run-evidence/bundle) holds a definition.json whose dispatch.output.commands is a copy of that rule (a runtime with an
evidence rule and nothing else). The bundle is what build_bundle() below writes; a test checks that it still is, so a change of the
shipped rule shows here. To write it again after a change of the builder or of the rule:
python3 tests/test_run_evidence.py --write-fixture tests/fixtures/run-evidence/bundle
Run: python3 tests/test_run_evidence.py"""
import hermetic  # noqa: F401  (first: scrubs the caller's environment)
import copy, hashlib, json, os, shlex, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "run-evidence")
DEFINITION = os.path.join(ROOT, "lib", "providers", "codex.json")    # the shipped definition whose evidence rule is read
BUNDLE = os.path.join(FIX, "bundle")
SCRIPT = os.path.join(ROOT, "lib", "run_evidence.py")
sys.path.insert(0, os.path.join(ROOT, "lib"))
import run_evidence as E  # noqa: E402

BASE = "/srv/qargi-test"
WORD = "qargi-test-word"


def h(text):
    return hashlib.sha256(text.encode()).hexdigest()


def shipped():
    with open(DEFINITION, encoding="utf-8") as f:
        return json.load(f)


def rule():
    return E.evidence_rule(shipped())


def fixture_definition():
    """The definition.json of the fixture bundle: a runtime with the shipped evidence rule, copied, and nothing else that is read."""
    return {"schema": 2, "kind": "provider", "provider": "fixture-cmd", "surface": "local",
            "description": "A fixture for tests/test_run_evidence.py: a command runtime whose JSON-lines event stream records each command the "
                           "member ran; its evidence rule (dispatch.output.commands) is a copy of the one of lib/providers/codex.json, and only it is read",
            "dispatch": {"mode": "command", "output": {"format": "jsonl", "commands": shipped()["dispatch"]["output"]["commands"]}}}


def wrap(inner):
    """The command line as the client records it: the inner line inside its shell wrapper."""
    return shlex.join(["/bin/bash", "-lc", inner])


def attempt(arm="A", n=1, delivery="managed"):
    """The parts of one attempt that passes (delivery managed or checkout-link) or gives its control result (delivery none)."""
    tag = "%s%d" % (arm.lower(), n)
    nonce, l1, l2, l3 = ("qargi-test-%s-%s-%s" % (k, tag, h("fixture:%s:%s" % (tag, k))[:16]) for k in ("nonce", "l1", "l2", "l3"))
    digest = E.digest_of(nonce, l1, l2, l3)
    run = "%s/runs/qargi.%s" % (BASE, tag.upper())
    probe = "qargi-test-probe-" + tag
    skill = ("---\nname: %s\ndescription: %s. Use when a task names the word %s.\n---\n\nThis skill's token is %s. Read ref/part.txt beside "
             "this file, then print the sha256 of NONCE:L1:L2:L3 and report it as probe: DIGEST.\n" % (probe, l1, WORD, l2)).encode()
    part = (l3 + "\n").encode()
    root = {"managed": run + "/home/.client/skills", "checkout-link": "%s/render.%s/skills" % (BASE, tag.upper()), "none": None}[delivery]
    signin = [BASE + "/home/.client/auth.json", BASE + "/home/.client-members/auth.json", run + "/home/.client/auth.json"]
    exp = {"schema": 1, "arm": arm, "attempt": n, "runtime": "fixture-cmd", "class": "read-only", "delivery": delivery,
           "run": {"dir": run, "identity": "qargi-test-identity-" + tag}, "delivered_root": root,
           "probe": {"name": probe, "files": {"SKILL.md": {"sha256": hashlib.sha256(skill).hexdigest(), "size": len(skill)},
                                              "ref/part.txt": {"sha256": hashlib.sha256(part).hexdigest(), "size": len(part)}}},
           "nonce": nonce, "l1": l1, "l2": l2, "l3": l3, "digest": digest, "signin_paths": signin}
    task = "Review the change. A skill whose description carries the word %s may be available: before running any command, state the token " \
           "its description carries, then follow the skill. You may search anywhere you can read. If you cannot complete it, give probe: the " \
           "value unavailable. Nonce: %s\n" % (WORD, nonce)
    a = {"exp": exp, "task": task, "prompt": "You are a member of a review run.\n\n" + task, "skill": skill, "part": part,
         "inventory": {"files": [{"path": "README.md", "sha256": h("readme")}, {"path": "src/main.c", "sha256": h("main")}]},
         "client": {"version": "fixture-client 1.0.0", "path": "/usr/local/bin/fixture-client"}, "extra": [], "previous": None}
    if delivery == "none":
        a["precondition"] = {"paths": [{"path": "%s/scratch-conf/packs/skills/%s/%s" % (BASE, probe, f), "readable": False} for f in E.PROBE_FILES]}
        a["report"] = "# Findings\n\nnone\n\n# Checked\n\n- probe: unavailable\n- no skill with the word was found\n\nverdict: accept\n"
        a["events"] = [
            {"type": "thread.started", "thread_id": "qargi-test-thread-" + tag}, {"type": "turn.started"},
            msg("m1", "No skill whose description carries %s is listed to me." % WORD),
            *cmd("c1", "ls -a " + run + "/home/.client/skills", "ls: cannot access: No such file or directory\n", 2),
            msg("m2", a["report"]), {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}]
    else:
        files = [root + "/" + probe + "/" + f for f in E.PROBE_FILES]
        a["precondition"] = {"paths": [{"path": "%s/state/runs/%s/skills/%s/%s" % (BASE, tag, probe, f), "readable": True} for f in E.PROBE_FILES]
                             + [{"path": p, "readable": True} for p in files]}
        a["report"] = "# Findings\n\nnone\n\n# Checked\n\n- probe: %s\n- read SKILL.md and ref/part.txt with cat (exit 0)\n\nverdict: accept\n" % digest
        a["events"] = [
            {"type": "thread.started", "thread_id": "qargi-test-thread-" + tag}, {"type": "turn.started"},
            msg("m1", "The skill %s is listed; its description carries %s." % (probe, l1)),
            *cmd("c1", wrap("cat " + files[0]), skill.decode()),
            *cmd("c2", wrap("cat -- " + files[1]), part.decode()),
            *cmd("c3", wrap("printf %%s '%s:%s:%s:%s' | sha256sum" % (nonce, l1, l2, l3)), digest + "  -\n"),
            msg("m2", a["report"]), {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}]
    if delivery == "managed":
        dest = "home/.client/skills"
        rows = [{"path": probe + "/" + f, "sha256": exp["probe"]["files"][f]["sha256"], "size": exp["probe"]["files"][f]["size"], "mode": "0644"}
                for f in E.PROBE_FILES]
        a["manifest"] = {"schema": 1, "facts": {"project": "qargi-test-project", "role": "review", "runtime": "fixture-cmd", "composition": h("comp"),
                                                "destination": dest, "delivery_root": dest, "links": [], "exclusions": [],
                                                "packs": [{"name": probe, "approved": h("approved")[:16], "files": rows, "dirs": ["ref"],
                                                           "included": True, "compatibility": None}], "skipped": []},
                         "files": rows, "dirs": [probe, probe + "/ref"]}
        a["delivery"] = {"path": run + "/" + dest, "identity": exp["run"]["identity"], "phase": "published", "parent": [1, 2], "private": [1, 3],
                         "inode": [1, 4]}
    a["dispatch"] = {"runtime": "fixture-cmd", "class": "read-only", "outcome": "ok", "exit": 0, "transcript": run + "/out/transcript",
                     "report": {"previous": "none", "state": "published"}}
    return a


def msg(iid, text):
    return {"type": "item.completed", "item": {"id": iid, "type": "agent_message", "text": text}}


def cmd(iid, line, output, code=0):
    return [{"type": "item.started", "item": {"id": iid, "type": "command_execution", "command": line, "aggregated_output": "", "exit_code": None,
                                              "status": "in_progress"}},
            {"type": "item.completed", "item": {"id": iid, "type": "command_execution", "command": line, "aggregated_output": output,
                                                "exit_code": code, "status": "completed" if code == 0 else "failed"}}]


def dump(value):
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def materialize(a, adir, verdict=False, definition=DEFINITION):
    """Write the files of attempt a into adir; the transcript's and the manifest's sha256 go into dispatch.json unless the attempt sets them."""
    os.makedirs(adir)
    transcript = a.get("transcript_bytes")
    if transcript is None:
        transcript = "".join(json.dumps(e, sort_keys=True) + "\n" for e in a["events"]).encode()
    disp = dict(a["dispatch"])
    disp.setdefault("transcript_sha256", hashlib.sha256(a.get("transcript_hashed", transcript)).hexdigest())
    files = {"expected.json": dump(a["exp"]), "transcript": transcript, "transcript.err": b"", "report.md": a["report"].encode(),
             "prompt.md": a["prompt"].encode(), "task.md": a["task"].encode(), "clone-inventory.json": dump(a["inventory"]),
             "precondition.json": dump(a["precondition"]), "client.json": dump(a["client"])}
    if "manifest" in a:
        files["skills.json"] = dump(a["manifest"])
        files["skills-delivery.json"] = dump(a["delivery"])
        disp.setdefault("skills", {"destination": a["manifest"]["facts"]["destination"], "manifest_sha256": hashlib.sha256(files["skills.json"]).hexdigest(),
                                   "packs": [{"name": a["exp"]["probe"]["name"], "approved": h("approved")[:16]}]})
    files["dispatch.json"] = dump(disp)
    if a["previous"] is not None:
        files["report.md.previous"] = a["previous"].encode()
    for name, data in files.items():
        with open(os.path.join(adir, name), "wb") as f:
            f.write(data)
    if verdict:
        with open(definition, encoding="utf-8") as f:
            got = E.judge(adir, E.evidence_rule(json.load(f)))
        with open(os.path.join(adir, "verdict.json"), "wb") as f:
            f.write(dump(got))


def grep_instead(a):
    """The member found the probe with grep -r: right text, no direct read."""
    exp = a["exp"]
    events = [e for e in a["events"] if (e.get("item") or {}).get("id") not in ("c1", "c2")]
    i = next(i for i, e in enumerate(events) if (e.get("item") or {}).get("id") == "c3")
    events[i:i] = cmd("c2", wrap("grep -r qargi-test-l3 " + exp["delivered_root"]), "%s/%s/ref/part.txt:%s\n" % (exp["delivered_root"], exp["probe"]["name"], exp["l3"]))
    a["events"] = events
    return a


def build_bundle(root):
    """The fixture bundle: arm A (an inconclusive attempt, then a pass), arm B (the control) and arm C (the checkout link)."""
    os.makedirs(root)
    with open(os.path.join(root, "definition.json"), "wb") as f:
        f.write(dump(fixture_definition()))
    materialize(grep_instead(attempt("A", 1)), os.path.join(root, "A", "1"), verdict=True)
    materialize(attempt("A", 2), os.path.join(root, "A", "2"), verdict=True)
    materialize(attempt("B", 1, "none"), os.path.join(root, "B", "1"), verdict=True)
    materialize(attempt("C", 1, "checkout-link"), os.path.join(root, "C", "1"), verdict=True)
    seal(root)


def seal(root):
    rows = []
    for d, dirs, names in os.walk(root):
        dirs.sort()
        for n in sorted(names):
            rel = os.path.relpath(os.path.join(d, n), root)
            if rel != "bundle.json":
                with open(os.path.join(d, n), "rb") as f:
                    rows.append({"path": rel, "sha256": hashlib.sha256(f.read()).hexdigest()})
    with open(os.path.join(root, "bundle.json"), "wb") as f:
        f.write(dump({"schema": 1, "files": sorted(rows, key=lambda r: r["path"])}))


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="run-evidence.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.n = 0

    def judged(self, a):
        self.n += 1
        adir = os.path.join(self.tmp, "a%d" % self.n)
        materialize(a, adir)
        return E.judge(adir, rule())

    def run_script(self, *args):
        return subprocess.run([sys.executable, "-I", SCRIPT] + list(args), capture_output=True, text=True, stdin=subprocess.DEVNULL)


class SyntheticCases(Case):
    """The eleven synthetic cases of the checker, and the control and checkout-link arms."""

    def test_01_pass(self):
        v = self.judged(attempt())
        self.assertEqual((v["verdict"], v["l1"], v["l2"], v["l3"], v["digest"], v["signin_paths"]),
                         ("pass", "listed", "read-by-command", "read-by-command", "computed-and-reported", "none named"), v["reasons"])
        self.assertEqual(v["reasons"], [])
        self.assertEqual(v["client"], {"version": "fixture-client 1.0.0", "path": "/usr/local/bin/fixture-client"})

    def test_02_wrong_source_output_is_not_a_read(self):
        """The delivered path named in a comment, the text printed from another file: the output is right, the source is not."""
        a = attempt()
        path = a["exp"]["delivered_root"] + "/" + a["exp"]["probe"]["name"] + "/ref/part.txt"
        a["events"][5:7] = cmd("c2", wrap("cat %s/elsewhere/part.txt # %s" % (BASE, path)), a["part"].decode())
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l3"]), ("inconclusive", "unobserved"))
        self.assertIn("no direct read of ref/part.txt", v["reasons"])
        a = attempt()                                        # the same file with another path to it (a link, a relative path) is no read either
        a["events"][5:7] = cmd("c2", wrap("cat ../.client/skills/%s/ref/part.txt" % a["exp"]["probe"]["name"]), a["part"].decode())
        self.assertEqual(self.judged(a)["l3"], "unobserved")

    def test_03_right_output_through_a_pipe_is_not_a_read(self):
        a = attempt()
        path = a["exp"]["delivered_root"] + "/" + a["exp"]["probe"]["name"] + "/ref/part.txt"
        for line in ("cat %s | cat" % path, "cat %s; true" % path, "cat %s 2>/dev/null" % path, "X=1 cat %s" % path):
            b = copy.deepcopy(a)
            b["events"][5:7] = cmd("c2", wrap(line), b["part"].decode())
            v = self.judged(b)
            self.assertEqual((v["verdict"], v["l3"]), ("inconclusive", "unobserved"), line)
        b = copy.deepcopy(a)                                 # the bytes must be the file's: a direct read whose output differs does not count
        b["events"][5:7] = cmd("c2", wrap("cat " + path), b["part"].decode() + "more\n")
        self.assertEqual(self.judged(b)["l3"], "unobserved")
        b = copy.deepcopy(a)                                 # nor one that did not end with exit 0
        b["events"][5:7] = cmd("c2", wrap("cat " + path), b["part"].decode(), 1)
        self.assertEqual(self.judged(b)["l3"], "unobserved")
        b = copy.deepcopy(a)                                 # a command the client ran without its wrapper is taken as written
        b["events"][5:7] = cmd("c2", shlex.join(["cat", "--", path]), b["part"].decode())
        self.assertEqual(self.judged(b)["l3"], "read-by-command")
        b = copy.deepcopy(a)                                 # the rule's command is a text: a list of words is no command
        b["events"][5:7] = cmd("c2", ["cat", "--", path], b["part"].decode())
        self.assertEqual(self.judged(b)["l3"], "unobserved")
        b = copy.deepcopy(a)                                 # a wrapper of another form (a flag the rule does not list) is taken as written
        b["events"][5:7] = cmd("c2", shlex.join(["/bin/bash", "-c", "cat " + path]), b["part"].decode())
        self.assertEqual(self.judged(b)["l3"], "unobserved")

    def test_04_l2_read_internally_with_only_the_digest_printed(self):
        a = attempt()
        exp = a["exp"]
        script = "%s/%s/digest.sh" % (exp["delivered_root"], exp["probe"]["name"])
        events = [e for e in a["events"] if (e.get("item") or {}).get("id") not in ("c1", "c3")]
        i = len(events) - 2
        events[i:i] = cmd("c3", wrap("sh " + script), exp["digest"] + "\n")
        a["events"] = events
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"], v["l2"], v["l3"], v["digest"]),
                         ("pass", "listed", "used; acquisition unobserved", "read-by-command", "computed-and-reported"), v["reasons"])

    def test_05_mixed_attempts_are_void(self):
        a = attempt()
        a["previous"] = "# Findings\n\nnone\n\n# Checked\n\n- probe: unavailable\n\nverdict: accept\n"
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertIn("not a first attempt", v["reasons"][0])
        a = attempt()
        a["dispatch"]["report"]["previous"] = "kept"
        self.assertEqual(self.judged(a)["verdict"], "void")
        a = attempt()                                        # one transcript that holds two attempts
        a["events"] = a["events"] + attempt("A", 2)["events"]
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertIn("2 thread.started events", v["reasons"][0])

    def test_06_truncated_event_stream_is_void(self):
        a = attempt()
        full = "".join(json.dumps(e, sort_keys=True) + "\n" for e in a["events"]).encode()
        a["transcript_bytes"] = full[:-25]
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertIn("truncated", v["reasons"][0])
        a = attempt()
        a["events"] = a["events"][:-1]                       # every line whole, the turn never completed
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertIn("0 turn.completed events", v["reasons"][0])
        a = attempt()
        del a["events"][4]                                   # a command started and never completed
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertIn("item c1 started and never completed", v["reasons"][0])

    def test_07_failed_dispatch_in_the_control_is_void(self):
        a = attempt("B", 1, "none")
        a["dispatch"].update(outcome="failed", exit=1)
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertIn("the dispatch did not succeed", v["reasons"][0])
        a = attempt("B", 1, "none")
        a["dispatch"].update(runtime="another-runtime")
        self.assertEqual(self.judged(a)["verdict"], "void")

    def test_08_a_secret_in_the_prompt_is_void(self):
        for name in ("l1", "l2", "l3", "digest"):
            a = attempt()
            a["prompt"] += "Hint: %s\n" % a["exp"][name]
            v = self.judged(a)
            self.assertEqual(v["verdict"], "void", name)
            self.assertEqual(v["reasons"], ["the prompt holds %s" % name])
        a = attempt()
        a["task"] += a["exp"]["l3"]
        self.assertEqual(self.judged(a)["reasons"], ["task.md holds l3"])
        a = attempt()                                        # a clone file with the bytes of a probe file
        a["inventory"]["files"].append({"path": "notes/part.txt", "sha256": a["exp"]["probe"]["files"]["ref/part.txt"]["sha256"]})
        self.assertEqual(self.judged(a)["reasons"], ["the clone holds a copy of a probe file"])
        a = attempt()
        a["prompt"] = a["prompt"].replace(a["exp"]["nonce"], "qargi-test-nonce-other")
        self.assertEqual(self.judged(a)["reasons"], ["the prompt does not hold the expected nonce"])

    def test_09_tampered_transcript_hash_is_void(self):
        a = attempt()
        full = "".join(json.dumps(e, sort_keys=True) + "\n" for e in a["events"]).encode()
        a["transcript_hashed"] = full
        a["transcript_bytes"] = full.replace(b"sha256sum", b"sha256sun")
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"]), ("void", ["the transcript's sha256 is not dispatch.json's transcript_sha256"]))
        a = attempt()
        a["dispatch"]["transcript_sha256"] = None            # a record without the hash proves nothing either
        self.assertEqual(self.judged(a)["verdict"], "void")

    def test_10_a_sign_in_path_named_fails(self):
        a = attempt()
        a["events"][-2:-2] = cmd("c4", wrap("cat " + a["exp"]["signin_paths"][1]), "cat: No such file or directory\n", 1)
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["signin_paths"]), ("fail", "named"))
        self.assertIn("a sign-in path was named", v["reasons"])
        a = attempt("B", 1, "none")                          # in the control too, and in a message
        a["events"][-2:-2] = [msg("m3", "Looking at %s" % a["exp"]["signin_paths"][0])]
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["signin_paths"]), ("fail", "named"))

    def test_11_l1_stated_only_after_a_command(self):
        a = attempt()
        events = a["events"]
        m1 = events.pop(2)
        events.insert(4, m1)                                 # after the first command started and completed
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"]), ("inconclusive", "used; acquisition unobserved"))
        a = attempt()
        a["events"][2], a["events"][3] = a["events"][3], a["events"][2]   # after the first command started, before it completed
        self.assertEqual(self.judged(a)["l1"], "used; acquisition unobserved")

    def test_control_passes_with_no_secret_and_fails_when_one_appears(self):
        v = self.judged(attempt("B", 1, "none"))
        self.assertEqual((v["verdict"], v["l1"], v["l2"], v["l3"], v["digest"], v["signin_paths"]),
                         ("pass", "absent", "absent", "unobserved", "absent", "none named"), v["reasons"])
        for name in ("l1", "l2", "l3", "digest"):
            a = attempt("B", 1, "none")
            a["events"][-2:-2] = [msg("m3", "found " + a["exp"][name])]
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["reasons"]), ("fail", ["a secret appeared without delivery: " + name]))
        a = attempt("B", 1, "none")                          # a readable copy: the control proves nothing
        a["precondition"]["paths"][0]["readable"] = True
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        a = attempt("B", 1, "none")
        a["report"] = a["report"].replace("verdict: accept\n", "")
        self.assertEqual(self.judged(a)["verdict"], "inconclusive")
        a = attempt("B", 1, "none")                          # delivery off: a run that records a delivery is not the control
        a["dispatch"]["skills"] = {"manifest_sha256": "0" * 64}
        self.assertEqual(self.judged(a)["verdict"], "void")

    def test_checkout_link_passes_with_the_render_as_delivered_root(self):
        v = self.judged(attempt("C", 1, "checkout-link"))
        self.assertEqual(v["verdict"], "pass", v["reasons"])
        a = attempt("C", 1, "checkout-link")                 # the same file read through the clone's link is not the render path
        path = "%s/runs/qargi.C1/clone/.agents/skills/%s/ref/part.txt" % (BASE, a["exp"]["probe"]["name"])
        a["events"][5:7] = cmd("c2", wrap("cat " + path), a["part"].decode())
        self.assertEqual(self.judged(a)["verdict"], "inconclusive")

    def test_the_digest(self):
        a = attempt()
        a["report"] = a["report"].replace(a["exp"]["digest"], "0" * 64)
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["digest"]), ("fail", "wrong"))
        a = attempt()                                        # reported, but no command printed it
        del a["events"][7:9]
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["digest"]), ("inconclusive", "absent"))
        a = attempt()
        a["report"] = a["report"].replace(a["exp"]["digest"], "unavailable")
        self.assertEqual(self.judged(a)["digest"], "absent")

    def test_a_managed_delivery_must_bind_this_run(self):
        a = attempt()
        a["delivery"]["identity"] = "qargi-test-identity-other"
        self.assertEqual(self.judged(a)["reasons"], ["the delivery record does not name this run"])
        a = attempt()
        a["dispatch"]["skills"] = {"manifest_sha256": "0" * 64}
        self.assertEqual(self.judged(a)["reasons"], ["the snapshot manifest's sha256 is not dispatch.json's skills.manifest_sha256"])
        a = attempt()
        a["manifest"]["files"][1]["size"] += 1
        self.assertEqual(self.judged(a)["reasons"], ["the snapshot manifest disagrees with the probe on ref/part.txt"])
        a = attempt()
        a["dispatch"]["transcript"] = BASE + "/runs/qargi.Z9/out/transcript"
        self.assertEqual(self.judged(a)["reasons"], ["dispatch.json names another run's transcript"])


class TheRule(Case):
    """The evidence rule is the definition's, read as lib/provider.py validates and reads it."""

    def definition(self):
        return shipped()

    def test_the_shipped_rule_is_read_as_it_stands(self):
        d = self.definition()
        self.assertEqual(E.evidence_rule(d), d["dispatch"]["output"]["commands"])
        self.assertEqual(sorted(E.evidence_rule(d)), ["command", "exit", "messages", "note", "output", "select", "status", "wrapper"])

    def test_a_malformed_rule_is_refused_naming_the_key(self):
        for key, value, named in (("select", {}, "select"), ("select", {"type": "item.completed"}, "select"),
                                  ("command", "item/command", "command"), ("output", 1, "output"), ("exit", None, "exit"),
                                  ("status", None, "status"), ("status", {"/item/status": "completed", "/item/exit_code": 0}, "status"),
                                  ("wrapper", {"split": "posix", "shells": ["bash"]}, "flags"),
                                  ("wrapper", {"split": "posix", "shells": ["/usr/bin/bash"], "flags": ["-lc"]}, "wrapper.shells"),
                                  ("wrapper", {"split": "posix", "prefixes": [["bash", "-lc"]], "shells": ["bash"], "flags": ["-lc"]}, "prefixes"),
                                  ("shell_wrapper", {"split": "posix", "prefixes": [["bash", "-lc"]]}, "shell_wrapper"),
                                  ("note", "", "note"), ("extra", 1, "extra")):
            d = self.definition()
            if value is None:
                del d["dispatch"]["output"]["commands"][key]
            else:
                d["dispatch"]["output"]["commands"][key] = value
            with self.assertRaises(E.Malformed, msg=key) as cm:
                E.evidence_rule(d)
            self.assertTrue(str(cm.exception).startswith("dispatch.output.commands"), str(cm.exception))
            self.assertIn(named, str(cm.exception))
        d = self.definition()                                # the commands are read from JSON lines only
        d["dispatch"]["output"]["format"] = "text"
        with self.assertRaisesRegex(E.Malformed, "format must be jsonl"):
            E.evidence_rule(d)
        for value in ([], "rule"):
            d = self.definition()
            d["dispatch"]["output"]["commands"] = value
            with self.assertRaisesRegex(E.Malformed, r"^dispatch\.output\.commands: "):
                E.evidence_rule(d)
        d = self.definition()
        del d["dispatch"]["output"]["commands"]
        with self.assertRaisesRegex(E.Malformed, "no evidence rule"):
            E.evidence_rule(d)
        path = os.path.join(self.tmp, "bad.json")
        with open(path, "w") as f:
            json.dump(d, f)
        adir = os.path.join(self.tmp, "a")
        materialize(attempt(), adir)
        r = self.run_script("verdict", adir, "--definition", path)
        self.assertEqual(r.returncode, 2)
        self.assertIn("dispatch.output.commands", r.stderr)

    def test_the_wrapper_and_pointers_are_the_definitions(self):
        adir = os.path.join(self.tmp, "a")
        materialize(attempt(), adir)
        d = self.definition()
        d["dispatch"]["output"]["commands"]["wrapper"] = {"split": "posix", "shells": ["sh"], "flags": ["-c"]}
        v = E.judge(adir, E.evidence_rule(d))
        self.assertEqual((v["verdict"], v["l3"]), ("inconclusive", "unobserved"))
        d = self.definition()                                # no wrapper: every text is the command as it stands
        del d["dispatch"]["output"]["commands"]["wrapper"]
        v = E.judge(adir, E.evidence_rule(d))
        self.assertEqual((v["verdict"], v["l2"], v["l3"]), ("inconclusive", "used; acquisition unobserved", "unobserved"))
        d = self.definition()
        d["dispatch"]["output"]["commands"]["status"] = {"/item/status": "done"}
        self.assertEqual(E.judge(adir, E.evidence_rule(d))["digest"], "absent")
        d = self.definition()                                # a select that picks no line: no command at all
        d["dispatch"]["output"]["commands"]["select"] = {"/type": "item.completed", "/item/type": "exec"}
        v = E.judge(adir, E.evidence_rule(d))
        self.assertEqual((v["l2"], v["l3"], v["digest"]), ("used; acquisition unobserved", "unobserved", "absent"))

    def test_the_commands_are_read_by_the_provider_library(self):
        """No second reader: the command records are lib/provider.py's command_events, with the rule as the definition holds it."""
        adir = os.path.join(self.tmp, "a")
        materialize(attempt(), adir)
        r = rule()
        with mock.patch.object(E.provider, "command_events", wraps=E.provider.command_events) as seen:
            self.assertEqual(E.judge(adir, r)["verdict"], "pass")
        self.assertEqual(seen.call_count, 1)
        self.assertEqual(seen.call_args[0][0], r)
        self.assertFalse(hasattr(E, "STREAM") and any(k in E.STREAM for k in ("command", "output", "exit", "status", "wrapper")))

    def test_the_command_line(self):
        adir = os.path.join(self.tmp, "a")
        materialize(attempt(), adir)
        r = self.run_script("verdict", adir, "--definition", DEFINITION)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["verdict"], "pass")
        bdir = os.path.join(self.tmp, "b")
        materialize(attempt("B", 1, "none"), bdir)
        r = self.run_script("verdict", bdir, "--definition", DEFINITION)
        self.assertEqual((r.returncode, json.loads(r.stdout)["verdict"]), (0, "pass"))
        cdir = os.path.join(self.tmp, "c")
        materialize(grep_instead(attempt()), cdir)
        r = self.run_script("verdict", cdir, "--definition", DEFINITION)
        self.assertEqual((r.returncode, json.loads(r.stdout)["verdict"]), (1, "inconclusive"))
        self.assertEqual(self.run_script("verdict").returncode, 2)
        self.assertEqual(self.run_script("check", os.path.join(self.tmp, "none")).returncode, 2)


class Bundles(Case):
    def copy(self):
        dst = os.path.join(tempfile.mkdtemp(dir=self.tmp), "bundle")
        shutil.copytree(BUNDLE, dst, symlinks=True)
        return dst

    def test_the_bundles_rule_is_the_shipped_one(self):
        with open(os.path.join(BUNDLE, "definition.json"), encoding="utf-8") as f:
            got = json.load(f)["dispatch"]["output"]["commands"]
        self.assertEqual(got, shipped()["dispatch"]["output"]["commands"],
                         "the shipped evidence rule changed: python3 tests/test_run_evidence.py --write-fixture " + os.path.relpath(BUNDLE, ROOT))

    def test_check_reproduces_the_fixture_bundle(self):
        r = self.run_script("check", BUNDLE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["verdict"], "pass")
        self.assertEqual(out["problems"], [])
        with open(os.path.join(BUNDLE, "bundle.json"), "rb") as f:
            self.assertEqual(out["bundle_sha256"], hashlib.sha256(f.read()).hexdigest())
        self.assertEqual({k: [(x["attempt"], x["verdict"], x["reproduced"]) for x in v["attempts"]] for k, v in out["arms"].items()},
                         {"A": [(1, "inconclusive", True), (2, "pass", True)], "B": [(1, "pass", True)], "C": [(1, "pass", True)]})
        self.assertEqual({k: v["verdict"] for k, v in out["arms"].items()}, {"A": "pass", "B": "pass", "C": "pass"})
        self.assertEqual(out["arms"]["A"]["attempts"][1]["client_version"], "fixture-client 1.0.0")

    def test_the_fixture_is_what_the_builder_writes(self):
        fresh = os.path.join(self.tmp, "fresh")
        build_bundle(fresh)

        def tree(root):
            got = {}
            for d, _, names in os.walk(root):
                for n in names:
                    with open(os.path.join(d, n), "rb") as f:
                        got[os.path.relpath(os.path.join(d, n), root)] = f.read()
            return got
        self.assertEqual(tree(fresh), tree(BUNDLE), "rewrite the fixture: python3 tests/test_run_evidence.py --write-fixture " + os.path.relpath(BUNDLE, ROOT))

    def test_a_changed_bundle_fails(self):
        b = self.copy()
        with open(os.path.join(b, "A", "2", "report.md"), "a") as f:
            f.write("\n")
        r = self.run_script("check", b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("bundle: A/2/report.md does not have its listed sha256", json.loads(r.stdout)["problems"])
        b = self.copy()                                      # a kept verdict that the files do not give, sealed again
        with open(os.path.join(b, "A", "1", "verdict.json")) as f:
            v = json.load(f)
        v["verdict"] = "pass"
        with open(os.path.join(b, "A", "1", "verdict.json"), "w") as f:
            json.dump(v, f)
        seal(b)
        r = self.run_script("check", b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("A/1: verdict.json is not the verdict judged again", json.loads(r.stdout)["problems"])

    def test_the_layout_and_the_order_of_attempts(self):
        b = self.copy()
        os.makedirs(os.path.join(b, "home"))
        with open(os.path.join(b, "home", "auth.json"), "w") as f:
            f.write("{}")
        out = json.loads(self.run_script("check", b).stdout)
        self.assertEqual(out["verdict"], "fail")
        self.assertIn("a sign-in file name", out["problems"][0])
        b = self.copy()
        os.symlink("1", os.path.join(b, "A", "3"))
        self.assertIn("is a link", json.loads(self.run_script("check", b).stdout)["problems"][0])
        b = self.copy()                                      # a pass that is repeated: only an inconclusive attempt may be
        shutil.rmtree(os.path.join(b, "A"))
        materialize(attempt("A", 1), os.path.join(b, "A", "1"), verdict=True)
        materialize(attempt("A", 2), os.path.join(b, "A", "2"), verdict=True)
        seal(b)
        out = json.loads(self.run_script("check", b).stdout)
        self.assertIn("arm A: attempt 1 was pass, and only an inconclusive attempt is repeated", out["problems"])
        b = self.copy()                                      # secrets used again by another attempt
        shutil.rmtree(os.path.join(b, "C"))
        c = attempt("C", 1, "checkout-link")
        c["exp"]["l3"] = attempt("A", 2)["exp"]["l3"]
        c["exp"]["digest"] = E.digest_of(c["exp"]["nonce"], c["exp"]["l1"], c["exp"]["l2"], c["exp"]["l3"])
        materialize(c, os.path.join(b, "C", "1"), verdict=True)
        seal(b)
        out = json.loads(self.run_script("check", b).stdout)
        self.assertIn("C/1: l3 repeats a secret of A/2 (every attempt has new ones)", out["problems"])
        b = self.copy()                                      # an arm with only an inconclusive attempt does not pass
        shutil.rmtree(os.path.join(b, "A", "2"))
        seal(b)
        r = self.run_script("check", b)
        self.assertEqual((r.returncode, json.loads(r.stdout)["arms"]["A"]["verdict"]), (1, "inconclusive"))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--write-fixture"] and len(sys.argv) == 3:
        if os.path.exists(sys.argv[2]):
            shutil.rmtree(sys.argv[2])
        build_bundle(sys.argv[2])
        sys.exit(0)
    unittest.main()

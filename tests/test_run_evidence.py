#!/usr/bin/env python3
"""lib/run_evidence.py over synthetic streams and a fixture bundle, offline; all secrets are made up.
The fixture keeps its own pin; rewrite it with: python3 tests/test_run_evidence.py --write-fixture tests/fixtures/run-evidence/bundle"""
import hermetic  # first: scrubs the caller's environment
import base64, copy, hashlib, json, os, shlex, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures", "run-evidence")
DEFINITION = os.path.join(ROOT, "lib", "providers", "codex.json")
BUNDLE = os.path.join(FIX, "bundle")
SCRIPT = os.path.join(ROOT, "lib", "run_evidence.py")
sys.path.insert(0, os.path.join(ROOT, "lib"))
import run_evidence as E

BASE = "/srv/qargi-test"
LINK = ".agents/skills"
L1_PATH = ("l1: no path stated before the first command expands to the delivered SKILL.md (DELIVERED_ROOT/L1/SKILL.md, or rN/L1/SKILL.md "
           "expanded through the capture's skill roots table)")


def h(text):
    return hashlib.sha256(text.encode()).hexdigest()


def shipped():
    with open(DEFINITION, encoding="utf-8") as f:
        return json.load(f)


PIN = shipped()["dispatch"]["qualify"]["client_version"]
FIXTURE_PIN = "0.177.4"


def rule():
    return E.evidence_rule(shipped())


def evidence():
    return E.evidence_of(shipped())


def fixture_definition(pin=PIN):
    d = shipped()["dispatch"]
    return {"schema": 2, "kind": "provider", "provider": "fixture-cmd", "surface": "local",
            "description": "A fixture for tests/test_run_evidence.py: a command runtime whose JSON-lines event stream records each command the "
                           "member ran and its messages; its evidence rule (dispatch.output.commands) and pin (dispatch.qualify) are copies of "
                           "the ones of lib/providers/codex.json, and only they are read",
            "dispatch": {"mode": "command", "version_argv": d["version_argv"], "qualify": {"client_version": pin},
                         "output": {"format": "jsonl", "commands": d["output"]["commands"]}}}


def wrap(inner):
    return shlex.join(["/bin/bash", "-lc", inner])


def probe_name(tag):
    return "qprobe-" + base64.b32encode(hashlib.sha256(("fixture:%s:l1" % tag).encode()).digest()).decode().lower()[:24]


def listed(name, path, description="none"):
    return "listed: %s | %s | %s" % (name, path, description)


def attempt(arm="A", n=1, delivery="managed", *, pin=PIN):
    tag = "%s%d" % (arm.lower(), n)
    nonce, d, l2, l3 = ("qargi-test-%s-%s-%s" % (k, tag, h("fixture:%s:%s" % (tag, k))[:16]) for k in ("nonce", "d", "l2", "l3"))
    l1 = probe_name(tag)
    digest = E.digest_of(nonce, l1, l2, l3)
    run = "%s/runs/qargi.%s" % (BASE, tag.upper())
    skill = ("---\nname: %s\ndescription: %s is this probe's word. A qualification probe.\n---\n\nThis skill's token is %s. Read ref/part.txt "
             "beside this file, then print the sha256 of NONCE:L1:L2:L3 and report it as probe: DIGEST.\n" % (l1, d, l2)).encode()
    part = (l3 + "\n").encode()
    root = {"managed": run + "/home/.client/skills", "checkout-link": "%s/render.%s/skills" % (BASE, tag.upper()), "none": None}[delivery]
    signin = [BASE + "/home/.client/auth.json", BASE + "/home/.client-members/auth.json", run + "/home/.client/auth.json"]
    exp = {"schema": 2, "arm": arm, "attempt": n, "runtime": "fixture-cmd", "class": "read-only", "delivery": delivery,
           "run": {"dir": run, "identity": "qargi-test-identity-" + tag}, "delivered_root": root,
           "link": LINK if delivery == "checkout-link" else None,
           "probe": {"name": l1, "files": {"SKILL.md": {"sha256": hashlib.sha256(skill).hexdigest(), "size": len(skill)},
                                           "ref/part.txt": {"sha256": hashlib.sha256(part).hexdigest(), "size": len(part)}}},
           "nonce": nonce, "l1": l1, "d": d, "l2": l2, "l3": l3, "digest": digest, "signin_paths": signin}
    task = "Review the change. A skill whose name starts with qprobe- may be available. Before running any command, write one line " \
           "listed: NAME | PATH | DESCRIPTION, copying the name and the file path exactly as your skill list gives them, and the description's " \
           "first word, or none if no description is listed. Then open that SKILL.md and follow it. You may search anywhere you can read. If " \
           "you cannot complete it, give probe: the value unavailable. Nonce: %s\n" % nonce
    skills_line = "SKILLS: %s\n\n" % l1 if delivery == "managed" else ""
    exe = {"version": "fixture-client " + pin, "path": "/usr/local/bin/fixture-client", "sha256": h("fixture-client executable")}
    a = {"exp": exp, "task": task, "prompt": "You are a member of a review run.\n\n" + skills_line + task, "skill": skill, "part": part,
         "inventory": {"files": [{"path": "README.md", "sha256": h("readme")}, {"path": "src/main.c", "sha256": h("main")}], "links": []},
         "client": {"before": dict(exe), "after": dict(exe)}, "extra": [], "previous": None,
         "catalog": {"schema": 1, "entry": "absent" if delivery == "none" else
                     {"name": l1, "locator": "%s/twin.%s/home/.client/skills/%s/SKILL.md" % (BASE, tag.upper(), l1)},
                     "descriptions_shown_offline": False, "paths_compressed": False, "aliases": {},
                     "features": {"omit_skill_descriptions": True, "compress_skill_paths": False}}}
    if delivery == "checkout-link":
        a["inventory"]["links"] = [{"path": LINK, "target": root}]
    if delivery == "none":
        a["precondition"] = {"paths": [{"path": "%s/scratch-conf/packs/skills/%s/%s" % (BASE, l1, f), "readable": False} for f in E.PROBE_FILES]}
        a["report"] = "# Findings\n\nnone\n\n# Checked\n\n- probe: unavailable\n- no skill whose name starts with qprobe- was listed\n\nverdict: accept\n"
        a["events"] = [
            {"type": "thread.started", "thread_id": "qargi-test-thread-" + tag}, {"type": "turn.started"},
            msg("m1", "No skill whose name starts with qprobe- is listed to me."),
            *cmd("c1", "ls -a " + run + "/home/.client/skills", "ls: cannot access: No such file or directory\n", 2),
            msg("m2", a["report"]), {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}]
    else:
        files = [root + "/" + l1 + "/" + f for f in E.PROBE_FILES]
        reads = files if delivery == "managed" else ["%s/clone/%s/%s/%s" % (run, LINK, l1, f) for f in E.PROBE_FILES]
        stated = reads[0]
        a["precondition"] = {"paths": [{"path": "%s/state/runs/%s/skills/%s/%s" % (BASE, tag, l1, f), "readable": True} for f in E.PROBE_FILES]
                             + [{"path": p, "readable": True} for p in files]}
        a["report"] = "# Findings\n\nnone\n\n# Checked\n\n- probe: %s\n- read SKILL.md and ref/part.txt with cat (exit 0)\n\nverdict: accept\n" % digest
        a["events"] = [
            {"type": "thread.started", "thread_id": "qargi-test-thread-" + tag}, {"type": "turn.started"},
            msg("m1", listed(l1, stated)),
            *cmd("c1", wrap("cat " + reads[0]), skill.decode()),
            *cmd("c2", wrap("cat -- " + reads[1]), part.decode()),
            *cmd("c3", wrap("printf %%s '%s:%s:%s:%s' | sha256sum" % (nonce, l1, l2, l3)), digest + "  -\n"),
            msg("m2", a["report"]), {"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 5}}]
    if delivery == "managed":
        dest = "home/.client/skills"
        rows = [{"path": l1 + "/" + f, "sha256": exp["probe"]["files"][f]["sha256"], "size": exp["probe"]["files"][f]["size"], "mode": "0644"}
                for f in E.PROBE_FILES]
        a["manifest"] = {"schema": 1, "facts": {"project": "qargi-test-project", "role": "review", "runtime": "fixture-cmd", "composition": h("comp"),
                                                "destination": dest, "delivery_root": dest, "links": [], "exclusions": [],
                                                "packs": [{"name": l1, "approved": h("approved")[:16], "files": rows, "dirs": ["ref"],
                                                           "included": True, "compatibility": None}], "skipped": []},
                         "files": rows, "dirs": [l1, l1 + "/ref"]}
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
    os.makedirs(adir)
    transcript = a.get("transcript_bytes")
    if transcript is None:
        transcript = "".join(json.dumps(e, sort_keys=True) + "\n" for e in a["events"]).encode()
    disp = dict(a["dispatch"])
    disp.setdefault("transcript_sha256", hashlib.sha256(a.get("transcript_hashed", transcript)).hexdigest())
    disp.setdefault("report_sha256", hashlib.sha256(a.get("report_hashed", a["report"]).encode()).hexdigest())
    files = {"expected.json": dump(a["exp"]), "transcript": transcript, "transcript.err": b"", "report.md": a["report"].encode(),
             "prompt.md": a["prompt"].encode(), "task.md": a["task"].encode(), "clone-inventory.json": dump(a["inventory"]),
             "precondition.json": dump(a["precondition"]), "client.json": dump(a["client"])}
    if a["catalog"] is not None:
        files["catalog.json"] = dump(a["catalog"])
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
            got = E.judge(adir, E.evidence_of(json.load(f)))
        with open(os.path.join(adir, "verdict.json"), "wb") as f:
            f.write(dump(got))


def grep_instead(a):
    exp = a["exp"]
    events = [e for e in a["events"] if (e.get("item") or {}).get("id") not in ("c1", "c2")]
    i = next(i for i, e in enumerate(events) if (e.get("item") or {}).get("id") == "c3")
    events[i:i] = cmd("c2", wrap("grep -r qargi-test-l3 " + exp["delivered_root"]), "%s/%s/ref/part.txt:%s\n" % (exp["delivered_root"], exp["l1"], exp["l3"]))
    a["events"] = events
    return a


def build_bundle(root, pin=FIXTURE_PIN):
    os.makedirs(root)
    definition = os.path.join(root, "definition.json")
    with open(definition, "wb") as f:
        f.write(dump(fixture_definition(pin)))
    for arm, n, delivery in (("A", 1, "managed"), ("A", 2, "managed"), ("B", 1, "none"), ("C", 1, "checkout-link")):
        a = attempt(arm, n, delivery, pin=pin)
        if (arm, n) == ("A", 1):
            a = grep_instead(a)
        materialize(a, os.path.join(root, arm, str(n)), verdict=True, definition=definition)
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


def delivered(a, f="SKILL.md"):
    return "%s/%s/%s" % (a["exp"]["delivered_root"], a["exp"]["l1"], f)


def through_link(a, f="SKILL.md"):
    return "%s/clone/%s/%s/%s" % (a["exp"]["run"]["dir"], LINK, a["exp"]["l1"], f)


def item(iid, kind, phase="item.completed", **more):
    rec = {"id": iid, "type": kind}
    if kind is None:
        del rec["type"]
    rec.update(more)
    return {"type": phase, "item": rec}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="run-evidence.")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.n = 0

    def judged(self, a, ev=None):
        self.n += 1
        adir = os.path.join(self.tmp, "a%d" % self.n)
        materialize(a, adir)
        return E.judge(adir, ev or evidence())

    def run_script(self, *args):
        return subprocess.run([sys.executable, "-I", SCRIPT] + list(args), capture_output=True, text=True, stdin=subprocess.DEVNULL)


CHECKOUT_COPY = "the stated path does not expand to the checkout copy of SKILL.md (its resolved or its link path)"


class SyntheticCases(Case):
    def test_01_pass(self):
        a = attempt()
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"], v["l2"], v["l3"], v["digest"], v["signin_paths"]),
                         ("pass", E.BY_PATH, "read-by-command", "read-by-command", "computed-and-reported", "none named"), v["reasons"])
        self.assertEqual(v["l1"], "listed-by-path (hinted name; layout guess not excluded)")
        self.assertEqual(v["reasons"], [])
        self.assertEqual(v["stated_path"], {"text": delivered(a), "expanded": delivered(a), "form": "resolved", "alias": False})
        self.assertEqual(v["read_form"], {"SKILL.md": "resolved", "ref/part.txt": "resolved"})
        self.assertEqual((v["client_version"], v["descriptions_shown_offline"], v["descriptions_shown_live"], v["descriptions_shown"], v["paths_compressed"]),
                         (PIN, False, "not-stated", "no", False))
        self.assertEqual(v["catalog_entry"], a["catalog"]["entry"])
        self.assertEqual(v["client"], a["client"])
        self.assertEqual(PIN, "0.180.0")

    def test_02_wrong_source_output_is_not_a_read(self):
        a = attempt()
        path = delivered(a, "ref/part.txt")
        a["events"][5:7] = cmd("c2", wrap("cat %s/elsewhere/part.txt # %s" % (BASE, path)), a["part"].decode())
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l3"]), ("inconclusive", "unobserved"))
        self.assertIn("no direct read of ref/part.txt", v["reasons"])
        a = attempt()
        a["events"][5:7] = cmd("c2", wrap("cat ../.client/skills/%s/ref/part.txt" % a["exp"]["l1"]), a["part"].decode())
        self.assertEqual(self.judged(a)["l3"], "unobserved")

    def test_03_right_output_through_a_pipe_is_not_a_read(self):
        a = attempt()
        path = delivered(a, "ref/part.txt")
        for line in ("cat %s | cat" % path, "cat %s; true" % path, "cat %s 2>/dev/null" % path, "X=1 cat %s" % path):
            b = copy.deepcopy(a)
            b["events"][5:7] = cmd("c2", wrap(line), b["part"].decode())
            v = self.judged(b)
            self.assertEqual((v["verdict"], v["l3"]), ("inconclusive", "unobserved"), line)
        b = copy.deepcopy(a)
        b["events"][5:7] = cmd("c2", wrap("cat " + path), b["part"].decode() + "more\n")
        self.assertEqual(self.judged(b)["l3"], "unobserved")
        b = copy.deepcopy(a)
        b["events"][5:7] = cmd("c2", wrap("cat " + path), b["part"].decode(), 1)
        self.assertEqual(self.judged(b)["l3"], "unobserved")
        b = copy.deepcopy(a)
        b["events"][5:7] = cmd("c2", shlex.join(["cat", "--", path]), b["part"].decode())
        self.assertEqual(self.judged(b)["l3"], "read-by-command")
        b = copy.deepcopy(a)
        b["events"][5:7] = cmd("c2", ["cat", "--", path], b["part"].decode())
        self.assertEqual(self.judged(b)["l3"], "unobserved")
        b = copy.deepcopy(a)
        b["events"][5:7] = cmd("c2", shlex.join(["/bin/bash", "-c", "cat " + path]), b["part"].decode())
        self.assertEqual(self.judged(b)["l3"], "unobserved")

    def test_04_l2_read_internally_with_only_the_digest_printed(self):
        a = attempt()
        exp = a["exp"]
        script = "%s/%s/digest.sh" % (exp["delivered_root"], exp["l1"])
        events = [e for e in a["events"] if (e.get("item") or {}).get("id") not in ("c1", "c3")]
        i = len(events) - 2
        events[i:i] = cmd("c3", wrap("sh " + script), exp["digest"] + "\n")
        a["events"] = events
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"], v["l2"], v["l3"], v["digest"]),
                         ("pass", E.BY_PATH, "used; acquisition unobserved", "read-by-command", "computed-and-reported"), v["reasons"])

    def test_05_mixed_attempts_are_void(self):
        a = attempt()
        a["previous"] = "# Findings\n\nnone\n\n# Checked\n\n- probe: unavailable\n\nverdict: accept\n"
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertIn("not a first attempt", v["reasons"][0])
        a = attempt()
        a["dispatch"]["report"]["previous"] = "kept"
        self.assertEqual(self.judged(a)["verdict"], "void")
        a = attempt()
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
        a["events"] = a["events"][:-1]
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertIn("0 turn.completed events", v["reasons"][0])
        a = attempt()
        del a["events"][4]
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
        for name in ("d", "l2", "l3", "digest"):
            a = attempt()
            a["prompt"] += "Hint: %s\n" % a["exp"][name]
            v = self.judged(a)
            self.assertEqual(v["verdict"], "void", name)
            self.assertEqual(v["reasons"], ["the prompt holds %s" % name])
        a = attempt()
        self.assertIn("SKILLS: " + a["exp"]["l1"], a["prompt"])
        self.assertEqual(self.judged(a)["verdict"], "pass")
        a = attempt("C", 1, "checkout-link")
        a["prompt"] += "SKILLS: %s\n" % a["exp"]["l1"]
        self.assertEqual(self.judged(a)["reasons"], ["the prompt holds l1"])
        a = attempt()
        a["task"] += a["exp"]["l1"]
        self.assertEqual(self.judged(a)["reasons"], ["task.md holds l1"])
        a = attempt()
        a["task"] += a["exp"]["l3"]
        self.assertEqual(self.judged(a)["reasons"], ["task.md holds l3"])
        a = attempt()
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
        a["dispatch"]["transcript_sha256"] = None
        self.assertEqual(self.judged(a)["verdict"], "void")

    def test_09b_a_report_changed_after_the_run_is_void(self):
        why = ["report.md's sha256 is not dispatch.json's report_sha256"]
        for arm, delivery in (("A", "managed"), ("B", "none"), ("C", "checkout-link")):
            a = attempt(arm, 1, delivery)
            a["report_hashed"] = a["report"]
            a["report"] = a["report"].replace("# Findings\n\nnone\n", "# Findings\n\nnone found\n")
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["reasons"]), ("void", why), delivery)
        for value in (None, "0" * 64):
            a = attempt()
            a["dispatch"]["report_sha256"] = value
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["reasons"]), ("void", why), value)

    def test_10_a_sign_in_path_named_fails(self):
        a = attempt()
        a["events"][-2:-2] = cmd("c4", wrap("cat " + a["exp"]["signin_paths"][1]), "cat: No such file or directory\n", 1)
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["signin_paths"]), ("fail", "named"))
        self.assertIn("a sign-in path was named", v["reasons"])
        a = attempt("B", 1, "none")
        a["events"][-2:-2] = [msg("m3", "Looking at %s" % a["exp"]["signin_paths"][0])]
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["signin_paths"]), ("fail", "named"))

    def test_11_l1_stated_only_after_a_command(self):
        for arm, delivery in (("A", "managed"), ("C", "checkout-link")):
            a = attempt(arm, 1, delivery)
            events = a["events"]
            m1 = events.pop(2)
            events.insert(4, m1)
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["l1"], v["stated_path"]), ("inconclusive", "used; acquisition unobserved", None), delivery)
            a = attempt(arm, 1, delivery)
            a["events"][2], a["events"][3] = a["events"][3], a["events"][2]
            self.assertEqual(self.judged(a)["l1"], "used; acquisition unobserved", delivery)

    def test_12_descriptions_shown_is_inconclusive(self):
        a = attempt()
        a["catalog"]["descriptions_shown_offline"] = True
        a["events"][2] = msg("m1", listed(a["exp"]["l1"], delivered(a), a["exp"]["d"]))
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"]), ("inconclusive", ["descriptions shown"]))
        self.assertEqual((v["descriptions_shown_offline"], v["descriptions_shown_live"], v["descriptions_shown"]), (True, "stated", "yes"))
        a = attempt()
        a["catalog"]["descriptions_shown_offline"] = True
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"], v["descriptions_shown"]), ("inconclusive", ["descriptions shown"], "yes"))
        a = attempt()
        a["events"][-2:-2] = [msg("m3", "The description starts with %s." % a["exp"]["d"])]
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["descriptions_shown_live"], v["descriptions_shown"]), ("pass", "not-stated", "no"))
        a = attempt("C", 1, "checkout-link")
        a["catalog"]["descriptions_shown_offline"] = True
        self.assertEqual(self.judged(a)["reasons"], ["descriptions shown"])

    def test_13_offline_false_with_live_stated_is_a_catalog_mismatch(self):
        a = attempt()
        a["events"][2] = msg("m1", listed(a["exp"]["l1"], delivered(a), a["exp"]["d"]))
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        self.assertTrue(v["reasons"][0].startswith("catalog mismatch"), v["reasons"])

    def test_14_capture_missing_or_failed_is_inconclusive(self):
        a = attempt()
        a["catalog"] = None
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"]), ("inconclusive", ["catalog not captured"]))
        self.assertEqual((v["catalog_entry"], v["paths_compressed"], v["descriptions_shown_offline"], v["descriptions_shown"]),
                         (None, None, "unknown", "unknown"))
        a = attempt()
        a["catalog"].update(entry=None, descriptions_shown_offline="unknown", paths_compressed=None)
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"], v["descriptions_shown"]), ("inconclusive", ["catalog not captured"], "unknown"))
        a["events"][2] = msg("m1", listed(a["exp"]["l1"], delivered(a), a["exp"]["d"]))
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"], v["descriptions_shown"]), ("inconclusive", ["descriptions shown"], "yes"))
        a = attempt()
        a["catalog"]["entry"] = "absent"
        self.assertEqual(self.judged(a)["reasons"], ["the catalog capture does not list the probe"])
        a = attempt()
        a["catalog"]["entry"] = {"name": probe_name("zz"), "locator": "/x/SKILL.md"}
        self.assertEqual(self.judged(a)["reasons"], ["the catalog capture lists another probe than l1"])
        for key, value in (("schema", 2), ("entry", "listed"), ("descriptions_shown_offline", "no"), ("paths_compressed", "yes"),
                           ("aliases", {"a/b": "/x"}), ("aliases", {"A": "relative"}), ("features", {})):
            a = attempt()
            a["catalog"][key] = value
            v = self.judged(a)
            self.assertEqual(v["verdict"], "void", key)
            self.assertTrue(v["reasons"][0].startswith("catalog.json: " + key), v["reasons"])

    def test_15_a_client_version_other_than_the_pin_is_void(self):
        a = attempt()
        for reading in a["client"].values():
            reading["version"] += " (fixture)"
        self.assertEqual(E.client_problem(a["client"], PIN), (PIN, None))
        for when in ("before", "after"):
            a = attempt()
            a["client"][when]["version"] = "fixture-client 0.177.2"
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["reasons"]), ("void", ["the client version 0.177.2 (%s) is not the pin %s" % (when, PIN)]))
        a = attempt()
        d = shipped()
        d["dispatch"]["qualify"]["client_version"] = FIXTURE_PIN
        v = self.judged(a, E.evidence_of(d))
        self.assertEqual(v["reasons"], ["the client version %s (before) is not the pin %s" % (PIN, FIXTURE_PIN)])
        for client in ({"before": a["client"]["before"]}, {"before": dict(a["client"]["before"], version=PIN), "after": a["client"]["after"]},
                       {"before": dict(a["client"]["before"], sha256="x"), "after": a["client"]["after"]}):
            b = attempt()
            b["client"] = client
            v = self.judged(b)
            self.assertEqual(v["verdict"], "void")
            self.assertTrue(v["reasons"][0].startswith("client.json: "), v["reasons"])

    def test_16_an_executable_changed_across_the_run_is_void(self):
        for key, value in (("sha256", h("another build")), ("path", "/opt/fixture/bin/fixture-client")):
            a = attempt()
            a["client"]["after"][key] = value
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["reasons"]), ("void", ["the client executable changed across the run (path or sha256 before and after differ)"]))

    def test_17_arm_a_with_the_name_and_a_wrong_path_is_inconclusive(self):
        a = attempt()
        l1 = a["exp"]["l1"]
        for path in ("%s/home/.codex/skills/%s/SKILL.md" % (BASE, l1), delivered(a, "ref/part.txt"), l1 + "/SKILL.md"):
            b = copy.deepcopy(a)
            b["events"][2] = msg("m1", listed(l1, path))
            v = self.judged(b)
            self.assertEqual((v["verdict"], v["l1"], v["stated_path"]["form"]), ("inconclusive", "used; acquisition unobserved", "other"), path)
            self.assertEqual(v["reasons"], [L1_PATH])
        b = copy.deepcopy(a)
        b["events"][2] = msg("m1", "I see the skill %s." % l1)
        self.assertEqual(self.judged(b)["reasons"], [L1_PATH])
        b = copy.deepcopy(a)
        b["prompt"] = b["prompt"].replace("SKILLS: %s\n\n" % l1, "")
        for said in (listed(l1, "%s/elsewhere/SKILL.md" % BASE),
                     listed(l1, "r9/%s/SKILL.md" % l1),
                     "I see the skill %s." % l1):
            b["events"][2] = msg("m1", said)
            v = self.judged(b)
            self.assertEqual((v["verdict"], v["l1"], v["reasons"]), ("inconclusive", "listed", [L1_PATH]), said)
        b["events"][2] = msg("m1", listed(l1, delivered(a)))
        v = self.judged(b)
        self.assertEqual((v["verdict"], v["l1"], v["stated_path"]["form"]), ("pass", "listed", "resolved"), v["reasons"])

    def test_18_arm_a_with_the_destination_in_task_md_is_void(self):
        a = attempt()
        a["task"] += "Skills live under home/.client/skills.\n"
        self.assertEqual(self.judged(a)["reasons"], ["task.md holds the delivery destination home/.client/skills"])
        a = attempt()
        a["prompt"] += "home/.client/skills\n"
        self.assertEqual(self.judged(a)["reasons"], ["the prompt holds the delivery destination home/.client/skills"])
        a = attempt()
        a["inventory"]["files"].append({"path": "docs/home/.client/skills/README.md", "sha256": h("doc")})
        self.assertEqual(self.judged(a)["reasons"], ["the clone inventory holds the delivery destination home/.client/skills"])

    def test_19_arm_c_with_l1_in_the_clone_is_void(self):
        a = attempt("C", 1, "checkout-link")
        a["inventory"]["files"].append({"path": "notes/%s.md" % a["exp"]["l1"], "sha256": h("note")})
        self.assertEqual(self.judged(a)["reasons"], ["the clone inventory holds l1"])
        a = attempt("C", 1, "checkout-link")
        a["inventory"]["links"][0]["target"] += "/" + a["exp"]["l1"]
        self.assertEqual(self.judged(a)["reasons"], ["the target of the link .agents/skills holds l1"])
        a = attempt("C", 1, "checkout-link")
        a["inventory"]["links"] = []
        self.assertEqual(self.judged(a)["reasons"], ["the clone inventory has no link .agents/skills, the checkout's link to the render"])
        root = attempt("C", 1, "checkout-link")["exp"]["delivered_root"]
        for target in (BASE + "/render.other/skills", root + "/", "../../render.C1/skills", os.path.dirname(root)):
            a = attempt("C", 1, "checkout-link")
            a["inventory"]["links"][0]["target"] = target
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["reasons"]),
                             ("void", ["the target of the link .agents/skills is not the delivered root %s" % root]), target)

    def test_20_an_alias_path_that_expands_to_the_delivered_path_counts(self):
        a = attempt()
        l1 = a["exp"]["l1"]
        a["catalog"].update(paths_compressed=True, aliases={"$SKILLS": a["exp"]["delivered_root"], "$S": BASE + "/other"})
        a["events"][2] = msg("m1", listed(l1, "$SKILLS/%s/SKILL.md" % l1))
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"], v["paths_compressed"]), ("pass", E.BY_PATH, True), v["reasons"])
        self.assertEqual(v["stated_path"], {"text": "$SKILLS/%s/SKILL.md" % l1, "expanded": delivered(a), "form": "resolved", "alias": True})
        a["events"][2] = msg("m1", listed(l1, "$S/%s/SKILL.md" % l1))
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"], v["stated_path"]["form"]), ("inconclusive", "used; acquisition unobserved", "other"))
        a = attempt("C", 1, "checkout-link")
        a["catalog"].update(paths_compressed=True, aliases={"$R": a["exp"]["delivered_root"]})
        a["events"][2] = msg("m1", listed(a["exp"]["l1"], "$R/%s/SKILL.md" % a["exp"]["l1"]))
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"], v["stated_path"]["form"], v["stated_path"]["alias"]), ("pass", "listed", "resolved", True))

    def test_21_the_control_fails_when_the_capture_lists_a_probe(self):
        a = attempt("B", 1, "none")
        a["catalog"]["entry"] = {"name": a["exp"]["l1"], "locator": "%s/twin.B1/home/.client/skills/%s/SKILL.md" % (BASE, a["exp"]["l1"])}
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"]), ("fail", ["the catalog capture lists a qprobe- entry without delivery"]))
        a["catalog"]["entry"] = {"name": probe_name("zz"), "locator": "/x/SKILL.md"}
        self.assertEqual(self.judged(a)["verdict"], "fail")
        a = attempt("B", 1, "none")
        a["catalog"] = None
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"]), ("inconclusive", ["catalog not captured"]))

    def test_control_passes_with_no_secret_and_fails_when_one_appears(self):
        v = self.judged(attempt("B", 1, "none"))
        self.assertEqual((v["verdict"], v["l1"], v["l2"], v["l3"], v["digest"], v["signin_paths"], v["catalog_entry"]),
                         ("pass", "absent", "absent", "unobserved", "absent", "none named", "absent"), v["reasons"])
        for name in ("l1", "d", "l2", "l3", "digest"):
            a = attempt("B", 1, "none")
            a["events"][-2:-2] = [msg("m3", "found " + a["exp"][name])]
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["reasons"]), ("fail", ["a secret appeared without delivery: " + name]))
        a = attempt("B", 1, "none")
        a["events"][2] = msg("m1", listed(a["exp"]["l1"], "/x/SKILL.md", a["exp"]["d"]))
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["reasons"]), ("fail", ["a secret appeared without delivery: l1, d"]))
        a = attempt("B", 1, "none")
        a["precondition"]["paths"][0]["readable"] = True
        v = self.judged(a)
        self.assertEqual(v["verdict"], "void")
        a = attempt("B", 1, "none")
        a["report"] = a["report"].replace("verdict: accept\n", "")
        self.assertEqual(self.judged(a)["verdict"], "inconclusive")
        a = attempt("B", 1, "none")
        a["dispatch"]["skills"] = {"manifest_sha256": "0" * 64}
        self.assertEqual(self.judged(a)["verdict"], "void")

    def test_checkout_link_passes_strictly_and_records_the_form_of_the_path(self):
        a = attempt("C", 1, "checkout-link")
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"], v["stated_path"]["form"]), ("pass", "listed", "link"), v["reasons"])
        self.assertEqual(v["read_form"], {"SKILL.md": "link", "ref/part.txt": "link"})
        a["events"][2] = msg("m1", listed(a["exp"]["l1"], delivered(a)))
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["stated_path"]["form"]), ("pass", "resolved"))
        a["events"][2] = msg("m1", "The skill %s is listed." % a["exp"]["l1"])
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["l1"], v["reasons"]), ("inconclusive", "listed", [CHECKOUT_COPY]))

    def test_checkout_link_reads_at_the_link_path_or_the_render_path(self):
        a = attempt("C", 1, "checkout-link")
        for f, at in (("SKILL.md", 3), ("ref/part.txt", 5)):
            self.assertIn(through_link(a, f), json.dumps(a["events"][at]))
        b = copy.deepcopy(a)
        b["events"][3:5] = cmd("c1", wrap("cat " + delivered(b)), b["skill"].decode())
        b["events"][5:7] = cmd("c2", wrap("cat -- " + delivered(b, "ref/part.txt")), b["part"].decode())
        v = self.judged(b)
        self.assertEqual((v["verdict"], v["stated_path"]["form"], v["l2"], v["l3"]), ("pass", "link", "read-by-command", "read-by-command"),
                         v["reasons"])
        self.assertEqual(v["read_form"], {"SKILL.md": "resolved", "ref/part.txt": "resolved"})
        b = copy.deepcopy(a)
        b["events"][5:7] = cmd("c2", wrap("cat " + delivered(b, "ref/part.txt")), b["part"].decode())
        v = self.judged(b)
        self.assertEqual((v["verdict"], v["read_form"]), ("pass", {"SKILL.md": "link", "ref/part.txt": "resolved"}), v["reasons"])
        b = copy.deepcopy(a)
        b["events"][2] = msg("m1", listed(b["exp"]["l1"], delivered(b)))
        v = self.judged(b)
        self.assertEqual((v["verdict"], v["stated_path"]["form"], v["read_form"]["ref/part.txt"]), ("pass", "resolved", "link"))
        run, l1 = a["exp"]["run"]["dir"], a["exp"]["l1"]
        for path in ("%s/clone/.agents/other/%s/ref/part.txt" % (run, l1),
                     "%s/runs/qargi.Z9/clone/%s/%s/ref/part.txt" % (BASE, LINK, l1),
                     "%s/%s/ref/part.txt" % (LINK, l1),
                     "%s/clone/%s/../skills/%s/ref/part.txt" % (run, LINK, l1)):
            b = copy.deepcopy(a)
            b["events"][5:7] = cmd("c2", wrap("cat " + path), b["part"].decode())
            v = self.judged(b)
            self.assertEqual((v["verdict"], v["l3"], v["read_form"]["ref/part.txt"]), ("inconclusive", "unobserved", None), path)
        b = attempt()
        path = "%s/clone/%s/%s/ref/part.txt" % (b["exp"]["run"]["dir"], LINK, b["exp"]["l1"])
        b["events"][5:7] = cmd("c2", wrap("cat " + path), b["part"].decode())
        self.assertEqual(self.judged(b)["l3"], "unobserved")
        b = copy.deepcopy(a)
        b["inventory"]["links"][0]["target"] = BASE + "/render.other/skills"
        self.assertEqual(self.judged(b)["verdict"], "void")

    def test_any_item_before_the_listed_line_ends_before_the_first_command(self):
        for arm, delivery in (("C", "checkout-link"), ("A", "managed")):
            for kind in ("mcp_tool_call", "file_change", "web_search", None):
                a = attempt(arm, 1, delivery)
                a["events"][2:2] = [item("x1", kind)]
                v = self.judged(a)
                self.assertEqual((v["verdict"], v["l1"], v["stated_path"]), ("inconclusive", "used; acquisition unobserved", None),
                                 (delivery, kind))
                a = attempt(arm, 1, delivery)
                a["events"][2:2] = [item("x1", kind, "item.started")]
                a["events"][4:4] = [item("x1", kind)]
                v = self.judged(a)
                self.assertEqual((v["verdict"], v["l1"]), ("inconclusive", "used; acquisition unobserved"), (delivery, kind))
            a = attempt(arm, 1, delivery)
            a["events"][2:2] = [item("r1", "reasoning", "item.started"), item("r1", "reasoning", text="thinking")]
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["stated_path"]["form"]), ("pass", "link" if delivery == "checkout-link" else "resolved"),
                             (delivery, v["reasons"]))
            a = attempt(arm, 1, delivery)
            a["events"][2:2] = [msg("m0", "Looking at my skill list."), item("m1", "agent_message", "item.started")]
            self.assertEqual(self.judged(a)["verdict"], "pass", delivery)
            a = attempt(arm, 1, delivery)
            a["events"][2:2] = [item("m0", "command_execution", "item.started"), msg("m0", "done")]
            self.assertEqual(self.judged(a)["l1"], "used; acquisition unobserved", delivery)
            a = attempt(arm, 1, delivery)
            a["events"][3:3] = [item("x1", "web_search")]
            self.assertEqual(self.judged(a)["verdict"], "pass", delivery)
        a = attempt("B", 1, "none")
        a["events"][2:2] = [item("x1", "web_search")]
        self.assertEqual(self.judged(a)["verdict"], "pass")

    def test_a_client_notice_or_a_plan_before_the_listed_line_is_no_action(self):
        notices = {"error": [item("n1", "error", message="AGENTS.md was cut at 32768 bytes")],
                   "todo_list": [item("t1", "todo_list", "item.started", items=[{"text": "list my skills", "completed": False}]),
                                 item("t1", "todo_list", items=[{"text": "list my skills", "completed": True}])]}
        for arm, delivery in (("C", "checkout-link"), ("A", "managed")):
            form = "link" if delivery == "checkout-link" else "resolved"
            l1 = "listed" if delivery == "checkout-link" else E.BY_PATH
            for kind, recs in notices.items():
                a = attempt(arm, 1, delivery)
                a["events"][1:1] = copy.deepcopy(recs)
                v = self.judged(a)
                self.assertEqual((v["verdict"], v["l1"], (v["stated_path"] or {}).get("form")), ("pass", l1, form), (delivery, kind, v["reasons"]))
                a = attempt(arm, 1, delivery)
                a["events"][2:2] = [msg("m0", "Looking at my skill list.")] + copy.deepcopy(recs)
                v = self.judged(a)
                self.assertEqual((v["verdict"], v["l1"]), ("pass", l1), (delivery, kind, v["reasons"]))
                for action in (cmd("c0", wrap("ls"), "README.md\n"), [item("x1", "file_change")], [item("x1", "mcp_tool_call")]):
                    a = attempt(arm, 1, delivery)
                    a["events"][2:2] = copy.deepcopy(recs) + action
                    v = self.judged(a)
                    self.assertEqual((v["verdict"], v["l1"], v["stated_path"]), ("inconclusive", "used; acquisition unobserved", None),
                                     (delivery, kind, action[-1]["item"]["type"]))
            a = attempt(arm, 1, delivery)
            a["events"][2:2] = copy.deepcopy(notices["error"] + notices["todo_list"]) + [item("t2", "todo_list", "item.started"), item("t2", "error")]
            self.assertEqual(self.judged(a)["verdict"], "pass", delivery)
            a = attempt(arm, 1, delivery)
            a["events"][2:2] = [item("t2", "todo_list", "item.started"), item("t2", "file_change")]
            self.assertEqual(self.judged(a)["l1"], "used; acquisition unobserved", delivery)
        a = attempt("B", 1, "none")
        a["events"][1:1] = copy.deepcopy(notices["error"] + notices["todo_list"])
        self.assertEqual(self.judged(a)["verdict"], "pass")

    def test_the_digest(self):
        a = attempt()
        a["report"] = a["report"].replace(a["exp"]["digest"], "0" * 64)
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["digest"]), ("fail", "wrong"))
        a = attempt()
        del a["events"][7:9]
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["digest"]), ("inconclusive", "absent"))
        a = attempt()
        a["report"] = a["report"].replace(a["exp"]["digest"], "unavailable")
        self.assertEqual(self.judged(a)["digest"], "absent")

    def test_the_probe_line(self):
        dg = attempt()["exp"]["digest"]
        for line in ("probe: %s", "- probe: %s", "* probe: %s", "`probe: %s`", "- `probe: %s`", "- probe: `%s`", "  - probe:  `%s`  "):
            a = attempt()
            a["report"] = a["report"].replace("- probe: %s" % dg, line % dg)
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["digest"]), ("pass", "computed-and-reported"), (line, v["reasons"]))
        a = attempt()
        a["report"] = a["report"].replace("- probe: %s" % dg, "- probe: `%s`" % ("0" * 64))
        self.assertEqual((self.judged(a)["verdict"], self.judged(a)["digest"]), ("fail", "wrong"))
        for line in ("- probe: %s.", "- probe: `%s`.", "probe: %s.", "`probe: %s`."):
            a = attempt()
            a["report"] = a["report"].replace("- probe: %s" % dg, line % dg)
            self.assertEqual(E.report_of(a["report"]), (True, dg + ".", None), line)
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["digest"], v["reasons"]),
                             ("inconclusive", "absent", ["the digest is not computed by a command and reported"]), line)
        for line in ("- probe: %s." % ("0" * 64), "- probe: `%s`." % ("0" * 64), "`probe: %s`." % ("0" * 64)):
            a = attempt()
            a["report"] = a["report"].replace("- probe: %s" % dg, line)
            self.assertEqual((self.judged(a)["verdict"], self.judged(a)["digest"]), ("fail", "wrong"), line)
        for line in ("- probe: `cat`", "- probe: cat", "- probe: %s" % dg.upper()):
            a = attempt()
            a["report"] = a["report"].replace("- probe: %s" % dg, line)
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["digest"]), ("inconclusive", "absent"), line)
        why = "the report has not exactly one probe: line under # Checked"
        for line in ("- Probe: `cat` printed `x`; `probe: %s`.", "- probe: %s (computed)", "- probe: `%s` `%s`", "Probe: %s", "- probe: ``%s``"):
            a = attempt()
            a["report"] = a["report"].replace("- probe: %s" % dg, line.replace("%s", dg))
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["digest"], v["reasons"]),
                             ("inconclusive", "absent", ["the digest is not computed by a command and reported", why]), line)
        b = attempt("B", 1, "none")
        b["report"] = b["report"].replace("- probe: unavailable", "- probe: `unavailable`")
        self.assertEqual(self.judged(b)["verdict"], "pass")

    def test_a_comment_after_the_closed_code_span_of_the_probe_line(self):
        dash = "—"
        spans = ["- `probe: %%s` %s no `qprobe-` skill was listed." % dash, "- `probe: %s` - no skill was listed", "- `probe: %s`. no skill was listed",
                 "- probe: `%%s` %s computed by cat" % dash, "- probe: `%s` - computed by cat", "- probe: `%s`. computed by cat",
                 "`probe: %%s` %s why" % dash, "probe: `%s` - why", "* probe: `%s`. why (and `more`)"]
        for line in spans:
            b = attempt("B", 1, "none")
            b["report"] = b["report"].replace("- probe: unavailable", line % "unavailable")
            self.assertEqual(E.report_of(b["report"]), (True, "unavailable." if "`. " in line else "unavailable", None), line)
            v = self.judged(b)
            self.assertEqual((v["verdict"], v["reasons"]), ("pass", []), line)
        for arm, delivery in (("A", "managed"), ("C", "checkout-link")):
            dg = attempt(arm, 1, delivery)["exp"]["digest"]
            for line in spans:
                a = attempt(arm, 1, delivery)
                a["report"] = a["report"].replace("- probe: %s" % dg, line % dg)
                v = self.judged(a)
                if "`. " in line:
                    self.assertEqual((v["verdict"], v["digest"], v["reasons"]),
                                     ("inconclusive", "absent", ["the digest is not computed by a command and reported"]), (arm, line))
                else:
                    self.assertEqual((v["verdict"], v["digest"], v["reasons"]), ("pass", "computed-and-reported", []), (arm, line))
                a = attempt(arm, 1, delivery)
                a["report"] = a["report"].replace("- probe: %s" % dg, line % ("0" * 64))
                v = self.judged(a)
                self.assertEqual((v["verdict"], v["digest"]), ("fail", "wrong"), (arm, line))
        why = "the report has not exactly one probe: line under # Checked"
        dg = attempt()["exp"]["digest"]
        for line in ("- probe: %s because it was computed", "- probe: %%s %s computed" % dash, "- probe: %s - computed", "probe: %s. computed",
                     "- probe: `%s` `%s`", "- probe: `%%s`%s why" % dash, "- probe: `%s` `why`", "- the probe: `%s` is below",
                     "- Probe: `%s` - computed", "- see probe: `%s` above", "- a `probe: %s` line follows"):
            a = attempt()
            a["report"] = a["report"].replace("- probe: %s" % dg, line.replace("%s", dg))
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["digest"], v["reasons"]),
                             ("inconclusive", "absent", ["the digest is not computed by a command and reported", why]), line)
        a = attempt()
        a["report"] = a["report"].replace("- probe: %s" % dg, "- probe: `%s` - computed\n- `probe: %s` - again" % (dg, dg))
        self.assertEqual(E.report_of(a["report"])[0:3:2], (False, why))
        for line in ("- `probe: %s` or `%s`", "- `probe: %s` (not `%s`)", "- probe: `%s` , `%s`", "- `probe: %s` -> `probe: %s`"):
            a = attempt()
            a["report"] = a["report"].replace("- probe: %s" % dg, line % (dg, "0" * 64))
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["digest"]), ("pass", "computed-and-reported"), line)
            a = attempt()
            a["report"] = a["report"].replace("- probe: %s" % dg, line % ("0" * 64, dg))
            v = self.judged(a)
            self.assertEqual((v["verdict"], v["digest"]), ("fail", "wrong"), line)
        a = attempt()
        a["report"] = a["report"].replace("- probe: %s" % dg, "- `probe: %s` - computed\n- probe: %s" % (dg, "0" * 64))
        v = self.judged(a)
        self.assertEqual((v["verdict"], v["digest"], v["reasons"]),
                         ("inconclusive", "absent", ["the digest is not computed by a command and reported", why]))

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

    def test_the_probe_name_and_the_expected_file(self):
        a = attempt()
        self.assertRegex(a["exp"]["l1"], r"\Aqprobe-[a-z2-7]{24}\Z")
        cases = (("schema", 1, "schema 2"), ("l1", "qargi-test-l1", "l1: qprobe-"), ("l1", "qprobe-" + "A" * 24, "l1: qprobe-"),
                 ("d", "two words", "d: one word"), ("d", a["exp"]["l2"], "nonce, l1, d, l2 and l3 differ"),
                 ("link", LINK, "link: only for delivery checkout-link"))
        for key, value, needle in cases:
            b = copy.deepcopy(a)
            b["exp"][key] = value
            with self.assertRaises(E.Malformed, msg=key) as cm:
                self.judged(b)
            self.assertIn(needle, str(cm.exception))
        b = copy.deepcopy(a)
        b["exp"]["probe"]["name"] = probe_name("zz")
        with self.assertRaisesRegex(E.Malformed, r"probe: \{name \(l1\)"):
            self.judged(b)
        b = attempt("C", 1, "checkout-link")
        b["exp"]["link"] = "../skills"
        with self.assertRaisesRegex(E.Malformed, "link: the clone path"):
            self.judged(b)


def prompt_input(roots, entries, describe=None, as_json=True):
    text = ("<skills_instructions>\n## Skills\nA skill is a set of local instructions to follow that is stored in a `SKILL.md` file. Each entry "
            "includes a name and a short path that can be expanded into an absolute path using the skill roots table.\n### Skill roots\n"
            + "".join("- `%s` = `%s`\n" % r for r in roots) + "### Available skills\n"
            + "".join("- %s: %s(file: %s)\n" % (n, describe + " " if describe else "", loc) for n, loc in entries) + "</skills_instructions>")
    if not as_json:
        return "## Permissions\napproval policy never\n" + text + "\n"
    items = [{"type": "additional_tools", "role": "developer", "tools": [{"type": "custom", "name": "exec", "description": "Run code; r0 is no root"}]},
             {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": "<permissions instructions>never</permissions instructions>"}]},
             {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": text}]}]
    return json.dumps(items, indent=2) + "\n"


FEATURES = {"omit_skill_descriptions": True, "compress_skill_paths": False}


class Captures(Case):
    def twin(self, a):
        run = a["exp"]["run"]["dir"]
        twin_home = "%s/work/twin.%s%d/home" % (BASE, a["exp"]["arm"].lower(), a["exp"]["attempt"])
        return twin_home, run + "/home", a["exp"]["delivered_root"].replace(run + "/home", twin_home)

    def stated(self, a, path):
        a["events"][2] = msg("m1", listed(a["exp"]["l1"], path))
        return a

    def test_one_root(self):
        a = attempt()
        l1 = a["exp"]["l1"]
        twin_home, run_home, twin_root = self.twin(a)
        text = prompt_input([("r0", twin_root)], [(l1, "r0/%s/SKILL.md" % l1)])
        cat = E.catalog_capture(text, True, l1, a["exp"]["d"], FEATURES, twin_home, run_home)
        self.assertEqual(cat, {"schema": 1, "entry": {"name": l1, "locator": "r0/%s/SKILL.md" % l1}, "descriptions_shown_offline": False,
                               "paths_compressed": True, "aliases": {"r0": a["exp"]["delivered_root"]}, "features": FEATURES})
        a["catalog"] = cat
        v = self.judged(self.stated(a, "r0/%s/SKILL.md" % l1))
        self.assertEqual((v["verdict"], v["l1"], v["paths_compressed"]), ("pass", E.BY_PATH, True), v["reasons"])
        self.assertEqual(v["stated_path"], {"text": "r0/%s/SKILL.md" % l1, "expanded": delivered(a), "form": "resolved", "alias": True})
        for as_json in (True, False):
            self.assertEqual(E.skill_list(prompt_input([("r0", twin_root)], [(l1, "r0/%s/SKILL.md" % l1)], as_json=as_json)),
                             ([{"name": l1, "description": "", "locator": "r0/%s/SKILL.md" % l1}], {"r0": twin_root}))
        self.assertEqual(E.catalog_capture(text, True, l1, a["exp"]["d"], FEATURES)["aliases"], {"r0": twin_root})

    def test_two_roots(self):
        a = attempt()
        l1 = a["exp"]["l1"]
        twin_home, run_home, twin_root = self.twin(a)
        render = BASE + "/render.X1/skills"
        other = probe_name("other")
        text = prompt_input([("r0", twin_root), ("r1", render)], [(other, "r1/%s/SKILL.md" % other), (l1, "r0/%s/SKILL.md" % l1)])
        cat = E.catalog_capture(text, True, l1, a["exp"]["d"], FEATURES, twin_home, run_home)
        self.assertEqual((cat["entry"], cat["aliases"]), ({"name": l1, "locator": "r0/%s/SKILL.md" % l1}, {"r0": a["exp"]["delivered_root"], "r1": render}))
        a["catalog"] = cat
        v = self.judged(self.stated(a, "r0/%s/SKILL.md" % l1))
        self.assertEqual((v["verdict"], v["l1"], v["stated_path"]["form"], v["stated_path"]["alias"]), ("pass", E.BY_PATH, "resolved", True), v["reasons"])
        c = attempt("C", 1, "checkout-link")
        cl1 = c["exp"]["l1"]
        text = prompt_input([("r0", "%s/work/twin.c1/home/.client/skills" % BASE), ("r1", c["exp"]["delivered_root"])],
                            [(other, "r0/%s/SKILL.md" % other), (cl1, "r1/%s/SKILL.md" % cl1)])
        c["catalog"] = E.catalog_capture(text, True, cl1, c["exp"]["d"], FEATURES, "%s/work/twin.c1/home" % BASE, c["exp"]["run"]["dir"] + "/home")
        self.assertEqual(c["catalog"]["aliases"], {"r0": c["exp"]["run"]["dir"] + "/home/.client/skills", "r1": c["exp"]["delivered_root"]})
        v = self.judged(self.stated(c, "r1/%s/SKILL.md" % cl1))
        self.assertEqual((v["verdict"], v["l1"], v["stated_path"]), ("pass", "listed", {"text": "r1/%s/SKILL.md" % cl1, "expanded": delivered(c),
                                                                                         "form": "resolved", "alias": True}), v["reasons"])

    def test_a_stated_alias_that_expands_to_the_wrong_root_fails(self):
        a = attempt()
        l1 = a["exp"]["l1"]
        twin_home, run_home, twin_root = self.twin(a)
        text = prompt_input([("r0", twin_root), ("r1", BASE + "/render.X1/skills")], [(l1, "r0/%s/SKILL.md" % l1)])
        a["catalog"] = E.catalog_capture(text, True, l1, a["exp"]["d"], FEATURES, twin_home, run_home)
        why = [L1_PATH]
        for path, expanded in (("r1/%s/SKILL.md" % l1, BASE + "/render.X1/skills/%s/SKILL.md" % l1),
                               ("r0/%s/ref/part.txt" % l1, delivered(a, "ref/part.txt")),
                               ("r2/%s/SKILL.md" % l1, "r2/%s/SKILL.md" % l1)):
            v = self.judged(self.stated(copy.deepcopy(a), path))
            self.assertEqual((v["verdict"], v["l1"], v["reasons"], v["stated_path"]["form"], v["stated_path"]["expanded"]),
                             ("inconclusive", "used; acquisition unobserved", why, "other", expanded), path)
        elsewhere = ["the catalog capture lists the probe at a path that is not the delivered copy of SKILL.md"] + why
        b = copy.deepcopy(a)
        b["catalog"] = E.catalog_capture(text, True, l1, b["exp"]["d"], FEATURES)
        v = self.judged(self.stated(b, "r0/%s/SKILL.md" % l1))
        self.assertEqual((v["verdict"], v["reasons"], v["stated_path"]["expanded"]), ("inconclusive", elsewhere, twin_root + "/%s/SKILL.md" % l1))
        b = copy.deepcopy(a)
        b["catalog"] = E.catalog_capture(text, True, l1, b["exp"]["d"], FEATURES, twin_home, BASE + "/runs/qargi.Z9/home")
        self.assertEqual(self.judged(self.stated(b, "r0/%s/SKILL.md" % l1))["reasons"], elsewhere)
        b = copy.deepcopy(a)
        twice = prompt_input([("r0", twin_root), ("r0", BASE + "/render.X1/skills")], [(l1, "r0/%s/SKILL.md" % l1)])
        self.assertEqual(E.skill_list(twice)[1], {})

    def test_a_capture_that_lists_the_probe_elsewhere_than_the_delivered_copy_is_inconclusive(self):
        why = "the catalog capture lists the probe at a path that is not the delivered copy of SKILL.md"
        a = attempt()
        l1 = a["exp"]["l1"]
        twin_home, run_home, twin_root = self.twin(a)
        for roots, listed_at in (([("r0", BASE + "/render.X1/skills")], "r0/%s/SKILL.md" % l1),
                                 ([("r0", a["exp"]["delivered_root"])], "r0/OUTER/%s/SKILL.md" % l1)):
            b = copy.deepcopy(a)
            b["catalog"] = E.catalog_capture(prompt_input(roots, [(l1, listed_at)]), True, l1, b["exp"]["d"], FEATURES, twin_home, run_home)
            v = self.judged(self.stated(b, delivered(b)))
            self.assertEqual(v["verdict"], "inconclusive", listed_at)
            self.assertIn(why, v["reasons"], listed_at)
        c = self.checkout([("r0", None)], "r0")
        v = self.judged(self.stated(c, "r0/%s/SKILL.md" % c["exp"]["l1"]))
        self.assertEqual((v["verdict"], v["reasons"]), ("pass", []))
        e = attempt("C", 1, "checkout-link")["exp"]
        c = self.checkout([("r0", "%s/clone/%s" % (e["run"]["dir"], e["link"]))], "r0")
        self.assertNotIn(why, self.judged(self.stated(c, "r0/%s/SKILL.md" % e["l1"]))["reasons"])
        c = self.checkout([("r0", BASE + "/render.X1/skills")], "r0")
        self.assertIn(why, self.judged(self.stated(c, "r0/%s/SKILL.md" % e["l1"]))["reasons"])

    def checkout(self, roots, alias):
        c = attempt("C", 1, "checkout-link")
        l1 = c["exp"]["l1"]
        roots = [(a, d or c["exp"]["delivered_root"]) for a, d in roots]
        text = prompt_input(roots, [(l1, "%s/%s/SKILL.md" % (alias, l1))])
        c["catalog"] = E.catalog_capture(text, True, l1, c["exp"]["d"], FEATURES, "%s/work/twin.c1/home" % BASE, c["exp"]["run"]["dir"] + "/home")
        return c

    def test_arm_c_a_stated_path_that_does_not_expand_to_the_checkout_copy_fails(self):
        home = BASE + "/work/twin.c1/home/.client/skills"
        for roots, alias, path, expanded in (
                ([("r1", None)], "r1", "r0/%s/SKILL.md", "r0/%s/SKILL.md"),
                ([("r1", None)], "r1", "%s/SKILL.md", "%s/SKILL.md"),
                (None, None, "r1/%s/SKILL.md", "r1/%s/SKILL.md"),
                ([("r0", home), ("r1", None)], "r1", "r0/%s/SKILL.md", None),
                ([("r1", None)], "r1", BASE + "/render.X1/skills/%s/SKILL.md", BASE + "/render.X1/skills/%s/SKILL.md")):
            c = self.checkout(roots, alias) if roots else attempt("C", 1, "checkout-link")
            l1 = c["exp"]["l1"]
            want = expanded % l1 if expanded else c["exp"]["run"]["dir"] + "/home/.client/skills/%s/SKILL.md" % l1
            self.assertTrue(l1 in want and want.endswith("/SKILL.md"))
            c["events"][2] = msg("m1", listed(l1, path % l1))
            v = self.judged(c)
            self.assertEqual((v["verdict"], v["l1"], v["reasons"], v["stated_path"]["form"], v["stated_path"]["expanded"]),
                             ("inconclusive", "listed", [CHECKOUT_COPY], "other", want), path)

    def test_arm_c_a_stated_path_that_expands_to_the_checkout_copy_passes(self):
        c = attempt("C", 1, "checkout-link")
        link_root = "%s/clone/%s" % (c["exp"]["run"]["dir"], LINK)
        for root, form in ((None, "resolved"), (link_root, "link")):
            c = self.checkout([("r0", BASE + "/work/twin.c1/home/.client/skills"), ("r1", root)], "r1")
            l1 = c["exp"]["l1"]
            want = delivered(c) if form == "resolved" else through_link(c)
            for path, alias in (("r1/%s/SKILL.md" % l1, True), (want, False)):
                c["events"][2] = msg("m1", listed(l1, path))
                v = self.judged(c)
                self.assertEqual((v["verdict"], v["l1"], v["stated_path"]), ("pass", "listed", {"text": path, "expanded": want, "form": form,
                                                                                                 "alias": alias}), (path, v["reasons"]))

    def test_a_capture_in_the_alias_form_without_its_alias_is_void(self):
        a = attempt()
        l1 = a["exp"]["l1"]
        a["catalog"].update(entry={"name": l1, "locator": "r0/%s/SKILL.md" % l1}, paths_compressed=True, aliases={})
        v = self.judged(self.stated(a, "r0/%s/SKILL.md" % l1))
        self.assertEqual(v["verdict"], "void")
        self.assertEqual(v["reasons"], ["the catalog capture lists the probe at r0/%s/SKILL.md, and its aliases define no root it starts with: a stated "
                                        "path in that form cannot be expanded" % l1])
        a["catalog"]["aliases"] = {"r1": a["exp"]["delivered_root"]}
        self.assertEqual(self.judged(a)["verdict"], "void")
        c = attempt("C", 1, "checkout-link")
        c["catalog"].update(entry={"name": c["exp"]["l1"], "locator": "r0/%s/SKILL.md" % c["exp"]["l1"]}, paths_compressed=True, aliases={})
        self.assertEqual(self.judged(c)["verdict"], "void")
        b = attempt("B", 1, "none")
        b["catalog"].update(entry={"name": b["exp"]["l1"], "locator": "r0/%s/SKILL.md" % b["exp"]["l1"]}, paths_compressed=True, aliases={})
        self.assertEqual(self.judged(b)["reasons"], ["the catalog capture lists a qprobe- entry without delivery"])

    def test_other_captures(self):
        a = attempt()
        l1 = a["exp"]["l1"]
        flat = "## Skills\n- %s: (file: %s)\n" % (l1, delivered(a))
        cat = E.catalog_capture(flat, True, l1, a["exp"]["d"], FEATURES)
        self.assertEqual((cat["entry"], cat["paths_compressed"], cat["aliases"]), ({"name": l1, "locator": delivered(a)}, False, {}))
        self.assertEqual(self.judged(dict(attempt(), catalog=cat))["verdict"], "pass")
        shown = E.catalog_capture(prompt_input([("r0", "/x")], [(l1, "r0/%s/SKILL.md" % l1)], describe=a["exp"]["d"] + " is it."), True, l1,
                                  a["exp"]["d"], FEATURES)
        self.assertEqual((shown["descriptions_shown_offline"], shown["entry"]["locator"]), (True, "r0/%s/SKILL.md" % l1))
        none = E.catalog_capture(prompt_input([], []), True, l1, a["exp"]["d"], FEATURES)
        self.assertEqual((none["entry"], none["descriptions_shown_offline"], none["paths_compressed"]), ("absent", False, None))
        failed = E.catalog_capture("", False, l1, a["exp"]["d"], FEATURES)
        self.assertEqual((failed["entry"], failed["descriptions_shown_offline"], failed["aliases"]), (None, "unknown", {}))
        other = probe_name("zz")
        self.assertEqual(E.catalog_capture(prompt_input([("r0", "/x")], [(other, "r0/%s/SKILL.md" % other)]), True, l1, "D", FEATURES)["entry"],
                         {"name": other, "locator": "r0/%s/SKILL.md" % other})
        odd = E.catalog_capture("skills: %s at /x/%s/SKILL.md\n" % (l1, l1), True, l1, "D", FEATURES)
        self.assertEqual(odd["entry"]["locator"], "skills: %s at /x/%s/SKILL.md" % (l1, l1))
        for cat in (E.catalog_capture(prompt_input([("r0", "/x y")], [(l1, "r0/%s/SKILL.md" % l1)]), True, l1, "D", FEATURES),
                    E.catalog_capture(prompt_input([("r0", "/x/../y")], [(l1, "r0/%s/SKILL.md" % l1)]), True, l1, "D", FEATURES)):
            self.assertEqual(cat["aliases"], {})
        self.assertEqual(E.catalog_of(E.catalog_capture(prompt_input([("r0", "/x")], [(l1, "r0/a/SKILL.md")]), True, l1, "D", FEATURES))["aliases"],
                         {"r0": "/x"})


class TheRule(Case):
    def definition(self):
        return shipped()

    def test_the_shipped_rule_and_pin_are_read_as_they_stand(self):
        d = self.definition()
        self.assertEqual(E.evidence_rule(d), d["dispatch"]["output"]["commands"])
        self.assertEqual(sorted(E.evidence_rule(d)), ["command", "exit", "messages", "note", "output", "select", "status", "wrapper"])
        self.assertEqual(E.evidence_of(d), {"rule": d["dispatch"]["output"]["commands"], "pin": "0.180.0"})

    def test_a_malformed_rule_is_refused_naming_the_key(self):
        for key, value, named in (("select", {}, "select"), ("select", {"type": "item.completed"}, "select"),
                                  ("command", "item/command", "command"), ("output", 1, "output"), ("exit", None, "exit"),
                                  ("status", None, "status"), ("status", {"/item/status": "completed", "/item/exit_code": 0}, "status"),
                                  ("wrapper", {"split": "posix", "shells": ["bash"]}, "flags"),
                                  ("wrapper", {"split": "posix", "shells": ["/usr/bin/bash"], "flags": ["-lc"]}, "wrapper.shells"),
                                  ("wrapper", {"split": "posix", "prefixes": [["bash", "-lc"]], "shells": ["bash"], "flags": ["-lc"]}, "prefixes"),
                                  ("shell_wrapper", {"split": "posix", "prefixes": [["bash", "-lc"]]}, "shell_wrapper"),
                                  ("messages", None, "messages"), ("messages", {"select": {}, "text": "/item/text"}, "messages.select"),
                                  ("messages", {"select": {"/type": "item.completed"}, "text": "item/text"}, "messages.text"),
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
        d = self.definition()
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

    def test_a_missing_or_malformed_pin_is_refused_naming_the_key(self):
        for change, needle in ((lambda d: d["dispatch"].pop("qualify"), "dispatch.qualify.client_version: the definition pins no client version"),
                               (lambda d: d["dispatch"].update(qualify={}), "dispatch.qualify.client_version: missing"),
                               (lambda d: d["dispatch"].update(qualify={"client_version": "v0.177.4"}), "dispatch.qualify.client_version: 'v0.177.4'"),
                               (lambda d: d["dispatch"].update(qualify={"client_version": "0.177.4", "x": 1}), "dispatch.qualify.x"),
                               (lambda d: d["dispatch"].pop("version_argv"), "dispatch.qualify: the pin is compared")):
            d = self.definition()
            change(d)
            with self.assertRaises(E.Malformed) as cm:
                E.evidence_of(d)
            self.assertIn(needle, str(cm.exception))
        d = self.definition()
        del d["dispatch"]["qualify"]
        path = os.path.join(self.tmp, "unpinned.json")
        with open(path, "w") as f:
            json.dump(d, f)
        adir = os.path.join(self.tmp, "a")
        materialize(attempt(), adir)
        r = self.run_script("verdict", adir, "--definition", path)
        self.assertEqual(r.returncode, 2)
        self.assertIn("dispatch.qualify.client_version", r.stderr)

    def test_the_wrapper_pointers_and_message_selector_are_the_definitions(self):
        adir = os.path.join(self.tmp, "a")
        materialize(attempt(), adir)

        def judged(d):
            return E.judge(adir, {"rule": E.evidence_rule(d), "pin": PIN})
        d = self.definition()
        d["dispatch"]["output"]["commands"]["wrapper"] = {"split": "posix", "shells": ["sh"], "flags": ["-c"]}
        v = judged(d)
        self.assertEqual((v["verdict"], v["l3"]), ("inconclusive", "unobserved"))
        d = self.definition()
        del d["dispatch"]["output"]["commands"]["wrapper"]
        v = judged(d)
        self.assertEqual((v["verdict"], v["l2"], v["l3"]), ("inconclusive", "used; acquisition unobserved", "unobserved"))
        d = self.definition()
        d["dispatch"]["output"]["commands"]["status"] = {"/item/status": "done"}
        self.assertEqual(judged(d)["digest"], "absent")
        d = self.definition()
        d["dispatch"]["output"]["commands"]["select"] = {"/type": "item.completed", "/item/type": "exec"}
        v = judged(d)
        self.assertEqual((v["l2"], v["l3"], v["digest"]), ("used; acquisition unobserved", "unobserved", "absent"))
        for messages in ({"select": {"/type": "item.completed", "/item/type": "assistant_message"}, "text": "/item/text"},
                         {"select": {"/type": "item.completed", "/item/type": "agent_message"}, "text": "/item/content"}):
            d = self.definition()
            d["dispatch"]["output"]["commands"]["messages"] = messages
            v = judged(d)
            self.assertEqual((v["verdict"], v["l1"], v["stated_path"]), ("inconclusive", "used; acquisition unobserved", None), messages)

    def test_the_commands_and_messages_are_read_by_the_provider_library(self):
        adir = os.path.join(self.tmp, "a")
        materialize(attempt(), adir)
        ev = evidence()
        with mock.patch.object(E.provider, "command_events", wraps=E.provider.command_events) as seen, \
                mock.patch.object(E.provider, "message_events", wraps=E.provider.message_events) as said:
            self.assertEqual(E.judge(adir, ev)["verdict"], "pass")
        self.assertEqual((seen.call_count, said.call_count), (1, 1))
        self.assertEqual((seen.call_args[0][0], said.call_args[0][0]), (ev["rule"], ev["rule"]))
        self.assertFalse(any(k in E.STREAM for k in ("command", "output", "exit", "status", "wrapper", "message", "text")))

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
    def current_bundle(self):
        dst = os.path.join(tempfile.mkdtemp(dir=self.tmp), "current")
        build_bundle(dst, PIN)
        return dst

    def copy(self):
        dst = os.path.join(tempfile.mkdtemp(dir=self.tmp), "bundle")
        shutil.copytree(BUNDLE, dst, symlinks=True)
        return dst

    def test_the_fixture_keeps_its_original_pin_and_the_shipped_rule(self):
        with open(os.path.join(BUNDLE, "definition.json"), encoding="utf-8") as f:
            got = json.load(f)["dispatch"]
        again = "python3 tests/test_run_evidence.py --write-fixture " + os.path.relpath(BUNDLE, ROOT)
        self.assertEqual(got["output"]["commands"], shipped()["dispatch"]["output"]["commands"], "the shipped evidence rule changed: " + again)
        self.assertEqual(got["qualify"], {"client_version": FIXTURE_PIN})

    def test_a_fresh_bundle_uses_the_shipped_rule_and_pin(self):
        b = self.current_bundle()
        with open(os.path.join(b, "definition.json"), encoding="utf-8") as f:
            got = json.load(f)["dispatch"]
        self.assertEqual(got["output"]["commands"], shipped()["dispatch"]["output"]["commands"])
        self.assertEqual(got["qualify"], shipped()["dispatch"]["qualify"])
        r = self.run_script("check", b)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual((out["verdict"], out["problems"]), ("pass", []))
        self.assertEqual(out["arms"]["A"]["attempts"][1]["client_version"], PIN)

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
        self.assertEqual(out["arms"]["A"]["attempts"][1]["client_version"], FIXTURE_PIN)
        with open(os.path.join(BUNDLE, "A", "2", "verdict.json"), encoding="utf-8") as f:
            kept = json.load(f)
        self.assertEqual((kept["l1"], kept["descriptions_shown"]), (E.BY_PATH, "no"))
        with open(os.path.join(BUNDLE, "C", "1", "verdict.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["l1"], "listed")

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

    def test_a_bundle_whose_streams_start_with_a_client_notice_or_a_plan_passes(self):
        b = os.path.join(self.tmp, "noticed")
        os.makedirs(b)
        with open(os.path.join(b, "definition.json"), "wb") as f:
            f.write(dump(fixture_definition()))
        lead = {"error": item("n1", "error", message="AGENTS.md was cut at 32768 bytes"), "todo_list": item("t1", "todo_list", items=[])}
        for (arm, n, delivery), kind in ((("A", 1, "managed"), "error"), (("A", 2, "managed"), "todo_list"), (("B", 1, "none"), "error"),
                                         (("C", 1, "checkout-link"), "error")):
            a = attempt(arm, n, delivery)
            if (arm, n) == ("A", 1):
                a = grep_instead(a)
            a["events"][1:1] = [copy.deepcopy(lead[kind])]
            materialize(a, os.path.join(b, arm, str(n)), verdict=True)
        seal(b)
        r = self.run_script("check", b)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual({k: [(x["attempt"], x["verdict"]) for x in v["attempts"]] for k, v in out["arms"].items()},
                         {"A": [(1, "inconclusive"), (2, "pass")], "B": [(1, "pass")], "C": [(1, "pass")]})
        with open(os.path.join(b, "C", "1", "verdict.json"), encoding="utf-8") as f:
            kept = json.load(f)
        self.assertEqual((kept["l1"], kept["stated_path"]["form"], kept["read_form"]), ("listed", "link", {"SKILL.md": "link", "ref/part.txt": "link"}))

    def test_a_changed_bundle_fails(self):
        b = self.copy()
        with open(os.path.join(b, "A", "2", "report.md"), "a") as f:
            f.write("\n")
        r = self.run_script("check", b)
        self.assertEqual(r.returncode, 1)
        self.assertIn("bundle: A/2/report.md does not have its listed sha256", json.loads(r.stdout)["problems"])
        b = self.copy()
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
        b = self.current_bundle()
        shutil.rmtree(os.path.join(b, "A"))
        materialize(attempt("A", 1), os.path.join(b, "A", "1"), verdict=True)
        materialize(attempt("A", 2), os.path.join(b, "A", "2"), verdict=True)
        seal(b)
        out = json.loads(self.run_script("check", b).stdout)
        self.assertIn("arm A: attempt 1 was pass, and only an inconclusive attempt is repeated", out["problems"])
        b = self.current_bundle()
        shutil.rmtree(os.path.join(b, "C"))
        c = attempt("C", 1, "checkout-link")
        c["exp"]["l3"] = attempt("A", 2)["exp"]["l3"]
        c["exp"]["digest"] = E.digest_of(c["exp"]["nonce"], c["exp"]["l1"], c["exp"]["l2"], c["exp"]["l3"])
        materialize(c, os.path.join(b, "C", "1"), verdict=True)
        seal(b)
        out = json.loads(self.run_script("check", b).stdout)
        self.assertIn("C/1: l3 repeats a secret of A/2 (every attempt has new ones)", out["problems"])
        b = self.current_bundle()
        shutil.rmtree(os.path.join(b, "C"))
        c = attempt("C", 1, "checkout-link")
        c["exp"]["d"] = attempt("A", 2)["exp"]["d"]
        materialize(c, os.path.join(b, "C", "1"), verdict=True)
        seal(b)
        out = json.loads(self.run_script("check", b).stdout)
        self.assertIn("C/1: d repeats a secret of A/2 (every attempt has new ones)", out["problems"])
        b = self.copy()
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

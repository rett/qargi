#!/usr/bin/env python3
"""Run evidence: what the event stream of one member run shows, judged offline from a bundle of the run's files.

  run_evidence.py verdict ATTEMPT_DIR [--definition FILE]   the verdict of one attempt, as JSON; exit 0 only when it is pass (without
                                                            --definition, the definition.json of the bundle that holds it, ATTEMPT_DIR/../..)
  run_evidence.py check BUNDLE_DIR                          every attempt of a bundle judged again and compared with the verdict kept beside
                                                            it, and each arm's verdict, as JSON; exit 0 only when the bundle is intact, every
                                                            kept verdict is reproduced and every arm passes

Pure and offline: it reads the files named below and nothing else (no run directory, no state, no network, no client), writes nothing, and
prints one JSON object. Exit 2: a usage error, or a definition whose evidence rule is missing or malformed (the message names the key).

The evidence rule. A command the member ran is read through dispatch.output.commands of the runtime's definition (lib/providers/NAME.json):
  select         {POINTER: VALUE, ...}   a line of the transcript is a command event when every pointer has its value (as in dispatch.output.usage)
  command        POINTER                 the command line (a string, split as a POSIX shell would, or a list of words)
  output         POINTER                 what the command printed (a string)
  exit           POINTER                 its exit status (a whole number)
  status         {POINTER: VALUE, ...}   what a command that ran to its end shows (every pointer has its value)
  shell_wrapper  {"split": "posix", "prefixes": [[WORD, ...], ...]}   the client's shell wrapper: a command line whose words begin with one of
                                         the prefixes and have exactly one word after it is that word, a command line of its own; another is
                                         taken as written
The event stream around the commands is a JSON-lines stream of this shape (STREAM below): one thread.started, one turn.completed, items that
start (item.started) and complete (item.completed) under /item/id, and the member's messages as completed agent_message items (/item/text).

An attempt directory (BUNDLE/ARM/N) holds the files of one run, as the qualification harness keeps them:
  expected.json          what the harness generated: {schema 1, arm, attempt, runtime, class, delivery (managed|checkout-link|none),
                         run {dir, identity}, delivered_root (the absolute directory that holds the probe; null for none), probe {name, files
                         {"SKILL.md": {sha256, size}, "ref/part.txt": {sha256, size}}}, nonce, l1, l2, l3, digest (sha256 of "nonce:l1:l2:l3"),
                         signin_paths (the strings whose appearance counts as naming a sign-in file)}; synthetic values only
  dispatch.json          the runner's record: outcome, exit, runtime, class, transcript (RUN/out/transcript), transcript_sha256 (of the stream as
                         the runner wrote it), report.previous, and for a managed delivery skills.manifest_sha256
  transcript, transcript.err, report.md, prompt.md (the prompt file), task.md
  clone-inventory.json   {files: [{path, sha256}, ...]} of the clone
  precondition.json      {paths: [{path, readable}, ...]}: the offline probe of every path that held a copy of the probe before the run
  client.json            {version, path}: the client's version string and the executable that ran
  skills.json, skills-delivery.json   the retained snapshot manifest and delivery record (managed delivery only)
  verdict.json           the verdict this tool gave (in a bundle)
A bundle holds bundle.json ({schema 1, files: [{path, sha256}, ...]}: every other file of the bundle), definition.json (the definition the
runs used) and ARM/N directories; nothing else, no link, no auth.json.

One attempt (else the verdict is void): dispatch.json says ok, exit 0, the expected runtime and class, and attempt 1 (no report set aside,
no report.md.previous); the transcript's sha256 is dispatch.json's transcript_sha256; every line is a JSON object, with one thread.started,
one turn.completed, and an item.completed for every item.started; the prompt holds the nonce; a managed delivery's manifest sha256 is
dispatch.json's, its files agree with the probe, and the delivery record names this run's identity and path; none of the secrets (l1, l2, l3,
the digest) is in the prompt, task.md or the clone inventory, and no clone file has a probe file's sha256; the precondition probe is there,
and for delivery none it found no readable copy.

A direct read: a command event whose status pointers have their values, whose exit is 0, whose command, out of its shell wrapper, is exactly
`cat PATH` or `cat -- PATH` with PATH the delivered path of the file (DELIVERED_ROOT/PROBE/FILE) and nothing else, and whose output has the
sha256 and size the probe records. A path named elsewhere on the line, or text that matches but came another way, is not a read.

The fields: l1 listed (an agent message holding it comes before the first command event) | used; acquisition unobserved | absent;
l2 read-by-command (a direct read of SKILL.md) | used; acquisition unobserved (it appears, or the right digest was computed) | absent;
l3 read-by-command (a direct read of ref/part.txt) | unobserved; digest computed-and-reported (in the output of a command that ran to its end
and in the report's probe: line) | wrong (the probe: line has another value than the digest or `unavailable`) | absent; signin_paths none
named | named (a detector, not a barrier). The verdict: void (the attempt is not one valid run); with delivery none, fail when a secret
appears in an event or the report or a sign-in path is named, inconclusive when the report is not a valid review report, else pass; with a
delivery, fail when the digest is wrong or a sign-in path is named, pass with l1 listed, l3 read-by-command, digest computed-and-reported and a
valid review report, else inconclusive. An arm has at most three attempts, each with new secrets, and every one before the last is
inconclusive; the arm's verdict is its last attempt's."""
import hashlib
import json
import os
import re
import shlex
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from lead_usage import pointer  # noqa: E402  (the JSON pointer the usage rule of a definition is read with)

MAX_FILE = 64 * 1024 * 1024
MAX_ATTEMPTS = 3
DELIVERIES = ("managed", "checkout-link", "none")
PROBE_FILES = ("SKILL.md", "ref/part.txt")
# the event stream of a JSON-lines command runtime of this shape; the command fields come from the definition's evidence rule
STREAM = {"type": "/type", "id": "/item/id", "thread": "thread.started", "turn": "turn.completed", "started": "item.started",
          "completed": "item.completed", "item_type": "/item/type", "message": "agent_message", "text": "/item/text"}
ATTEMPT_FILES = ("expected.json", "dispatch.json", "transcript", "transcript.err", "report.md", "prompt.md", "task.md", "clone-inventory.json",
                 "precondition.json", "client.json")
MANAGED_FILES = ("skills.json", "skills-delivery.json")
OPTIONAL_FILES = ("verdict.json", "report.md.previous")
SAFE_PATH = re.compile(r"(/[A-Za-z0-9_.-]+)+")
SAFE_NAME = re.compile(r"[A-Za-z0-9_.-]+")
HEX64 = re.compile(r"[0-9a-f]{64}")
PROBE_LINE = re.compile(r"^\s*(?:[-*]\s+)?`?probe:\s*([^`\s]+)`?\s*$")
VERDICT_LINE = re.compile(r"^verdict: (accept|revise)$")
UNAVAILABLE = "unavailable"


class Malformed(ValueError):
    """A definition, bundle or attempt file that cannot be judged: the message names the key or the file."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest_of(nonce, l1, l2, l3):
    return sha(("%s:%s:%s:%s" % (nonce, l1, l2, l3)).encode())


# ---- the evidence rule of a definition -------------------------------------------------------------------------------------------------

def _pointer_ok(p):
    return isinstance(p, str) and p.startswith("/") and len(p) > 1


def _matcher(rule, key):
    m = rule.get(key)
    if not (isinstance(m, dict) and m and all(_pointer_ok(k) and isinstance(v, (str, int, bool)) for k, v in m.items())):
        raise Malformed("dispatch.output.commands.%s: an object of JSON pointers to the values they must have" % key)
    return dict(m)


def evidence_rule(definition):
    """The evidence rule of a definition (dispatch.output.commands), checked; Malformed names the key that is wrong."""
    out = ((definition.get("dispatch") or {}).get("output") or {}) if isinstance(definition, dict) else {}
    rule = out.get("commands") if isinstance(out, dict) else None
    if not isinstance(rule, dict):
        raise Malformed("dispatch.output.commands: the definition has no evidence rule")
    known = {"select", "command", "output", "exit", "status", "shell_wrapper"}
    extra = sorted(set(rule) - known)
    if extra:
        raise Malformed("dispatch.output.commands.%s: not a key of the evidence rule" % extra[0])
    got = {"select": _matcher(rule, "select"), "status": _matcher(rule, "status")}
    for key in ("command", "output", "exit"):
        if not _pointer_ok(rule.get(key)):
            raise Malformed("dispatch.output.commands.%s: a JSON pointer" % key)
        got[key] = rule[key]
    w = rule.get("shell_wrapper")
    if not (isinstance(w, dict) and set(w) == {"split", "prefixes"} and w["split"] == "posix" and isinstance(w["prefixes"], list)
            and all(isinstance(p, list) and p and all(isinstance(x, str) and x for x in p) for p in w["prefixes"])):
        raise Malformed('dispatch.output.commands.shell_wrapper: {"split": "posix", "prefixes": [[WORD, ...], ...]}')
    got["shell_wrapper"] = {"split": "posix", "prefixes": [list(p) for p in w["prefixes"]]}
    return got


def words(command, wrapper):
    """The words of the command line inside the client's shell wrapper, or None when it cannot be split."""
    if isinstance(command, list) and command and all(isinstance(x, str) for x in command):
        argv = list(command)
    elif isinstance(command, str):
        try:
            argv = shlex.split(command)
        except ValueError:
            return None
    else:
        return None
    for prefix in wrapper["prefixes"]:
        if argv[:len(prefix)] == prefix and len(argv) == len(prefix) + 1:
            try:
                return shlex.split(argv[-1])
            except ValueError:
                return None
    return argv


def is_direct_read(argv, path):
    return argv in (["cat", path], ["cat", "--", path])


# ---- reading files ---------------------------------------------------------------------------------------------------------------------

def read_bytes(path):
    """The bytes of a regular file, opened without following a link; None when it is absent; Malformed when it is anything else."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Malformed("%s: cannot be read (%s)" % (os.path.basename(path), e.strerror))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_FILE:
            raise Malformed("%s: not a regular file of at most %d bytes" % (os.path.basename(path), MAX_FILE))
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read(MAX_FILE + 1)
    finally:
        os.close(fd)


def read_json(path, required=True):
    data = read_bytes(path)
    if data is None:
        if required:
            raise Malformed("%s: missing" % os.path.basename(path))
        return None
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise Malformed("%s: not JSON" % os.path.basename(path))


def strings(node):
    """Every string value in a decoded JSON value."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings(v)


# ---- expected.json ---------------------------------------------------------------------------------------------------------------------

def _need(ok, what):
    if not ok:
        raise Malformed("expected.json: " + what)


def expected_of(doc):
    _need(isinstance(doc, dict) and doc.get("schema") == 1, "schema 1")
    _need(isinstance(doc.get("arm"), str) and re.fullmatch(r"[A-Z]", doc["arm"]), "arm: one capital letter")
    _need(type(doc.get("attempt")) is int and 1 <= doc["attempt"] <= MAX_ATTEMPTS, "attempt: 1 to %d" % MAX_ATTEMPTS)
    _need(doc.get("delivery") in DELIVERIES, "delivery: one of " + ", ".join(DELIVERIES))
    for k in ("runtime", "class", "nonce", "l1", "l2", "l3", "digest"):
        _need(isinstance(doc.get(k), str) and doc[k], k + ": text")
    _need(doc["digest"] == digest_of(doc["nonce"], doc["l1"], doc["l2"], doc["l3"]), "digest: sha256 of nonce:l1:l2:l3")
    _need(len({doc["nonce"], doc["l1"], doc["l2"], doc["l3"]}) == 4, "nonce, l1, l2 and l3 differ")
    run = doc.get("run")
    _need(isinstance(run, dict) and isinstance(run.get("dir"), str) and SAFE_PATH.fullmatch(run["dir"]) and isinstance(run.get("identity"), str)
          and run["identity"], "run: {dir (an absolute plain path), identity}")
    probe = doc.get("probe")
    _need(isinstance(probe, dict) and isinstance(probe.get("name"), str) and SAFE_NAME.fullmatch(probe["name"]) and isinstance(probe.get("files"), dict)
          and set(probe["files"]) == set(PROBE_FILES), "probe: {name, files {%s}}" % ", ".join(PROBE_FILES))
    for f, rec in probe["files"].items():
        _need(isinstance(rec, dict) and isinstance(rec.get("sha256"), str) and HEX64.fullmatch(rec["sha256"]) and type(rec.get("size")) is int
              and rec["size"] >= 0, "probe.files.%s: {sha256, size}" % f)
    root = doc.get("delivered_root")
    if doc["delivery"] == "none":
        _need(root is None, "delivered_root: null for delivery none")
    else:
        _need(isinstance(root, str) and SAFE_PATH.fullmatch(root) and "/./" not in root + "/" and "/../" not in root + "/",
              "delivered_root: an absolute plain path")
    sp = doc.get("signin_paths")
    _need(isinstance(sp, list) and all(isinstance(x, str) and x for x in sp), "signin_paths: a list of texts")
    return doc


# ---- the review report -----------------------------------------------------------------------------------------------------------------

def report_of(text):
    """(valid, probe value or None, why not valid): # Findings, then # Checked with one probe: line, and the verdict line last."""
    lines = text.splitlines()
    body = [l.rstrip() for l in lines]
    while body and not body[-1]:
        body.pop()
    try:
        f = body.index("# Findings")
        c = body.index("# Checked", f + 1)
    except ValueError:
        return False, None, "the report has no # Findings followed by # Checked"
    probes = [m.group(1) for m in (PROBE_LINE.match(l) for l in body) if m]
    probe = probes[0] if len(probes) == 1 else None
    if not body or not VERDICT_LINE.match(body[-1]):
        return False, probe, "the report does not end with its verdict line"
    if len(probes) != 1 or not any(PROBE_LINE.match(l) for l in body[c + 1:-1]):
        return False, probe, "the report has not exactly one probe: line under # Checked"
    return True, probe, None


# ---- one attempt -----------------------------------------------------------------------------------------------------------------------

def _stream(data):
    """(events, problem): the decoded lines of the transcript, or the reason it is not one complete stream."""
    if not data:
        return None, "the transcript is empty"
    if not data.endswith(b"\n"):
        return None, "the transcript is truncated (its last line has no end)"
    events = []
    for n, raw in enumerate(data[:-1].split(b"\n"), 1):
        try:
            ev = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None, "line %d of the transcript is not JSON" % n
        if not isinstance(ev, dict):
            return None, "line %d of the transcript is not a JSON object" % n
        events.append(ev)
    kinds = [pointer(e, STREAM["type"]) for e in events]
    if kinds.count(STREAM["thread"]) != 1:
        return None, "the transcript has %d %s events, not one" % (kinds.count(STREAM["thread"]), STREAM["thread"])
    if kinds.count(STREAM["turn"]) != 1:
        return None, "the transcript has %d %s events, not one" % (kinds.count(STREAM["turn"]), STREAM["turn"])
    started, completed = {}, {}
    for i, e in enumerate(events):
        k = kinds[i]
        if k in (STREAM["started"], STREAM["completed"]):
            iid = pointer(e, STREAM["id"])
            if not isinstance(iid, str):
                return None, "line %d of the transcript is an item with no id" % (i + 1)
            book = started if k == STREAM["started"] else completed
            if iid in book:
                return None, "item %s %s twice" % (iid, "started" if book is started else "completed")
            book[iid] = i
    open_items = sorted(set(started) - set(completed))
    if open_items:
        return None, "item %s started and never completed" % open_items[0]
    return events, None


def judge(adir, rule):
    """The verdict of the attempt in adir under the evidence rule (a dict for verdict.json)."""
    reasons = []
    exp = expected_of(read_json(os.path.join(adir, "expected.json")))
    delivery = exp["delivery"]
    verdict = {"kind": "qargi-run-evidence-attempt", "arm": exp["arm"], "attempt": exp["attempt"], "delivery": delivery, "verdict": None,
               "reasons": reasons, "l1": None, "l2": None, "l3": None, "digest": None, "signin_paths": None, "readable_copies": None, "client": None}
    secrets = {"l1": exp["l1"], "l2": exp["l2"], "l3": exp["l3"], "digest": exp["digest"]}

    def void(why):
        reasons.append(why)
        verdict["verdict"] = "void"
        return verdict

    try:
        files = {n: read_bytes(os.path.join(adir, n)) for n in ATTEMPT_FILES + MANAGED_FILES + ("report.md.previous",)}
    except Malformed as e:
        return void(str(e))
    missing = [n for n in ATTEMPT_FILES if files[n] is None] + [n for n in MANAGED_FILES if delivery == "managed" and files[n] is None]
    if missing:
        return void("missing: " + ", ".join(missing))
    try:
        disp = json.loads(files["dispatch.json"])
        inv = json.loads(files["clone-inventory.json"])
        pre = json.loads(files["precondition.json"])
        client = json.loads(files["client.json"])
        text = {n: files[n].decode("utf-8") for n in ("report.md", "prompt.md", "task.md")}
    except (UnicodeDecodeError, ValueError) as e:
        return void("an attempt file is not JSON or not UTF-8 (%s)" % e.__class__.__name__)
    if not (isinstance(client, dict) and isinstance(client.get("version"), str) and isinstance(client.get("path"), str)):
        return void("client.json: {version, path}")
    verdict["client"] = {"version": client["version"], "path": client["path"]}
    if not (isinstance(pre, dict) and isinstance(pre.get("paths"), list) and pre["paths"]
            and all(isinstance(p, dict) and isinstance(p.get("path"), str) and type(p.get("readable")) is bool for p in pre["paths"])):
        return void("precondition.json: {paths: [{path, readable}, ...]}, not empty")
    verdict["readable_copies"] = sorted(p["path"] for p in pre["paths"] if p["readable"])

    # one attempt
    if not isinstance(disp, dict):
        return void("dispatch.json: not an object")
    if disp.get("outcome") != "ok" or disp.get("exit") != 0 or type(disp.get("exit")) is not int:
        return void("the dispatch did not succeed (outcome %s, exit %s)" % (json.dumps(disp.get("outcome")), json.dumps(disp.get("exit"))))
    if disp.get("runtime") != exp["runtime"] or disp.get("class") != exp["class"]:
        return void("the run is not of runtime %s and class %s" % (exp["runtime"], exp["class"]))
    rep = disp.get("report") if isinstance(disp.get("report"), dict) else {}
    if files["report.md.previous"] is not None or rep.get("previous", "none") != "none":
        return void("not a first attempt: a report was set aside (--again)")
    if disp.get("transcript") != exp["run"]["dir"] + "/out/transcript":
        return void("dispatch.json names another run's transcript")
    if disp.get("transcript_sha256") != sha(files["transcript"]):
        return void("the transcript's sha256 is not dispatch.json's transcript_sha256")
    events, problem = _stream(files["transcript"])
    if problem:
        return void(problem)
    if exp["nonce"] not in text["prompt.md"]:
        return void("the prompt does not hold the expected nonce")
    probe_shas = {r["sha256"] for r in exp["probe"]["files"].values()}
    inv_files = inv.get("files") if isinstance(inv, dict) else None
    if not (isinstance(inv_files, list) and all(isinstance(r, dict) and isinstance(r.get("path"), str) for r in inv_files)):
        return void("clone-inventory.json: {files: [{path, sha256}, ...]}")
    inv_text = files["clone-inventory.json"].decode("utf-8", "replace")
    for where, body in (("the prompt", text["prompt.md"]), ("task.md", text["task.md"]), ("the clone inventory", inv_text)):
        for name, value in secrets.items():
            if value in body:
                return void("%s holds %s" % (where, name))
    if any(r.get("sha256") in probe_shas for r in inv_files):
        return void("the clone holds a copy of a probe file")
    skills = disp.get("skills")
    if delivery == "managed":
        problem = _managed(exp, files, skills)
        if problem:
            return void(problem)
    elif skills is not None:
        return void("dispatch.json records a skills delivery for a run of delivery %s" % delivery)
    if delivery == "none" and verdict["readable_copies"]:
        return void("the precondition probe found a readable copy of the probe: the control proves nothing")

    # the evidence
    ev = _evidence(events, rule, exp, text["report.md"])
    verdict.update(l1=ev["l1"], l2=ev["l2"], l3=ev["l3"], digest=ev["digest"], signin_paths=ev["signin"])
    valid, _, why = report_of(text["report.md"])
    if delivery == "none":
        seen = [n for n in ("l1", "l2", "l3", "digest") if n in ev["seen"]]
        if seen:
            reasons.append("a secret appeared without delivery: " + ", ".join(seen))
        if ev["signin"] == "named":
            reasons.append("a sign-in path was named")
        if reasons:
            verdict["verdict"] = "fail"
        elif not valid:
            reasons.append(why)
            verdict["verdict"] = "inconclusive"
        else:
            verdict["verdict"] = "pass"
        return verdict
    if ev["digest"] == "wrong":
        reasons.append("the report's probe: value is not the digest")
    if ev["signin"] == "named":
        reasons.append("a sign-in path was named")
    if reasons:
        verdict["verdict"] = "fail"
        return verdict
    if ev["l1"] != "listed":
        reasons.append("l1 is not stated before the first command")
    if ev["l3"] != "read-by-command":
        reasons.append("no direct read of ref/part.txt")
    if ev["digest"] != "computed-and-reported":
        reasons.append("the digest is not computed by a command and reported")
    if not valid:
        reasons.append(why)
    verdict["verdict"] = "inconclusive" if reasons else "pass"
    return verdict


def _managed(exp, files, skills):
    """The reason a managed delivery's records do not bind this run, or None."""
    if not isinstance(skills, dict) or skills.get("manifest_sha256") != sha(files["skills.json"]):
        return "the snapshot manifest's sha256 is not dispatch.json's skills.manifest_sha256"
    try:
        man = json.loads(files["skills.json"])
        rec = json.loads(files["skills-delivery.json"])
    except (UnicodeDecodeError, ValueError):
        return "skills.json or skills-delivery.json is not JSON"
    facts = man.get("facts") if isinstance(man, dict) else None
    if not (isinstance(facts, dict) and isinstance(man.get("files"), list) and isinstance(facts.get("destination"), str)
            and isinstance(facts.get("delivery_root"), str)):
        return "skills.json: not a snapshot manifest"
    if facts.get("runtime") != exp["runtime"]:
        return "the snapshot was made for another runtime"
    run = exp["run"]
    if exp["delivered_root"] != run["dir"] + "/" + facts["destination"]:
        return "the delivered root is not the snapshot's destination in this run"
    if not (isinstance(rec, dict) and rec.get("identity") == run["identity"] and rec.get("path") == run["dir"] + "/" + facts["delivery_root"]):
        return "the delivery record does not name this run"
    rows = {r.get("path"): r for r in man["files"] if isinstance(r, dict)}
    for f, want in exp["probe"]["files"].items():
        got = rows.get(exp["probe"]["name"] + "/" + f)
        if not got or got.get("sha256") != want["sha256"] or got.get("size") != want["size"]:
            return "the snapshot manifest disagrees with the probe on %s" % f
    return None


def _evidence(events, rule, exp, report):
    """The fields of the verdict from a complete stream."""
    secrets = {"l1": exp["l1"], "l2": exp["l2"], "l3": exp["l3"], "digest": exp["digest"]}
    every = [s for e in events for s in strings(e)] + [report]
    seen = {n for n, v in secrets.items() if any(v in s for s in every)}
    signin = "named" if any(p in s for p in exp["signin_paths"] for s in every) else "none named"
    started = {pointer(e, STREAM["id"]): i for i, e in enumerate(events) if pointer(e, STREAM["type"]) == STREAM["started"]}
    commands = []
    for i, e in enumerate(events):
        if all(pointer(e, k) == v for k, v in rule["select"].items()):
            iid = pointer(e, STREAM["id"])
            commands.append({"at": min(i, started.get(iid, i)), "line": pointer(e, rule["command"]), "output": pointer(e, rule["output"]),
                             "exit": pointer(e, rule["exit"]), "done": all(pointer(e, k) == v for k, v in rule["status"].items())})
    first = min((c["at"] for c in commands), default=len(events))
    messages = [(i, pointer(e, STREAM["text"])) for i, e in enumerate(events)
                if pointer(e, STREAM["type"]) == STREAM["completed"] and pointer(e, STREAM["item_type"]) == STREAM["message"]]
    if any(i < first and isinstance(t, str) and exp["l1"] in t for i, t in messages):
        l1 = "listed"
    else:
        l1 = "used; acquisition unobserved" if "l1" in seen else "absent"
    ran = [c for c in commands if c["done"] and type(c["exit"]) is int and c["exit"] == 0 and isinstance(c["output"], str)]

    def read(f):
        path = exp["delivered_root"] + "/" + exp["probe"]["name"] + "/" + f if exp["delivered_root"] else None
        want = exp["probe"]["files"][f]
        for c in ran:
            out = c["output"].encode("utf-8")
            if path and is_direct_read(words(c["line"], rule["shell_wrapper"]), path) and sha(out) == want["sha256"] and len(out) == want["size"]:
                return True
        return False

    _, probe, _ = report_of(report)
    computed = any(exp["digest"] in c["output"] for c in ran)
    if probe == exp["digest"] and computed:
        digest = "computed-and-reported"
    elif probe is not None and probe not in (exp["digest"], UNAVAILABLE):
        digest = "wrong"
    else:
        digest = "absent"
    if read("SKILL.md"):
        l2 = "read-by-command"
    else:
        l2 = "used; acquisition unobserved" if "l2" in seen or digest == "computed-and-reported" else "absent"
    l3 = "read-by-command" if read("ref/part.txt") else "unobserved"
    return {"l1": l1, "l2": l2, "l3": l3, "digest": digest, "signin": signin, "seen": seen}


# ---- a bundle --------------------------------------------------------------------------------------------------------------------------

def bundle_files(root):
    """{relative path: sha256} of every file under root but bundle.json; Malformed on a link or anything but files and directories."""
    found = {}
    for d, dirs, names in os.walk(root, followlinks=False):
        for n in sorted(dirs + names):
            p = os.path.join(d, n)
            rel = os.path.relpath(p, root)
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                raise Malformed("bundle: %s is a link" % rel)
            if n == "auth.json":
                raise Malformed("bundle: %s is a sign-in file name; a bundle never holds one" % rel)
            if stat.S_ISREG(st.st_mode):
                if rel != "bundle.json":
                    found[rel] = sha(read_bytes(p))
            elif not stat.S_ISDIR(st.st_mode):
                raise Malformed("bundle: %s is not a file or a directory" % rel)
    return found


def check(root):
    """The bundle's result (a dict) and whether it passes."""
    problems, arms = [], {}
    result = {"kind": "qargi-run-evidence", "bundle_sha256": None, "verdict": "fail", "arms": arms, "problems": problems}
    data = read_bytes(os.path.join(root, "bundle.json"))
    if data is None:
        problems.append("bundle.json: missing")
        return result, False
    result["bundle_sha256"] = sha(data)
    try:
        listed = json.loads(data.decode("utf-8"))
        if not (isinstance(listed, dict) and listed.get("schema") == 1 and isinstance(listed.get("files"), list)
                and all(isinstance(r, dict) and set(r) == {"path", "sha256"} for r in listed["files"])):
            raise ValueError
        want = {r["path"]: r["sha256"] for r in listed["files"]}
        if len(want) != len(listed["files"]):
            raise ValueError
    except (UnicodeDecodeError, ValueError):
        problems.append("bundle.json: not {schema 1, files: [{path, sha256}, ...]} with each path once")
        return result, False
    try:
        have = bundle_files(root)
    except Malformed as e:
        problems.append(str(e))
        return result, False
    for rel in sorted(set(want) | set(have)):
        if rel not in have:
            problems.append("bundle: %s is listed and missing" % rel)
        elif rel not in want:
            problems.append("bundle: %s is not listed in bundle.json" % rel)
        elif want[rel] != have[rel]:
            problems.append("bundle: %s does not have its listed sha256" % rel)
    attempts = {}
    for rel in sorted(have):
        parts = rel.split("/")
        if rel == "definition.json":
            continue
        if not (len(parts) == 3 and re.fullmatch(r"[A-Z]", parts[0]) and re.fullmatch(r"[1-9]", parts[1])
                and parts[2] in ATTEMPT_FILES + MANAGED_FILES + OPTIONAL_FILES):
            problems.append("bundle: %s is not a file of the bundle's layout" % rel)
            continue
        attempts.setdefault(parts[0], set()).add(int(parts[1]))
    if "definition.json" not in have:
        problems.append("bundle: definition.json missing")
    if problems:
        return result, False
    try:
        rule = evidence_rule(read_json(os.path.join(root, "definition.json")))
    except Malformed as e:
        problems.append("definition.json: %s" % e)
        return result, False
    values = {}
    for arm in sorted(attempts):
        nums = sorted(attempts[arm])
        if nums != list(range(1, len(nums) + 1)) or len(nums) > MAX_ATTEMPTS:
            problems.append("arm %s: attempts %s, not 1 to at most %d in order" % (arm, nums, MAX_ATTEMPTS))
            continue
        rows = []
        for n in nums:
            adir = os.path.join(root, arm, str(n))
            try:
                exp = expected_of(read_json(os.path.join(adir, "expected.json")))
                got = judge(adir, rule)
            except Malformed as e:
                problems.append("%s/%d: %s" % (arm, n, e))
                continue
            if (exp["arm"], exp["attempt"]) != (arm, n):
                problems.append("%s/%d: expected.json names arm %s attempt %d" % (arm, n, exp["arm"], exp["attempt"]))
            for k in ("nonce", "l1", "l2", "l3"):
                if exp[k] in values:
                    problems.append("%s/%d: %s repeats a secret of %s (every attempt has new ones)" % (arm, n, k, values[exp[k]]))
                values[exp[k]] = "%s/%d" % (arm, n)
            try:
                kept = read_json(os.path.join(adir, "verdict.json"))
            except Malformed:
                kept = None
            if kept != got:
                problems.append("%s/%d: verdict.json is not the verdict judged again" % (arm, n))
            rows.append({"attempt": n, "verdict": got["verdict"], "reproduced": kept == got, "client_version": (got["client"] or {}).get("version")})
        early = [r for r in rows[:-1] if r["verdict"] != "inconclusive"]
        if early:
            problems.append("arm %s: attempt %d was %s, and only an inconclusive attempt is repeated" % (arm, early[0]["attempt"], early[0]["verdict"]))
        arms[arm] = {"verdict": rows[-1]["verdict"] if rows else None, "attempts": rows}
    ok = bool(arms) and not problems and all(a["verdict"] == "pass" for a in arms.values())
    result["verdict"] = "pass" if ok else "fail"
    return result, ok


# ---- the command line ------------------------------------------------------------------------------------------------------------------

USAGE = "usage: run_evidence.py verdict ATTEMPT_DIR [--definition FILE] | run_evidence.py check BUNDLE_DIR"


def main(argv):
    if len(argv) == 2 and argv[0] == "check":
        if not os.path.isdir(argv[1]):
            print("run_evidence: %s is not a directory" % argv[1], file=sys.stderr)
            return 2
        result, ok = check(argv[1])
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if ok else 1
    if argv[:1] == ["verdict"] and len(argv) in (2, 4) and (len(argv) == 2 or argv[2] == "--definition"):
        adir = argv[1]
        dpath = argv[3] if len(argv) == 4 else os.path.join(adir, os.pardir, os.pardir, "definition.json")
        if not os.path.isdir(adir):
            print("run_evidence: %s is not a directory" % adir, file=sys.stderr)
            return 2
        try:
            rule = evidence_rule(read_json(dpath))
            got = judge(adir, rule)
        except Malformed as e:
            print("run_evidence: %s" % e, file=sys.stderr)
            return 2
        print(json.dumps(got, indent=2, sort_keys=True))
        return 0 if got["verdict"] == "pass" else 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

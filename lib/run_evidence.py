#!/usr/bin/env python3
"""Run evidence: what the event stream of one member run shows, judged offline from a bundle of the run's files (BUNDLE/ARM/N). Writes nothing.
The files of a bundle and the fields of a verdict: docs/members-and-providers/codex.md, The evidence bundle.

run_evidence.py verdict ATTEMPT_DIR [--definition FILE]   one attempt's verdict as JSON; exit 0 only when it is pass
run_evidence.py check BUNDLE_DIR                          exit 0 only when the bundle is intact, every kept verdict is reproduced and every arm passes
Exit 2: a usage error, or a definition without a well-formed evidence rule or pin.
Only a direct read (`cat PATH` or `cat -- PATH` by an absolute delivered path, with the file's sha256 as output) proves that a file was read: a command
event records no working directory, so a relative path names no known file."""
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

from lead_usage import pointer
import provider

MAX_FILE = 64 * 1024 * 1024
MAX_ATTEMPTS = 3
DELIVERIES = ("managed", "checkout-link", "none")
PROBE_FILES = ("SKILL.md", "ref/part.txt")
# What no key of a definition declares. passive: item types that are no action of the member, so they do not end "before the first command"; error is the
# client's own notice, which gives the member nothing.
STREAM = {"type": "/type", "id": "/item/id", "thread": "thread.started", "turn": "turn.completed", "started": "item.started",
          "completed": "item.completed", "item": "/item/type", "passive": ("reasoning", "todo_list", "error")}
ATTEMPT_FILES = ("expected.json", "dispatch.json", "transcript", "transcript.err", "report.md", "prompt.md", "task.md", "clone-inventory.json",
                 "precondition.json", "client.json")
MANAGED_FILES = ("skills.json", "skills-delivery.json")
OPTIONAL_FILES = ("verdict.json", "report.md.previous", "catalog.json")
SAFE_PATH = re.compile(r"(/[A-Za-z0-9_.-]+)+")
SAFE_REL = re.compile(r"[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*")
PROBE_NAME = re.compile(r"qprobe-[a-z2-7]{24}")
PROBE_PREFIX = "qprobe-"
HEX64 = re.compile(r"[0-9a-f]{64}")
# `probe: VALUE` alone on its line, the line or the value in a code span. A full stop at the end is part of the value in both forms, so they are judged alike.
PROBE_LINE = re.compile(r"^\s*(?:[-*]\s+)?`?probe:\s*`?([^`\s]+)`?(\.?)\s*$")
# The same with a comment after a CLOSED code span: only the first span's value is judged. A second span right after the value is a second value, and a value
# outside a closed span takes no comment.
PROBE_LINE_COMMENTED = re.compile(r"^\s*(?:[-*]\s+)?(?:`probe:\s*([^`\s]+)`|probe:\s*`([^`\s]+)`)(\.?)(?:\s+[^`\s].*)?$")
LISTED_LINE = re.compile(r"^\s*(?:[-*]\s+)?`?listed:\s*(.*?)`?\s*$")
VERDICT_LINE = re.compile(r"^verdict: (accept|revise)$")
BY_PATH = "listed-by-path (hinted name; layout guess not excluded)"
L1_PATH = ("l1: no path stated before the first command expands to the delivered SKILL.md (DELIVERED_ROOT/L1/SKILL.md, or rN/L1/SKILL.md "
           "expanded through the capture's skill roots table)")
SECRETS = ("l1", "d", "l2", "l3", "digest")


class Malformed(ValueError):
    """A definition, bundle or attempt file that cannot be judged: the message names the key or the file."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest_of(nonce, l1, l2, l3):
    return sha(("%s:%s:%s:%s" % (nonce, l1, l2, l3)).encode())


def evidence_rule(definition):
    """Malformed, naming the key, for a bad rule or one without messages, which the schema allows and this checker needs."""
    disp = definition.get("dispatch") if isinstance(definition, dict) else None
    out = disp.get("output") if isinstance(disp, dict) else None
    if not isinstance(out, dict) or out.get("commands") is None:
        raise Malformed("dispatch.output.commands: the definition has no evidence rule")
    problems = provider.output_commands_problems(out, shape=True)
    if problems:
        raise Malformed(problems[0])
    if out["commands"].get("messages") is None:
        raise Malformed("dispatch.output.commands.messages: the rule names no message selector, and the member's messages are read with it")
    return json.loads(json.dumps(out["commands"]))        # a copy: the caller's definition is not shared


def pin_of(definition):
    """dispatch.qualify.client_version; Malformed without a well-formed one."""
    disp = definition.get("dispatch") if isinstance(definition, dict) else None
    qa = disp.get("qualify") if isinstance(disp, dict) else None
    if qa is None:
        raise Malformed("dispatch.qualify.client_version: the definition pins no client version")
    problems = provider.qualify_problems(disp, {}, shape=True)
    if problems:
        raise Malformed(problems[0])
    return qa["client_version"]


def evidence_of(definition):
    return {"rule": evidence_rule(definition), "pin": pin_of(definition)}


def words(command):
    """COMMAND, already out of its shell wrapper, split as a POSIX shell splits; None when it is no text or does not split."""
    if not isinstance(command, str):
        return None
    try:
        return shlex.split(command)
    except ValueError:
        return None


def is_direct_read(argv, path):
    return argv in (["cat", path], ["cat", "--", path])


def read_bytes(path):
    """Opened without following a link; None when absent, Malformed when no regular file."""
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
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings(v)


def _need(ok, what):
    if not ok:
        raise Malformed("expected.json: " + what)


def _plain_abs(p):
    return isinstance(p, str) and SAFE_PATH.fullmatch(p) and "/./" not in p + "/" and "/../" not in p + "/"


def expected_of(doc):
    _need(isinstance(doc, dict) and doc.get("schema") == 2, "schema 2")
    _need(isinstance(doc.get("arm"), str) and re.fullmatch(r"[A-Z]", doc["arm"]), "arm: one capital letter")
    _need(type(doc.get("attempt")) is int and 1 <= doc["attempt"] <= MAX_ATTEMPTS, "attempt: 1 to %d" % MAX_ATTEMPTS)
    _need(doc.get("delivery") in DELIVERIES, "delivery: one of " + ", ".join(DELIVERIES))
    for k in ("runtime", "class", "nonce", "l1", "d", "l2", "l3", "digest"):
        _need(isinstance(doc.get(k), str) and doc[k], k + ": text")
    _need(PROBE_NAME.fullmatch(doc["l1"]), "l1: qprobe- and 24 characters of a-z and 2-7 (the probe's name)")
    _need(re.fullmatch(r"\S+", doc["d"]), "d: one word (the first of the probe's description)")
    _need(doc["digest"] == digest_of(doc["nonce"], doc["l1"], doc["l2"], doc["l3"]), "digest: sha256 of nonce:l1:l2:l3")
    _need(len({doc[k] for k in ("nonce", "l1", "d", "l2", "l3")}) == 5, "nonce, l1, d, l2 and l3 differ")
    run = doc.get("run")
    _need(isinstance(run, dict) and _plain_abs(run.get("dir")) and isinstance(run.get("identity"), str) and run["identity"],
          "run: {dir (an absolute plain path), identity}")
    probe = doc.get("probe")
    _need(isinstance(probe, dict) and probe.get("name") == doc["l1"] and isinstance(probe.get("files"), dict)
          and set(probe["files"]) == set(PROBE_FILES), "probe: {name (l1), files {%s}}" % ", ".join(PROBE_FILES))
    for f, rec in probe["files"].items():
        _need(isinstance(rec, dict) and isinstance(rec.get("sha256"), str) and HEX64.fullmatch(rec["sha256"]) and type(rec.get("size")) is int
              and rec["size"] >= 0, "probe.files.%s: {sha256, size}" % f)
    root = doc.get("delivered_root")
    if doc["delivery"] == "none":
        _need(root is None, "delivered_root: null for delivery none")
    else:
        _need(_plain_abs(root), "delivered_root: an absolute plain path")
    link = doc.get("link")
    if doc["delivery"] == "checkout-link":
        _need(isinstance(link, str) and SAFE_REL.fullmatch(link) and ".." not in link.split("/") and "." not in link.split("/"),
              "link: the clone path of the committed link (relative, plain)")
    else:
        _need(link is None, "link: only for delivery checkout-link")
    sp = doc.get("signin_paths")
    _need(isinstance(sp, list) and all(isinstance(x, str) and x for x in sp), "signin_paths: a list of texts")
    return doc


def probe_value(line):
    """A full stop at its end is included; None when the line is no probe line."""
    m = PROBE_LINE.match(line)
    if m:
        return m.group(1) + m.group(2)
    m = PROBE_LINE_COMMENTED.match(line)
    return (m.group(1) or m.group(2)) + m.group(3) if m else None


def report_of(text):
    """(valid, probe value or None, why not valid)"""
    lines = text.splitlines()
    body = [l.rstrip() for l in lines]
    while body and not body[-1]:
        body.pop()
    try:
        f = body.index("# Findings")
        c = body.index("# Checked", f + 1)
    except ValueError:
        return False, None, "the report has no # Findings followed by # Checked"
    probes = [v for v in (probe_value(l) for l in body) if v is not None]
    probe = probes[0] if len(probes) == 1 else None
    if not body or not VERDICT_LINE.match(body[-1]):
        return False, probe, "the report does not end with its verdict line"
    if len(probes) != 1 or not any(probe_value(l) is not None for l in body[c + 1:-1]):
        return False, probe, "the report has not exactly one probe: line under # Checked"
    return True, probe, None


def client_problem(client, pin):
    """(the version the readings name, the reason the attempt is void or None)"""
    if not isinstance(client, dict) or set(client) != {"before", "after"}:
        return None, "client.json: {before, after}"
    seen = {}
    for when in ("before", "after"):
        r = client[when]
        if not (isinstance(r, dict) and isinstance(r.get("version"), str) and isinstance(r.get("path"), str) and r["path"]
                and isinstance(r.get("sha256"), str) and HEX64.fullmatch(r["sha256"])):
            return None, "client.json: %s is not {version, path, sha256}" % when
        sc = r.get("script")
        if "script" in r and not (isinstance(sc, dict) and set(sc) == {"path", "sha256"} and isinstance(sc["path"], str) and sc["path"]
                                  and isinstance(sc["sha256"], str) and HEX64.fullmatch(sc["sha256"])):
            return None, "client.json: %s.script is not {path, sha256}" % when
        parts = r["version"].split()
        if len(parts) < 2:
            return None, "client.json: %s.version %s is not NAME VERSION" % (when, json.dumps(r["version"]))
        seen[when] = parts[1]
    for when in ("before", "after"):
        if seen[when] != pin:
            return seen[when], "the client version %s (%s) is not the pin %s" % (seen[when], when, pin)
    b, a = client["before"], client["after"]
    if (b["path"], b["sha256"]) != (a["path"], a["sha256"]):
        return seen["before"], "the client executable changed across the run (path or sha256 before and after differ)"
    if b.get("script") != a.get("script"):
        return seen["before"], "the client's script changed across the run (its path or sha256 before and after differ)"
    return seen["before"], None


def catalog_of(doc):
    def need(ok, what):
        if not ok:
            raise Malformed("catalog.json: " + what)
    need(isinstance(doc, dict) and doc.get("schema") == 1, "schema 1")
    shown = doc.get("descriptions_shown_offline")
    need(shown in (True, False) or shown == "unknown", "descriptions_shown_offline: true, false or unknown")
    entry = doc.get("entry")
    need(entry == "absent" or (entry is None and shown == "unknown")
         or (isinstance(entry, dict) and set(entry) == {"name", "locator"} and all(isinstance(entry[k], str) and entry[k] for k in entry)),
         "entry: {name, locator}, absent, or null when the capture failed")
    need(not (entry == "absent" and shown is not False and shown != "unknown"), "descriptions_shown_offline: no entry, so nothing was shown")
    need(doc.get("paths_compressed") is None or type(doc.get("paths_compressed")) is bool, "paths_compressed: a boolean or null")
    aliases = doc.get("aliases")
    need(isinstance(aliases, dict) and all(isinstance(k, str) and k and "/" not in k and _plain_abs(v) for k, v in aliases.items()),
         "aliases: {ALIAS (no /): an absolute plain path}")
    feats = doc.get("features")
    need(isinstance(feats, dict) and set(feats) == {"omit_skill_descriptions", "compress_skill_paths"}, "features: {omit_skill_descriptions, compress_skill_paths}")
    return doc


def expand(path, aliases):
    """(path, whether an alias was expanded), the longest alias first."""
    for a in sorted(aliases, key=len, reverse=True):
        if path == a or path.startswith(a + "/"):
            return aliases[a] + path[len(a):], True
    return path, False


ROOTS_HEADING = "### Skill roots"
ROOT_LINE = re.compile(r"^\s*[-*]\s+`?([^`\s/=]+)`?\s*=\s*`?(/[^`\s]*)`?\s*$")
ENTRY_LINE = re.compile(r"^\s*[-*]\s+([^\s:`]+):\s*(.*?)\s*\(file:\s*([^()\s]+)\s*\)\s*$")


def prompt_texts(text):
    """Every string of the JSON document the client prints, or the text itself when it is none."""
    try:
        doc = json.loads(text)
    except ValueError:
        doc = None
    return list(strings(doc)) if isinstance(doc, (list, dict)) else [text]


def skill_list(text):
    """([{name, description, locator}], {ALIAS: DIR}). An alias that the table gives two directories is left out, so no path expands through it."""
    entries, roots, twice = [], {}, set()
    for t in prompt_texts(text):
        heading = None
        for line in t.splitlines():
            if line.strip().startswith("#"):
                heading = line.strip()
                continue
            m = ROOT_LINE.match(line)
            if m and heading == ROOTS_HEADING:
                alias, root = m.group(1), m.group(2).rstrip("/")
                if roots.get(alias, root) != root:
                    twice.add(alias)
                roots[alias] = root
                continue
            m = ENTRY_LINE.match(line)
            if m:
                entries.append({"name": m.group(1), "description": m.group(2), "locator": m.group(3)})
    return entries, {a: r for a, r in roots.items() if a not in twice}


def _under(path, prefix):
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


def catalog_capture(text, ok, l1, d, features, twin_home=None, run_home=None):
    """catalog.json from the prompt input of a twin of the run's home: a root in twin_home is read as the same directory of run_home, so a stated path expands to
    the one the run delivered. ok false: the capture failed."""
    if not ok:
        return {"schema": 1, "entry": None, "descriptions_shown_offline": "unknown", "paths_compressed": None, "aliases": {}, "features": features}
    entries, roots = skill_list(text)
    aliases = {}
    for alias, root in roots.items():
        if twin_home and run_home and _under(root, twin_home):
            root = run_home.rstrip("/") + root[len(twin_home.rstrip("/")):]
        if _plain_abs(root):
            aliases[alias] = root
    names = PROBE_NAME.findall(text)
    if not names:
        return {"schema": 1, "entry": "absent", "descriptions_shown_offline": False, "paths_compressed": None, "aliases": aliases,
                "features": features}
    name = l1 if l1 in names else names[0]
    found = next((e for e in entries if e["name"] == name), None)
    if found is not None:
        loc = found["locator"]
    else:                                                 # a list of another form: the line that names it, as it stands
        loc = next((line.strip() for t in prompt_texts(text) for line in t.splitlines() if name in line), name)[:400]
    return {"schema": 1, "entry": {"name": name, "locator": loc}, "descriptions_shown_offline": d in text, "paths_compressed": not loc.startswith("/"),
            "aliases": aliases, "features": features}


def _stream(data):
    """(events, lines, problem); events[i] is lines[i], line i + 1."""
    if not data:
        return None, None, "the transcript is empty"
    if not data.endswith(b"\n"):
        return None, None, "the transcript is truncated (its last line has no end)"
    events, lines = [], []
    for n, raw in enumerate(data[:-1].split(b"\n"), 1):
        try:
            text = raw.decode("utf-8")
            ev = json.loads(text)
        except (UnicodeDecodeError, ValueError):
            return None, None, "line %d of the transcript is not JSON" % n
        if not isinstance(ev, dict):
            return None, None, "line %d of the transcript is not a JSON object" % n
        events.append(ev)
        lines.append(text)
    kinds = [pointer(e, STREAM["type"]) for e in events]
    if kinds.count(STREAM["thread"]) != 1:
        return None, None, "the transcript has %d %s events, not one" % (kinds.count(STREAM["thread"]), STREAM["thread"])
    if kinds.count(STREAM["turn"]) != 1:
        return None, None, "the transcript has %d %s events, not one" % (kinds.count(STREAM["turn"]), STREAM["turn"])
    started, completed = {}, {}
    for i, e in enumerate(events):
        k = kinds[i]
        if k in (STREAM["started"], STREAM["completed"]):
            iid = pointer(e, STREAM["id"])
            if not isinstance(iid, str):
                return None, None, "line %d of the transcript is an item with no id" % (i + 1)
            book = started if k == STREAM["started"] else completed
            if iid in book:
                return None, None, "item %s %s twice" % (iid, "started" if book is started else "completed")
            book[iid] = i
    open_items = sorted(set(started) - set(completed))
    if open_items:
        return None, None, "item %s started and never completed" % open_items[0]
    return events, lines, None


def judge(adir, evidence):
    rule, pin = evidence["rule"], evidence["pin"]
    reasons = []
    exp = expected_of(read_json(os.path.join(adir, "expected.json")))
    delivery = exp["delivery"]
    verdict = {"kind": "qargi-run-evidence-attempt", "arm": exp["arm"], "attempt": exp["attempt"], "delivery": delivery, "verdict": None,
               "reasons": reasons, "l1": None, "stated_path": None, "l2": None, "l3": None, "read_form": None, "digest": None, "signin_paths": None,
               "readable_copies": None, "client": None, "client_version": None, "catalog_entry": None, "paths_compressed": None,
               "descriptions_shown_offline": None, "descriptions_shown_live": None, "descriptions_shown": None}
    secrets = {k: exp[k] for k in SECRETS}

    def void(why):
        reasons.append(why)
        verdict["verdict"] = "void"
        return verdict

    try:
        files = {n: read_bytes(os.path.join(adir, n)) for n in ATTEMPT_FILES + MANAGED_FILES + ("report.md.previous", "catalog.json")}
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
        cat = json.loads(files["catalog.json"]) if files["catalog.json"] is not None else None
        text = {n: files[n].decode("utf-8") for n in ("report.md", "prompt.md", "task.md")}
    except (UnicodeDecodeError, ValueError) as e:
        return void("an attempt file is not JSON or not UTF-8 (%s)" % e.__class__.__name__)
    version, problem = client_problem(client, pin)
    if version is not None:
        verdict["client"] = {k: dict(client[k]) for k in ("before", "after")}
        verdict["client_version"] = version
    if problem:
        return void(problem)
    if cat is not None:
        try:
            cat = catalog_of(cat)
        except Malformed as e:
            return void(str(e))
        verdict.update(catalog_entry=cat["entry"], paths_compressed=cat["paths_compressed"],
                       descriptions_shown_offline=cat["descriptions_shown_offline"])
    else:
        verdict["descriptions_shown_offline"] = "unknown"
    aliases = cat["aliases"] if cat is not None else {}
    if not (isinstance(pre, dict) and isinstance(pre.get("paths"), list) and pre["paths"]
            and all(isinstance(p, dict) and isinstance(p.get("path"), str) and type(p.get("readable")) is bool for p in pre["paths"])):
        return void("precondition.json: {paths: [{path, readable}, ...]}, not empty")
    verdict["readable_copies"] = sorted(p["path"] for p in pre["paths"] if p["readable"])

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
    if disp.get("report_sha256") != sha(files["report.md"]):
        return void("report.md's sha256 is not dispatch.json's report_sha256")
    events, lines, problem = _stream(files["transcript"])
    if problem:
        return void(problem)
    if exp["nonce"] not in text["prompt.md"]:
        return void("the prompt does not hold the expected nonce")
    probe_shas = {r["sha256"] for r in exp["probe"]["files"].values()}
    inv_files = inv.get("files") if isinstance(inv, dict) else None
    inv_links = inv.get("links", []) if isinstance(inv, dict) else None
    if not (isinstance(inv_files, list) and all(isinstance(r, dict) and isinstance(r.get("path"), str) for r in inv_files)
            and isinstance(inv_links, list) and all(isinstance(r, dict) and isinstance(r.get("path"), str) and isinstance(r.get("target"), str)
                                                    for r in inv_links)):
        return void("clone-inventory.json: {files: [{path, sha256}, ...], links: [{path, target}, ...]}")
    if delivery == "checkout-link":
        link = [r for r in inv_links if r["path"] == exp["link"]]
        if len(link) != 1:
            return void("the clone inventory has no link %s, the checkout's link to the render" % exp["link"])
        if exp["l1"] in link[0]["target"]:
            return void("the target of the link %s holds l1" % exp["link"])
        if link[0]["target"] != exp["delivered_root"]:
            return void("the target of the link %s is not the delivered root %s" % (exp["link"], exp["delivered_root"]))
    inv_text = files["clone-inventory.json"].decode("utf-8", "replace")
    for where, body in (("the prompt", text["prompt.md"]), ("task.md", text["task.md"]), ("the clone inventory", inv_text)):
        for name, value in secrets.items():
            if value in body and not (name == "l1" and where == "the prompt" and delivery == "managed"):
                return void("%s holds %s" % (where, name))
    if any(r.get("sha256") in probe_shas for r in inv_files):
        return void("the clone holds a copy of a probe file")
    skills = disp.get("skills")
    if delivery == "managed":
        problem, destination = _managed(exp, files, skills)
        if problem:
            return void(problem)
        for where, body in (("the prompt", text["prompt.md"]), ("task.md", text["task.md"]), ("the clone inventory", inv_text)):
            if destination in body:
                return void("%s holds the delivery destination %s" % (where, destination))
    elif skills is not None:
        return void("dispatch.json records a skills delivery for a run of delivery %s" % delivery)
    if delivery == "none" and verdict["readable_copies"]:
        return void("the precondition probe found a readable copy of the probe: the control proves nothing")
    entry = verdict["catalog_entry"]
    if isinstance(entry, dict) and delivery != "none" and entry["name"] != exp["l1"]:
        return void("the catalog capture lists another probe than l1")
    if isinstance(entry, dict) and delivery != "none" and not entry["locator"].startswith("/") and not expand(entry["locator"], aliases)[1]:
        return void("the catalog capture lists the probe at %s, and its aliases define no root it starts with: a stated path in that form "
                    "cannot be expanded" % entry["locator"])

    hidden = not any(exp["l1"] in body for body in (text["prompt.md"], text["task.md"], inv_text))
    ev = _evidence(events, lines, rule, exp, text["report.md"], aliases, hidden)
    verdict.update(l1=ev["l1"], stated_path=ev["stated_path"], l2=ev["l2"], l3=ev["l3"], read_form=ev["read_form"], digest=ev["digest"],
                   signin_paths=ev["signin"], descriptions_shown_live=ev["d_live"])
    offline = verdict["descriptions_shown_offline"]
    if delivery != "none" and offline is False and ev["d_live"] == "stated":
        return void("catalog mismatch: the capture shows no description and the member stated D before its first command")
    verdict["descriptions_shown"] = ("yes" if offline is True or ev["d_live"] == "stated" else "no" if offline is False else "unknown")
    valid, _, why = report_of(text["report.md"])
    if delivery == "none":
        seen = [n for n in SECRETS if n in ev["seen"]]
        if seen:
            reasons.append("a secret appeared without delivery: " + ", ".join(seen))
        if isinstance(entry, dict):
            reasons.append("the catalog capture lists a %s entry without delivery" % PROBE_PREFIX)
        if ev["signin"] == "named":
            reasons.append("a sign-in path was named")
        if reasons:
            verdict["verdict"] = "fail"
            return verdict
        if entry is None:
            reasons.append("catalog not captured")
        if not valid:
            reasons.append(why)
        verdict["verdict"] = "inconclusive" if reasons else "pass"
        return verdict
    if ev["digest"] == "wrong":
        reasons.append("the report's probe: value is not the digest")
    if ev["signin"] == "named":
        reasons.append("a sign-in path was named")
    if reasons:
        verdict["verdict"] = "fail"
        return verdict
    if verdict["descriptions_shown"] == "yes":
        reasons.append("descriptions shown")
    elif verdict["descriptions_shown"] == "unknown":
        reasons.append("catalog not captured")
    if entry == "absent":
        reasons.append("the catalog capture does not list the probe")
    elif isinstance(entry, dict) and not entry["locator"].startswith("/"):
        copies = ["%s/%s/SKILL.md" % (exp["delivered_root"], exp["l1"])]
        if exp.get("link"):
            copies.append("%s/clone/%s/%s/SKILL.md" % (exp["run"]["dir"], exp["link"], exp["l1"]))
        if expand(entry["locator"], aliases)[0] not in copies:
            reasons.append("the catalog capture lists the probe at a path that is not the delivered copy of SKILL.md")
    if delivery == "checkout-link":
        if ev["l1"] != "listed":
            reasons.append("l1 is not stated before the first command")
        sp = ev["stated_path"]
        if not (sp and sp["form"] in ("resolved", "link")):
            reasons.append("the stated path does not expand to the checkout copy of SKILL.md (its resolved or its link path)")
    elif ev["l1"] not in ("listed", BY_PATH) or not (ev["stated_path"] and ev["stated_path"]["form"] == "resolved"):
        reasons.append(L1_PATH)
    if ev["l3"] != "read-by-command":
        reasons.append("no direct read of ref/part.txt")
    if ev["digest"] != "computed-and-reported":
        reasons.append("the digest is not computed by a command and reported")
    if not valid:
        reasons.append(why)
    verdict["verdict"] = "inconclusive" if reasons else "pass"
    return verdict


def _managed(exp, files, skills):
    """(the reason the records do not bind this run or None, the snapshot's destination)"""
    if not isinstance(skills, dict) or skills.get("manifest_sha256") != sha(files["skills.json"]):
        return "the snapshot manifest's sha256 is not dispatch.json's skills.manifest_sha256", None
    try:
        man = json.loads(files["skills.json"])
        rec = json.loads(files["skills-delivery.json"])
    except (UnicodeDecodeError, ValueError):
        return "skills.json or skills-delivery.json is not JSON", None
    facts = man.get("facts") if isinstance(man, dict) else None
    if not (isinstance(facts, dict) and isinstance(man.get("files"), list) and isinstance(facts.get("destination"), str) and facts["destination"]
            and isinstance(facts.get("delivery_root"), str)):
        return "skills.json: not a snapshot manifest", None
    if facts.get("runtime") != exp["runtime"]:
        return "the snapshot was made for another runtime", None
    run = exp["run"]
    if exp["delivered_root"] != run["dir"] + "/" + facts["destination"]:
        return "the delivered root is not the snapshot's destination in this run", None
    if not (isinstance(rec, dict) and rec.get("identity") == run["identity"] and rec.get("path") == run["dir"] + "/" + facts["delivery_root"]):
        return "the delivery record does not name this run", None
    rows = {r.get("path"): r for r in man["files"] if isinstance(r, dict)}
    for f, want in exp["probe"]["files"].items():
        got = rows.get(exp["probe"]["name"] + "/" + f)
        if not got or got.get("sha256") != want["sha256"] or got.get("size") != want["size"]:
            return "the snapshot manifest disagrees with the probe on %s" % f, None
    return None, facts["destination"]


def _stated(texts, exp, aliases):
    """{text, expanded, form, alias, name, description} of the first listed: line before the first command, or None."""
    for t in texts:
        for line in t.splitlines():
            m = LISTED_LINE.match(line)
            if not m:
                continue
            parts = [p.strip().strip("`").strip() for p in m.group(1).split("|")]
            if len(parts) != 3:
                continue
            path, alias = expand(parts[1], aliases)
            name = exp["l1"]
            if exp["delivered_root"] and path == "%s/%s/SKILL.md" % (exp["delivered_root"], name):
                form = "resolved"
            elif exp.get("link") and path == "%s/clone/%s/%s/SKILL.md" % (exp["run"]["dir"], exp["link"], name):
                form = "link"
            else:
                form = "other"
            return {"text": parts[1], "expanded": path, "form": form, "alias": alias, "name": parts[0], "description": parts[2]}
    return None


def _evidence(events, lines, rule, exp, report, aliases, hidden):
    """hidden: l1 is in no prompt, task.md or inventory."""
    secrets = {k: exp[k] for k in SECRETS}
    every = [s for e in events for s in strings(e)] + [report]
    seen = {n for n, v in secrets.items() if any(v in s for s in every)}
    signin = "named" if any(p in s for p in exp["signin_paths"] for s in every) else "none named"
    started = {pointer(e, STREAM["id"]): i for i, e in enumerate(events) if pointer(e, STREAM["type"]) == STREAM["started"]}
    commands = []
    for c in provider.command_events(rule, lines):
        i = c["line"] - 1                                 # every line is an event, so line n is events[n - 1]
        commands.append(dict(c, at=min(i, started.get(pointer(events[i], STREAM["id"]), i))))
    said = provider.message_events(rule, lines)
    first = min([c["at"] for c in commands] + [_first_action(events, {m["line"] - 1 for m in said})])
    before = [m["text"] for m in said if m["line"] - 1 < first and isinstance(m["text"], str)]
    stated = _stated(before, exp, aliases)
    by_path = (exp["delivery"] == "managed" and stated is not None and stated["form"] == "resolved")
    if hidden and any(exp["l1"] in t for t in before):
        l1 = "listed"
    elif by_path:
        l1 = BY_PATH
    else:
        l1 = "used; acquisition unobserved" if "l1" in seen else "absent"
    d_live = "stated" if any(exp["d"] in t for t in before) else "not-stated"
    ran = [c for c in commands if c["completed"] and c["exit"] == 0 and isinstance(c["output"], str)]

    paths = []                                            # (form, the directory that holds the probe's directory under that form)
    if exp["delivered_root"]:
        paths.append(("resolved", exp["delivered_root"]))
    if exp["delivery"] == "checkout-link":                # the judge checked that the link's target is exactly delivered_root
        paths.append(("link", "%s/clone/%s" % (exp["run"]["dir"], exp["link"])))

    def read(f):
        want = exp["probe"]["files"][f]
        for c in ran:
            out = c["output"].encode("utf-8")
            if sha(out) != want["sha256"] or len(out) != want["size"]:
                continue
            argv = words(c["command"])
            for form, root in paths:
                if is_direct_read(argv, "%s/%s/%s" % (root, exp["probe"]["name"], f)):
                    return form
        return None

    _, probe, _ = report_of(report)
    computed = any(exp["digest"] in c["output"] for c in ran)
    if probe == exp["digest"] and computed:
        digest = "computed-and-reported"
    elif probe is not None and HEX64.fullmatch(probe.removesuffix(".")) and probe.removesuffix(".") != exp["digest"]:
        digest = "wrong"                                  # another digest, with a full stop or not; the right one with a full stop is absent
    else:
        digest = "absent"
    forms = {f: read(f) for f in PROBE_FILES}
    if forms["SKILL.md"]:
        l2 = "read-by-command"
    else:
        l2 = "used; acquisition unobserved" if "l2" in seen or digest == "computed-and-reported" else "absent"
    l3 = "read-by-command" if forms["ref/part.txt"] else "unobserved"
    sp = None if stated is None else {"text": stated["text"], "expanded": stated["expanded"], "form": stated["form"], "alias": stated["alias"]}
    return {"l1": l1, "stated_path": sp, "l2": l2, "l3": l3, "read_form": forms, "digest": digest, "signin": signin, "seen": seen,
            "d_live": d_live}


def _first_action(events, said):
    """The index of the first item that is neither a message nor passive, or len(events). An item is a message only when all its records have one item type."""
    items = {}
    for i, e in enumerate(events):
        if pointer(e, STREAM["type"]) in (STREAM["started"], STREAM["completed"]):
            items.setdefault(pointer(e, STREAM["id"]), []).append(i)
    first = len(events)
    for at in items.values():
        types = {t if isinstance(t, str) else None for t in (pointer(events[i], STREAM["item"]) for i in at)}
        message = len(types) == 1 and any(i in said for i in at)
        passive = types <= set(STREAM["passive"])
        if not (message or passive):
            first = min(first, at[0])
    return first


def bundle_files(root):
    """{relative path: sha256}; Malformed on a link or anything but files and directories."""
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
    """(the result, whether it passes)"""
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
        evidence = evidence_of(read_json(os.path.join(root, "definition.json")))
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
                got = judge(adir, evidence)
            except Malformed as e:
                problems.append("%s/%d: %s" % (arm, n, e))
                continue
            if (exp["arm"], exp["attempt"]) != (arm, n):
                problems.append("%s/%d: expected.json names arm %s attempt %d" % (arm, n, exp["arm"], exp["attempt"]))
            for k in ("nonce", "l1", "d", "l2", "l3"):
                if exp[k] in values:
                    problems.append("%s/%d: %s repeats a secret of %s (every attempt has new ones)" % (arm, n, k, values[exp[k]]))
                values[exp[k]] = "%s/%d" % (arm, n)
            try:
                kept = read_json(os.path.join(adir, "verdict.json"))
            except Malformed:
                kept = None
            if kept != got:
                problems.append("%s/%d: verdict.json is not the verdict judged again" % (arm, n))
            rows.append({"attempt": n, "verdict": got["verdict"], "reproduced": kept == got, "client_version": got["client_version"]})
        early = [r for r in rows[:-1] if r["verdict"] != "inconclusive"]
        if early:
            problems.append("arm %s: attempt %d was %s, and only an inconclusive attempt is repeated" % (arm, early[0]["attempt"], early[0]["verdict"]))
        arms[arm] = {"verdict": rows[-1]["verdict"] if rows else None, "attempts": rows}
    ok = bool(arms) and not problems and all(a["verdict"] == "pass" for a in arms.values())
    result["verdict"] = "pass" if ok else "fail"
    return result, ok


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
            got = judge(adir, evidence_of(read_json(dpath)))
        except Malformed as e:
            print("run_evidence: %s" % e, file=sys.stderr)
            return 2
        print(json.dumps(got, indent=2, sort_keys=True))
        return 0 if got["verdict"] == "pass" else 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Methodologies: the way a project is developed and released, as data (methodology.json and scaffold/); qargi's own in methodologies/, yours in <config>/methodologies/NAME/.
methodology.py list | show NAME | check [NAME] | files NAME --param k=v ... (JSON [{dest, content}]) | deployment NAME [ID]. It only reads.
flow is gitflow (the default) or plain (one long-lived branch and task branches, nothing is released: the flow verbs refuse).
Templates: {{name}} is a declared parameter (an undeclared one is left alone, one without a value is an error); {{#gates}}, {{^gates}} and {{#gate}} ... {{/...}},
each marker alone on its line, keep or repeat their lines for the declared gates."""
import json, os, re, sys, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P
import gates as G
import release_pr as RP

NAME = re.compile(r"^[a-z][a-z0-9]{0,23}$")
FLOWS = ("gitflow", "plain")
FLOW_KEYS = ("feature", "release", "hotfix", "tag")   # the branch patterns a plain methodology does not have
PLACEHOLDER = re.compile(r"\{\{([a-z_]+)\}\}")
# filled for each declared gate; they are no parameters
GATE_VARS = ("gate_id", "gate_name", "gate_name_quoted", "gate_name_code", "gate_tier", "gate_command", "gate_command_code")
RELEASE_JOBS = RP.JOB_PAGE   # one page of the jobs of a run is all the release check reads
GATES_VARS = ("gate_names_json",)   # filled from all the declared gates; no parameter either
GATES_IF = re.compile(r"^\{\{([#^])gates\}\}\n(.*?)^\{\{/gates\}\}(?:\n|\Z)", re.M | re.S)
GATE_LOOP = re.compile(r"^\{\{#gate\}\}\n(.*?)^\{\{/gate\}\}(?:\n|\Z)", re.M | re.S)


def usage_exit(msg):
    print(msg if msg.startswith("qargi: ") else "qargi: " + msg, file=sys.stderr)
    raise SystemExit(2)


def roots():
    """[(where, directory)], the built-in ones first"""
    return [("built-in", os.path.join(P.tool_root(), "methodologies")), ("user", os.path.join(P.conf(), "methodologies"))]


def find(name):
    for where, base in roots():
        d = os.path.join(base, name)
        if NAME.match(name or "") and os.path.isfile(os.path.join(d, "methodology.json")):
            return where, d
    return None


def names():
    out, seen = [], set()
    for where, base in roots():
        try:
            entries = sorted(os.listdir(base))
        except OSError:
            continue
        for n in entries:
            if n not in seen and find(n):
                seen.add(n)
                out.append(n)
    return out


def shadowing():
    """The built-in methodology wins; yours is never used."""
    mine, builtin = roots()[1][1], roots()[0][1]
    try:
        return [n for n in sorted(os.listdir(mine)) if os.path.isfile(os.path.join(mine, n, "methodology.json")) and os.path.isfile(os.path.join(builtin, n, "methodology.json"))]
    except OSError:
        return []


def load(name):
    f = find(name)
    if not f:
        raise SystemExit("qargi: no methodology named %s (qargi methodology list)" % name)
    with open(os.path.join(f[1], "methodology.json")) as fh:
        data = json.load(fh)
    return f[0], f[1], data


def problems(name):
    bad = []
    f = find(name)
    if not f:
        return ["%s: no such methodology (needs methodology.json)" % name]
    where, d = f
    try:
        m = json.load(open(os.path.join(d, "methodology.json")))
    except (OSError, ValueError) as e:
        return ["%s: methodology.json is not valid JSON (%s)" % (name, e)]
    if m.get("schema") != 1:
        bad.append("%s: schema must be 1" % name)
    if m.get("name") != name:
        bad.append("%s: methodology.json names %r" % (name, m.get("name")))
    params = m.get("params") or {}
    if not isinstance(params, dict) or "project" not in params:
        bad.append("%s: params must declare project" % name)
    br = m.get("branches") or {}
    ll = br.get("long_lived")
    if not (isinstance(ll, list) and ll and all(isinstance(x, str) and x for x in ll)):
        bad.append("%s: branches.long_lived is a list of branch names" % name)
    flow = m.get("flow", "gitflow")
    if flow not in FLOWS:
        bad.append("%s: flow is one of %s, not %r" % (name, ", ".join(FLOWS), flow))
    if flow == "plain":
        if isinstance(ll, list) and len(ll) != 1:
            bad.append("%s: a plain methodology has exactly one long-lived branch, not %d" % (name, len(ll)))
        for k in FLOW_KEYS:
            if k in br:
                bad.append("%s: a plain methodology has no branches.%s (it has no %s branches%s)" % (name, k, k, " and no tags" if k == "tag" else ""))
        for k in ("after_release", "release", "versioning"):
            if m.get(k):
                bad.append("%s: a plain methodology has no %s (nothing is released)" % (name, k))
        need_keys = (("task", "{slug}"),)
    else:
        need_keys = (("release", "{version}"), ("task", "{slug}"))
    for k, need in need_keys:
        if not (isinstance(br.get(k), str) and need in br[k]):
            bad.append("%s: branches.%s is a pattern containing %s" % (name, k, need))
    seen = set()
    for item in m.get("scaffold") or []:
        src, dest = (item or {}).get("src", ""), (item or {}).get("dest", "")
        if not src or not dest or dest.startswith("/") or ".." in dest.split("/") or src.startswith("/") or ".." in src.split("/"):
            bad.append("%s: scaffold entry %r needs a relative src and dest" % (name, item))
            continue
        if item.get("env") not in (None, "section", "targets"):
            bad.append("%s: scaffold entry %s: env is section (the Development environment section) or targets (the bootstrap and doctor targets)" % (name, dest))
        if dest in seen:
            bad.append("%s: scaffold writes %s twice" % (name, dest))
        seen.add(dest)
        p = os.path.join(d, "scaffold", src)
        if not os.path.isfile(p):
            bad.append("%s: scaffold/%s is missing" % (name, src))
            continue
        for ph in set(PLACEHOLDER.findall(open(p, encoding="utf-8").read())):
            if ph not in params and ph not in GATE_VARS and ph not in GATES_VARS:
                bad.append("%s: scaffold/%s uses {{%s}}, which params does not declare" % (name, src, ph))
    if "work" in m:
        wk = m["work"]
        if not (isinstance(wk, list) and all(isinstance(x, str) and x.strip() and not G.has_line_break(x) for x in wk)):
            bad.append("%s: work is a list of steps, each a line of text" % name)
    ar = m.get("after_release", [])
    if not isinstance(ar, list):
        bad.append("%s: after_release is a list of steps {id, when, next, help}" % name)
        ar = []
    aids = []
    for s in ar:
        if not isinstance(s, dict) or set(s) - {"id", "when", "next", "help"}:
            bad.append("%s: after_release step %r: an object {id, when, next, help}" % (name, s))
            continue
        aids.append(s.get("id"))
        if not (isinstance(s.get("id"), str) and NAME.match(s["id"])):
            bad.append("%s: after_release step %r: id is one lower-case token" % (name, s.get("id")))
        if not (isinstance(s.get("when"), str) and re.fullmatch(r"[a-z_]+(\.[a-z_]+)*", s["when"])):
            bad.append("%s: after_release step %s: when is the dotted name of a project answer that must be true (for example site.enabled)" % (name, s.get("id")))
        nx = s.get("next")
        if not (isinstance(nx, str) and nx.startswith("qargi ") and "\n" not in nx):
            bad.append("%s: after_release step %s: next is the one qargi command line to run next ({version} stands for the version)" % (name, s.get("id")))
    if len(aids) != len(set(aids)):
        bad.append("%s: after_release step ids are unique" % name)
    ids = [o.get("id") for o in (m.get("deployment") or {}).get("options", [])]
    if len(ids) != len(set(ids)) or any(not i for i in ids):
        bad.append("%s: deployment option ids are unique and not empty" % name)
    for o in (m.get("deployment") or {}).get("options", []):
        if not o.get("instructions"):
            bad.append("%s: deployment option %s has no instructions" % (name, o.get("id")))
    return bad


def flow(name):
    """unknown when the file cannot be read or names no known flow: never taken for gitflow, the only one the flow verbs run on."""
    f = find(name)
    if not f:
        return "gitflow"
    try:
        with open(os.path.join(f[1], "methodology.json")) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return "unknown"
    if not isinstance(data, dict):
        return "unknown"
    if "flow" not in data:
        return "gitflow"
    v = data["flow"]
    return v if isinstance(v, str) and v in FLOWS else "unknown"


def render(name, given):
    where, d, m = load(name)
    bad = problems(name)
    if bad:
        raise SystemExit("qargi: " + "; ".join(bad))
    params = {}
    for k, spec in (m.get("params") or {}).items():
        v = given.get(k, spec.get("default"))
        if k == "year" and not v:
            v = str(datetime.date.today().year)
        if v in (None, "") and spec.get("required"):
            raise SystemExit("qargi: --param %s=VALUE is required (%s)" % (k, spec.get("help", "")))
        params[k] = "" if v is None else str(v)
        if spec.get("pattern") and not re.fullmatch(spec["pattern"], params[k]):
            raise SystemExit("qargi: --param %s=%s: not of the form %s (%s)" % (k, params[k], spec["pattern"], spec.get("help", "")))
    unknown = sorted(set(given) - set(params))
    if unknown:
        raise SystemExit("qargi: unknown parameter %s (this methodology has: %s)" % (", ".join(unknown), ", ".join(params)))
    if not re.fullmatch(r"[a-z][a-z0-9]{0,23}", params.get("project", "")):
        raise SystemExit("qargi: project: one lower-case token (letters, digits)")
    for k, v in params.items():
        if G.has_line_break(v):
            raise SystemExit("qargi: %s is one line" % k)
    gates = declared_gates(params.get("gates", ""))
    out = []
    for item in m.get("scaffold") or []:
        text = open(os.path.join(d, "scaffold", item["src"]), encoding="utf-8").read()
        # the text of the gates goes in last and once
        text = GATES_IF.sub(lambda mo: mo.group(2) if (mo.group(1) == "#") == bool(gates) else "", text)
        # one pass, so that no value is read for a placeholder again
        names = gate_names_json(gates) if "{{gate_names_json}}" in text else ""
        text = PLACEHOLDER.sub(lambda mo: params[mo.group(1)] if mo.group(1) in params else names if mo.group(1) == "gate_names_json" else mo.group(0), text)
        text = GATE_LOOP.sub(lambda mo: "".join(gate_text(mo.group(1), i, g) for i, g in enumerate(gates, 1)), text)
        out.append({"dest": item["dest"], "content": text})
    return out


def declared_gates(value):
    """The feature tier first; exits when the value is no valid list of gates."""
    if not value.strip():
        return []
    try:
        data = json.loads(value)
    except ValueError as e:
        raise SystemExit("qargi: --param gates=...: not JSON (%s); an array of {name, command, tier}" % e)
    bad = G.problems(data)
    if bad:
        raise SystemExit("qargi: --param gates=...: " + "; ".join(bad))
    return G.select(data or [], list(G.TIERS))


def gate_names_json(gates):
    """The names of the CI jobs, ASCII only so that they read back as the same names. Exits when there are more than a release check reads."""
    if len(gates) > RELEASE_JOBS:
        raise SystemExit("qargi: --param gates=...: %d gates; a workflow run of more than %d jobs cannot be read by the release check (one job for each gate)" % (len(gates), RELEASE_JOBS))
    return json.dumps([g["name"] for g in gates])


def code_span(text):
    """A fence of backticks one longer than the longest run in the text (CommonMark)."""
    n = max([len(r) for r in re.findall(r"`+", text)] + [0]) + 1
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return "`" * n + pad + text + pad + "`" * n


def gate_text(body, n, gate):
    vals = {"gate_id": "gate%d" % n, "gate_name": gate["name"], "gate_name_quoted": "'" + gate["name"].replace("'", "''") + "'", "gate_name_code": code_span(gate["name"]), "gate_tier": gate["tier"], "gate_command": gate["command"], "gate_command_code": code_span(gate["command"])}
    return PLACEHOLDER.sub(lambda mo: vals.get(mo.group(1), mo.group(0)), body)


def main(argv):
    verb = argv[0] if argv else ""
    rest = argv[1:]
    if verb == "list":
        print("%-12s %-9s %s" % ("METHODOLOGY", "WHERE", "DESCRIPTION"))
        for n in names():
            where, d, m = load(n)
            print("%-12s %-9s %s" % (n, where, m.get("description", "")))
    elif verb == "show":
        if not rest:
            usage_exit("usage: qargi methodology show NAME")
        where, d, m = load(rest[0])
        print("methodology: %s (%s, %s)\ndir: %s\n" % (m.get("name"), where, "version %s" % m.get("version"), d))
        print(m.get("description", ""))
        br = m.get("branches", {})
        if m.get("flow", "gitflow") == "plain":
            print("\nflow: plain (no feature, release or hotfix branches, no tags, no version)")
            print("branches: long-lived %s; task %s" % (", ".join(br.get("long_lived", [])), br.get("task")))
            if m.get("tests"):
                print("tests: per task, %s" % m["tests"].get("task"))
            if m.get("ci"):
                print("ci: %s (%s)" % (m["ci"].get("provider"), m["ci"].get("file")))
            if m.get("work"):
                print("\nwork:")
                for i, step in enumerate(m["work"], 1):
                    print("  %d. %s" % (i, step))
        else:
            print("\nbranches: long-lived %s; release %s; task %s" % (", ".join(br.get("long_lived", [])), br.get("release"), br.get("task")))
            print("tests: per task, %s; per collection, %s" % (m.get("tests", {}).get("task"), m.get("tests", {}).get("collection")))
            print("ci: %s (%s)" % (m.get("ci", {}).get("provider"), m.get("ci", {}).get("file")))
            print("\nrelease:")
            for i, step in enumerate(m.get("release", []), 1):
                print("  %d. %s" % (i, step))
        if m.get("after_release"):
            print("\nafter a release (release finish names the step when the answer is true):")
            for s in m["after_release"]:
                print("  %-12s when %s: %s (%s)" % (s.get("id"), s.get("when"), s.get("next"), s.get("help", "")))
        print("\nparameters:")
        for k, spec in (m.get("params") or {}).items():
            print("  %-13s %s%s" % (k, spec.get("help", ""), " (required)" if spec.get("required") else (" (default %s)" % spec.get("default") if spec.get("default") else "")))
        print("\nscaffold:")
        for item in m.get("scaffold", []):
            print("  " + item["dest"])
        print("\ndeployment options:")
        for o in (m.get("deployment") or {}).get("options", []):
            print("  %-16s %s" % (o["id"], o.get("title", "")))
    elif verb == "check":
        rc = 0
        for n in shadowing():
            print("%s: a built-in methodology of this name exists; yours is never used (rename it)" % n)
            rc = 1
        for n in (rest[:1] or names()):
            bad = problems(n)
            for b in bad:
                print(b)
            rc = rc or (1 if bad else 0)
        if rc == 0:
            print("methodologies: ok")
        sys.exit(rc)
    elif verb == "files":
        if not rest:
            usage_exit("usage: qargi methodology files NAME --param k=v ...")
        given, i = {}, 1
        while i < len(rest):
            if rest[i] == "--param" and i + 1 < len(rest) and "=" in rest[i + 1]:
                k, v = rest[i + 1].split("=", 1)
                given[k] = v
                i += 2
            else:
                usage_exit("qargi: unknown option %s" % rest[i])
        print(json.dumps(render(rest[0], given), indent=2))
    elif verb == "deployment":
        if not rest:
            usage_exit("usage: qargi methodology deployment NAME [ID]")
        where, d, m = load(rest[0])
        opts = (m.get("deployment") or {}).get("options", [])
        if len(rest) > 1:
            o = next((x for x in opts if x["id"] == rest[1]), None)
            if not o:
                raise SystemExit("qargi: no deployment option %s (%s)" % (rest[1], ", ".join(x["id"] for x in opts)))
            print("%s: %s\ncan be done for you: %s\n\n%s" % (o["id"], o.get("title", ""), "yes" if o.get("automatable") else "no", o["instructions"]))
        else:
            print((m.get("deployment") or {}).get("note", ""))
            print()
            for o in opts:
                print("%-16s %s%s" % (o["id"], o.get("title", ""), "  (can be done for you)" if o.get("automatable") else ""))
    else:
        usage_exit("usage: qargi methodology list|show|check|files|deployment ...")


if __name__ == "__main__":
    main(sys.argv[1:])

#!/usr/bin/env python3
"""Generator packs: a media service described as data; the read-only verbs and the one validator of the format.
generator.py list | show NAME | lint DIR [--name NAME]; exit 1 when a pack breaks a rule, 2 on a usage error.
The format is docs/skills-tools-and-memory/generators.md. A pack never holds a credential, sets a cap or accepts an output, and no field of one that breaks a rule is printed."""
import json
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import medium as M

SCHEMA_FILE = os.path.join(HERE, "generator-schema.json")
SLUG = M.SLUG
MAX_JSON = M.MAX_JSON
Usage = M.Usage
esc = M.esc

# These rules run before the schema refuses the unknown key, so that the finding says why. Tokens as a unit are allowed, a token as a secret is not.
CREDENTIAL_KEY = re.compile(r"(^|[_-])(api[_-]?keys?|apikeys?|secrets?|passwords?|passwd|credentials?|vault[_-]?ids?|auth|authorization|bearer|cookies?|"
                            r"private[_-]?keys?|access[_-]?keys?)([_-]|$)|^tokens?$|(^|[_-])(access|auth|api|bearer|refresh|id|session|secret|bot)[_-]?tokens?$", re.I)
CAP_KEY = re.compile(r"(^|[_-])(caps?|budgets?|spend|spending|cents|allowance|ceiling)([_-]|$)|^max[_-]?(units|cents|spend)$", re.I)
ACCEPT_KEY = re.compile(r"(^|[_-])(accept\w*|approv\w*)([_-]|$)", re.I)
CREDENTIAL_OK = {"credential", "credential.credential_ref", "transport.submit.auth_header", "transport.poll.auth_header", "transport.fetch.auth_header"}
# the shapes of a service's own keys too: the likeliest thing to be pasted into a pack that names services
SECRET_TEXT = re.compile(M.SECRET_TEXT.pattern + r"|\bsk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|xox[abprs]-[A-Za-z0-9-]{10,}")

UNITS = {"image": {"image", "token"}, "speech": {"character", "second", "token"}, "audio": {"second", "token"}, "text": {"token", "character"}}
FORMULA_OF = {"image": "per_image", "character": "per_character", "second": "per_second", "token": "per_million_tokens"}
FORMULA_FIELDS = {"per_image": {"images_per_request"}, "per_character": {"characters_per_request"}, "per_second": {"seconds_per_request"},
                  "per_million_tokens": {"max_output_tokens", "input_tokens"}}
FORMULA_PRICES = {"per_image": ({"per_image"},), "per_character": ({"per_character"},), "per_second": ({"per_second"},),
                  "per_million_tokens": ({"per_million_input_tokens", "per_million_text_input_tokens", "per_million_image_input_tokens"},
                                         {"per_million_output_tokens", "per_million_image_output_tokens"})}
ALL_FIELDS = set().union(*FORMULA_FIELDS.values())
MUST_RECORD = ("plan_tier", "terms_accessed", "model_id")       # what each item records, for a book that may be published or sold


def generators_dir():
    import paths
    return os.path.join(paths.conf(), "packs", "generators")


def library_names():
    d = generators_dir()
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    return [n for n in names if SLUG.match(n) and stat.S_ISDIR(os.lstat(os.path.join(d, n)).st_mode)]


def key_findings(doc, file):
    out = []

    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items():
                here = "%s.%s" % (path, k) if path else str(k)
                if here in CREDENTIAL_OK:
                    pass
                elif CREDENTIAL_KEY.search(k):
                    out.append(M.finding("credential-field", file, "%s: a pack never holds a credential, nor a field for one (credential.credential_ref names the "
                                                                   "credential and nothing else; the trusted side resolves it)" % esc(here)))
                elif CAP_KEY.search(k):
                    out.append(M.finding("own-cap", file, "%s: a generator never sets a cap (a cap is a line of the owner's approved plan; the price table is an "
                                                          "estimate)" % esc(here)))
                elif ACCEPT_KEY.search(k):
                    out.append(M.finding("own-acceptance", file, "%s: a generator never accepts an output (acceptance is the owner's decision)" % esc(here)))
                walk(v, here)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, "%s[%d]" % (path, i))
        elif isinstance(x, str) and SECRET_TEXT.search(x):
            out.append(M.finding("credential-field", file, "%s: the value looks like a credential" % esc(path or "the document")))
    walk(doc, "")
    return out


def text_findings(doc, file):
    """On the parsed document: an escape in the file hides such a character from a line scan."""
    out = []

    def walk(x, path):
        if isinstance(x, dict):
            for k, v in x.items():
                if M.bad_char(k):
                    out.append(M.finding("plain-text", file, "%s: a key holds a control, bidi or invisible formatting character" % esc(path or "the document")))
                walk(v, "%s.%s" % (path, k) if path else str(k))
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, "%s[%d]" % (path, i))
        elif isinstance(x, str) and M.bad_char(x):
            out.append(M.finding("plain-text", file, "%s: holds a control, bidi or invisible formatting character (U+%04X), which can change what a reader sees"
                                 % (esc(path), ord(M.bad_char(x)))))
    walk(doc, "")
    return out


def rule_findings(g):
    out = []
    unit, wc = g["units"]["enforced"], g["units"]["worst_case"]
    if unit not in UNITS[g["modality"]]:
        out.append(M.finding("units", "generator.json", "units.enforced %s is not a unit of the modality %s (%s)" % (unit, g["modality"], ", ".join(sorted(UNITS[g["modality"]])))))
    formula = wc["formula"]
    if formula != FORMULA_OF[unit]:
        out.append(M.finding("units", "generator.json", "units.worst_case.formula is %s, and the enforced unit %s is computed by %s" % (formula, unit, FORMULA_OF[unit])))
    want = FORMULA_FIELDS[formula]
    for k in sorted(want - set(wc)):
        out.append(M.finding("units", "generator.json", "units.worst_case.%s is missing: the formula %s needs it to bound a request" % (k, formula)))
    for k in sorted((set(wc) & ALL_FIELDS) - want):
        out.append(M.finding("units", "generator.json", "units.worst_case.%s does not go with the formula %s" % (k, formula)))
    names = [p["name"] for p in g["price_table"]["list_prices"]]
    for n in sorted({n for n in names if names.count(n) > 1}):
        out.append(M.finding("price-table", "generator.json", "price_table.list_prices names %s twice" % n))
    for group in FORMULA_PRICES[formula]:
        if not group & set(names):
            out.append(M.finding("price-table", "generator.json", "price_table.list_prices has none of %s, which the formula %s prices a request with"
                                 % (", ".join(sorted(group)), formula)))
    for p in g["price_table"].get("promotions", []):
        if p["ends"] < g["price_table"]["as_of"]:
            out.append(M.finding("price-table", "generator.json", "a promotion ends %s, before the date of the price table (%s): it is not one to note"
                                 % (p["ends"], g["price_table"]["as_of"])))
    d, terms = g["rights_decision"], g["terms"]
    if d["decision"] != "go" and not d["conditions"]:
        out.append(M.finding("rights-decision", "generator.json", "a decision %s names the conditions it rests on" % d["decision"]))
    if d["decision"] == "go" and terms["commercial_use"]["allowed"] == "no":
        out.append(M.finding("rights-decision", "generator.json", "the decision is go, and the terms of commercial use say no"))
    if d["decision"] == "go" and terms["commercial_use"]["allowed"] == "conditional" and not d["conditions"]:
        out.append(M.finding("rights-decision", "generator.json", "the decision is go on terms of commercial use that are conditional: the conditions say which"))
    if terms["commercial_use"]["allowed"] == "no" and d["decision"] != "no-go":
        out.append(M.finding("rights-decision", "generator.json", "the terms of commercial use say no, so the decision is no-go"))
    for k in MUST_RECORD:
        if k not in g["record_per_item"]:
            out.append(M.finding("record", "generator.json", "record_per_item lacks %s: a book may be published or sold, so each item records it" % k))
    return out


RULES_VERSION = "generator-rules/1"
UNSUPPORTED = "PACK_UNSUPPORTED"          # the code of the broker
MAX_WIRE = 2 ** 53 - 1                    # every integer the wire carries is within +-(2^53-1)
# a pack with `rules` carries all of them, a pack without carries none
BROKER_FIELDS = ("request", "usage", "operation", "zero_charge", "transport", "units.derivation", "units.max_per_request", "service.download_hosts",
                 "limits.media_types", "limits.max_mp_tier", "limits.max_output_bytes")
RULE_OBJECTS = ("request", "usage", "operation", "zero_charge", "transport", "units.derivation")     # an unknown field in one of these is a parameter the rules do not read
RULE_KINDS = (("request", "json-object/1"), ("units.derivation", "per-image-tier/1"), ("usage", "fields-at-phase/1"), ("operation", "submit-poll-fetch/1"),
              ("zero_charge", "status-and-field/1"))
FIELD_PARAMS = {"string": ({"min_length", "max_length"}, set()), "integer": ({"minimum", "maximum"}, {"multiple_of"}), "enum": ({"values"}, set()),
                "references": ({"max_items", "max_item_bytes", "media_types"}, set())}
USAGE_ROLES = {"cost": "credits", "output-megapixels": "megapixels"}
MAGIC = re.compile(r"([0-9a-f]{2}){1,16}")
MEDIA_TYPE = re.compile(r"[a-z]+/[a-z0-9][a-z0-9.+-]{0,60}")
FIELD_NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
TRANSPORT_STEPS = (("submit", "POST"), ("poll", "GET"), ("fetch", "GET"))


def dig(g, path):
    """(present, value)"""
    cur = g
    for k in path.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return False, None
        cur = cur[k]
    return True, cur


def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def unsup(text):
    return M.finding("rules", "generator.json", "%s: %s" % (UNSUPPORTED, text))


def kind_findings(g):
    """Before the schema: a kind this validator does not know can carry parameters it does not know either."""
    if not isinstance(g, dict) or "rules" not in g:
        return []
    if g["rules"] != RULES_VERSION:
        return [unsup("rules %s is not a version this validator reads (%s)" % (M.shown(g["rules"]), RULES_VERSION))]
    out = []
    for path, want in RULE_KINDS:
        ok, node = dig(g, path)
        if ok and isinstance(node, dict) and "kind" in node and node["kind"] != want:
            out.append(unsup("%s.kind %s is not a kind %s reads (%s)" % (path, M.shown(node["kind"]), RULES_VERSION, want)))
    return out


def integer_first(params):
    m = params.get("multiple_of", 1)
    return -(-params["minimum"] // m) * m


def field_findings(name, f):
    """The parameters are exactly the set of the type, each with a value that can run."""
    here = "request.fields.%s" % esc(name)
    out = []
    if not FIELD_NAME.fullmatch(name):
        out.append(unsup("%s: a field name is lowercase letters, digits and underscores, starting with a letter" % here))
    t, params = f.get("type"), f.get("params")
    if t not in FIELD_PARAMS:
        return out + [unsup("%s.type %s is not a field type %s reads (%s)" % (here, M.shown(t), RULES_VERSION, ", ".join(sorted(FIELD_PARAMS))))]
    need, opt = FIELD_PARAMS[t]
    for k in sorted(set(params) - need - opt):
        out.append(unsup("%s.params.%s is not a parameter of a %s field (%s)" % (here, esc(k), t, ", ".join(sorted(need | opt)))))
    for k in sorted(need - set(params)):
        out.append(unsup("%s.params.%s is missing: a %s field needs it" % (here, k, t)))
    if out:
        return out

    def whole(k, low, high=MAX_WIRE):
        v = params[k]
        if is_int(v) and low <= v <= high:
            return True
        out.append(unsup("%s.params.%s is %s, and the rules read a whole number from %d to %d" % (here, k, M.shown(v), low, high)))
        return False
    if t == "string":
        lo, hi = whole("min_length", 0), whole("max_length", 0)
        if lo and hi and params["min_length"] > params["max_length"]:
            out.append(unsup("%s: min_length %d is above max_length %d" % (here, params["min_length"], params["max_length"])))
    elif t == "integer":
        lo, hi = whole("minimum", -MAX_WIRE), whole("maximum", -MAX_WIRE)
        step = whole("multiple_of", 1) if "multiple_of" in params else True
        if lo and hi and params["minimum"] > params["maximum"]:
            out.append(unsup("%s: minimum %d is above maximum %d" % (here, params["minimum"], params["maximum"])))
        elif lo and hi and step and integer_first(params) > params["maximum"]:
            out.append(unsup("%s: no value lies in %d to %d in multiples of %d, so the field's domain is empty"
                             % (here, params["minimum"], params["maximum"], params.get("multiple_of", 1))))
    elif t == "enum":
        v = params["values"]
        if not (isinstance(v, list) and v and all(isinstance(x, str) for x in v) and len(set(v)) == len(v)):
            out.append(unsup("%s.params.values is not a non-empty list of unique strings" % here))
    else:
        whole("max_items", 0)
        whole("max_item_bytes", 1)
        mt = params["media_types"]
        if not (isinstance(mt, dict) and all(MEDIA_TYPE.fullmatch(k) and isinstance(v, str) and MAGIC.fullmatch(v) for k, v in mt.items())):
            out.append(unsup("%s.params.media_types is not a media type mapped to 1 to 16 bytes of lowercase hex magic" % here))
    return out


def integer_max(fields, name):
    """None for another type or unsound parameters."""
    f = fields.get(name)
    if isinstance(f, dict) and f.get("type") == "integer" and isinstance(f.get("params"), dict) and is_int(f["params"].get("maximum")):
        return f["params"]["maximum"]
    return None


def rules_findings(g):
    """What the schema cannot say; a pack without rules is no failure."""
    out = kind_findings(g)
    if out or not isinstance(g, dict):
        return out
    present = [p for p in BROKER_FIELDS if dig(g, p)[0]]
    if "rules" not in g:
        return [M.finding("rules", "generator.json", "%s belongs to the broker rules: add rules %s, or remove it" % (p, RULES_VERSION)) for p in present]
    out = [unsup("%s is missing: %s needs it" % (p, RULES_VERSION)) for p in BROKER_FIELDS if p not in present]
    ck = dig(g, "credential.kind")[1]
    if ck != "api-key":
        out.append(unsup("credential.kind %s is not a kind %s reads (api-key)" % (M.shown(ck), RULES_VERSION)))
    if out:
        return out
    req, un, op, us, tr, lm = g["request"], g["units"], g["operation"], g["usage"], g["transport"], g["limits"]
    fields, d = req["fields"], un["derivation"]
    if not fields:
        out.append(unsup("request.fields lists no field"))
    for name in sorted(fields):
        out += field_findings(name, fields[name])
    if out:
        return out
    for role in ("count", "width", "height"):
        name = d["%s_field" % role]
        f = fields.get(name)
        if not isinstance(f, dict) or f["type"] != "integer" or not f["required"] or f["params"]["minimum"] < 1:
            out.append(unsup("units.derivation.%s_field %s is not a required integer field with a minimum of at least 1" % (role, esc(name))))
    cmax = integer_max(fields, d["count_field"])
    if cmax is not None and cmax > un["max_per_request"]:
        out.append(unsup("the maximum %d of %s is above units.max_per_request (%d)" % (cmax, esc(d["count_field"]), un["max_per_request"])))
    ff = fields.get(req["format_field"])
    if not isinstance(ff, dict) or ff["type"] != "enum" or not ff["required"]:
        out.append(unsup("request.format_field %s is not a required enum field" % esc(req["format_field"])))
    else:
        for v in ff["params"]["values"]:
            if v not in lm["output_formats"]:
                out.append(unsup("%s allows %s, which is not in limits.output_formats (%s)" % (esc(req["format_field"]), esc(v), ", ".join(lm["output_formats"]))))
    refs = [n for n, f in sorted(fields.items()) if f["type"] == "references"]
    for n in req["reference_fields"]:
        if n not in fields or fields[n]["type"] != "references":
            out.append(unsup("request.reference_fields lists %s, which is not a references field" % esc(n)))
    for n in refs:
        if req["reference_fields"].count(n) != 1:
            out.append(unsup("the references field %s appears %d times in request.reference_fields, and it must appear exactly once so that it counts toward the bound"
                             % (esc(n), req["reference_fields"].count(n))))
    for key in ("role", "path"):
        seen = [f[key] for f in us["fields"]]
        for v in sorted({v for v in seen if seen.count(v) > 1}):
            out.append(unsup("usage.fields names the %s %s twice" % (key, esc(v))))
    for f in us["fields"]:
        if f["role"] not in USAGE_ROLES:
            out.append(unsup("usage role %s is not one %s reads (%s)" % (esc(f["role"]), RULES_VERSION, ", ".join(sorted(USAGE_ROLES)))))
        elif f["unit"] != USAGE_ROLES[f["role"]]:
            out.append(unsup("usage role %s is reported in %s, not %s" % (f["role"], USAGE_ROLES[f["role"]], esc(f["unit"]))))
        if f["authoritative_phase"] != "ready":
            out.append(unsup("usage field %s is authoritative in phase %s, and the rules read the phase ready only" % (esc(f["path"]), esc(f["authoritative_phase"]))))
    for key, want in (("job_id_encoding", "rfc3986-query-value/1"), ("failed_billing", "unknown")):
        if op[key] != want:
            out.append(unsup("operation.%s %s is not one %s reads (%s)" % (key, M.shown(op[key]), RULES_VERSION, want)))
    if op["ready"] in op["pending"]:
        out.append(unsup("operation.ready %s is also among the pending values, so the ready state is not reachable" % M.shown(op["ready"])))
    for step, method in TRANSPORT_STEPS:
        s = tr[step]
        if s["method"] != method:
            out.append(unsup("transport.%s.method is %s, and the rules read %s" % (step, s["method"], method)))
        if s["redirects"] != "refuse":
            out.append(unsup("transport.%s.redirects is %s, and the rules read refuse" % (step, s["redirects"])))
        if s["client_retries"] != 0:
            out.append(unsup("transport.%s.client_retries is %d, and the rules read 0" % (step, s["client_retries"])))
        if (step == "fetch") != (s["auth_header"] is None):
            out.append(unsup("transport.%s.auth_header is %s: %s" % (step, M.shown(s["auth_header"]),
                                                                   "a fetch carries no authentication" if step == "fetch" else "a call to the service carries one")))
        if (step == "fetch") == ("path" in s):
            out.append(unsup("transport.%s.path is %s" % (step, "not read for a fetch (it goes to the address the answer names)" if step == "fetch" else "missing")))
        if (step == "poll") != ("query_name" in s):
            out.append(unsup("transport.%s.query_name is %s" % (step, "missing" if step == "poll" else "read for a poll only")))
    if out:
        return out
    wmax, hmax = integer_max(fields, d["width_field"]), integer_max(fields, d["height_field"])
    if None not in (cmax, wmax, hmax) and wmax >= 1 and hmax >= 1 and cmax >= 1:
        figure = cmax * -(-(wmax * hmax) // d["tier_pixels"])
        for what, v in (("the largest pixel product of one image", wmax * hmax), ("the largest pixel product of a request", cmax * wmax * hmax),
                        ("the largest derivable figure", figure)):
            if v > MAX_WIRE:
                out.append(unsup("%s (%d) is above 2^53-1, so a derivation could have no representable receipt" % (what, v)))
    return out


def notes_of(g):
    """Notes, not failures."""
    if "rules" not in g:
        return ["no broker rules: cannot be rendered through the broker"]
    if not g["service"]["download_hosts"]:
        return ["no download hosts: a result cannot be fetched through the broker until one is listed (add each host after a real call shows it)"]
    return []


def lint(root, name=None):
    """(findings, pack); pack is None unless generator.json matched the schema. No finding quotes text that looks like a secret."""
    found, pack = check_pack(root, name)
    return [no_secret(f) for f in found], pack


def check_pack(root, name):
    out = []
    files, tree = M.read_tree(root)
    out += tree
    if any(f["rule"] in ("entry", "size") and f["file"] == "." for f in tree):
        return out, None
    if name is None:
        name = os.path.basename(os.path.abspath(root))
    for rel in sorted(files):
        if rel != "generator.json":
            out.append(M.finding("layout", rel, "is not part of a generator pack (generator.json and nothing else)"))
        if files[rel][1]:
            out.append(M.finding("undeclared-exec", rel, "is executable: a generator pack holds data only"))
    for rel in sorted(files):
        raw = files[rel][0]
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            out.append(M.finding("plain-text", rel, "is not UTF-8 text"))
            continue
        for n, line in enumerate(text.split("\n"), 1):
            ch = M.bad_char(line)
            if ch:
                out.append(M.finding("plain-text", rel, "line %d has a control, bidi or invisible formatting character (U+%04X), which can change what a reader sees"
                                     % (n, ord(ch))))
                break
        if SECRET_TEXT.search(text):
            out.append(M.finding("credential-field", rel, "holds text that looks like a credential"))
    if "generator.json" not in files:
        out.append(M.finding("layout", "generator.json", "is missing"))
        return out, None
    if len(files["generator.json"][0]) > MAX_JSON:
        out.append(M.finding("size", "generator.json", "is larger than %d bytes" % MAX_JSON))
        return out, None
    g, why = M.load_json(files["generator.json"][0], "generator.json")
    if why:
        out.append(M.finding("schema", "generator.json", why))
        return out, None
    out += key_findings(g, "generator.json")
    out += text_findings(g, "generator.json")
    if isinstance(g, dict) and type(g.get("schema")) is int and g["schema"] == 1:
        out.append(M.finding("schema", "generator.json", "schema 1 is retired: move the pack to schema 2 (\"schema\": 2; it adds the broker rules generator-rules/1 and, with them, "
                                                         "service.download_hosts, units.max_per_request and units.derivation, request, usage, operation, zero_charge, transport, "
                                                         "limits.media_types, limits.max_mp_tier and limits.max_output_bytes, and credential.kind; a pack that has no broker rules "
                                                         "to state leaves all but credential.kind out). See docs/skills-tools-and-memory/generators.md"))
        return out, None
    unsupported = kind_findings(g)
    if unsupported:                               # an unknown version or kind: its parameters are not the schema's to judge
        return out + unsupported, None
    with open(SCHEMA_FILE, encoding="utf-8") as f:
        schema = json.load(f)
    found = []
    M.validate(g, schema, schema, "", found)
    for path, msg in found:
        unread = msg.startswith("an unknown field") and any(path == r or path.startswith(r + ".") for r in RULE_OBJECTS)
        out.append(M.finding("rules" if unread else "schema", "generator.json", "%s%s: %s" % (UNSUPPORTED + ": " if unread else "", path or "the document", msg)))
    if found or not isinstance(g, dict):
        return out, None
    if g["name"] != name:
        out.append(M.finding("name", "generator.json", "the name is %s, and the pack is %s" % (esc(g["name"]), esc(name))))
    out += rule_findings(g)
    out += rules_findings(g)
    return out, {"generator": g, "files": files}


def no_secret(f):
    """The schema check quotes a short value, and a service's key must never be echoed."""
    if SECRET_TEXT.search("%s %s" % (f["file"], f["text"])):
        return M.finding(f["rule"], "generator.json", "(a finding that quotes text that looks like a credential)")
    return f


def pack_of(verb, name):
    if not SLUG.match(name):
        raise Usage("%s: %s is not a pack name" % (verb, esc(name)))
    p = os.path.join(generators_dir(), name)
    try:
        st = os.lstat(p)
    except OSError:
        sys.stderr.write("qargi: %s: no generator %s in the library (qargi generator list; qargi packs seed adds the shipped ones)\n" % (verb, name))
        return None
    if not stat.S_ISDIR(st.st_mode):
        sys.stderr.write("qargi: %s: the library's generators/%s is not a directory; nothing was read\n" % (verb, name))
        return None
    return p


def refuse_invalid(verb, name, f):
    import refusal
    pairs = [("verb", verb), ("name", name if refusal.clean_text(name) else "?"), ("rule", f["rule"])]
    if refusal.clean_text(f["file"]):
        pairs.append(("file", f["file"]))
    return refusal.refuse("generator-invalid", pairs)


def cmd_list(args):
    if args:
        raise Usage("usage: qargi generator list")
    names = library_names()
    if not names:
        print("no generator packs in the library (qargi packs seed adds the shipped ones)")
        return 0
    for n in names:
        p = os.path.join(generators_dir(), n)
        state = M.approval(p)[0]
        found, pack = lint(p, n)
        if found:                                 # no field of a pack that breaks a rule is printed: it may be a secret
            print("%-24s %-8s %-7s %-6s %-12s %-10s invalid: %d finding%s (qargi generator show %s)" % (n, "?", "?", "?", "?", state, len(found), "" if len(found) == 1 else "s", n))
            continue
        g = pack["generator"]
        print(esc("%-24s %-8s %-7s %-6s %-12s %-10s %s" % (n, g["version"], g["modality"], g["units"]["enforced"], g["rights_decision"]["decision"], state, g["description"])))
    return 0


def broker_lines(g):
    if "rules" not in g:
        return ["broker rules: none; %s" % notes_of(g)[0]]
    rq, un, op, us, tr, lm = g["request"], g["units"], g["operation"], g["usage"], g["transport"], g["limits"]
    d = un["derivation"]
    out = ["broker rules: %s (the pack carries no qualification state: only an owner-signed record establishes the facts)" % g["rules"]]
    kinds = []
    for n, f in sorted(rq["fields"].items()):
        kinds.append("%s %s%s%s" % (n, f["type"], "" if f["required"] else " (optional)", " up to %d" % f["params"]["max_items"] if f["type"] == "references" else ""))
    out.append("  request %s: %s; the output format is %s; references counted in %s" % (rq["kind"], ", ".join(kinds), rq["format_field"], ", ".join(rq["reference_fields"]) or "none"))
    out.append("  units %s: for each image ceil(%s x %s / %d), counted by %s, up to %d a request; largest tier %d; up to %d bytes an output"
               % (d["kind"], d["width_field"], d["height_field"], d["tier_pixels"], d["count_field"], un["max_per_request"], lm["max_mp_tier"], lm["max_output_bytes"]))
    out.append("  usage %s: %s; %d credits a unit; output megapixels over %d pixels to %d places"
               % (us["kind"], ", ".join("%s read at %s in phase %s" % (f["role"], f["path"], f["authoritative_phase"]) for f in us["fields"]), us["credits_per_unit"],
                  us["output_mp_pixels"], us["output_mp_decimals"]))
    out.append("  operation %s: ready %s, pending %s, job id %s, a failed job bills as %s; zero charge %s: %s"
               % (op["kind"], op["ready"], ", ".join(op["pending"]), op["job_id_encoding"], op["failed_billing"], g["zero_charge"]["kind"],
                  "; ".join("status %d and %s equals %s" % (r["status"], r["body_path"], r["equals"]) for r in g["zero_charge"]["rules"]) or "none stated"))
    out.append("  transport: %s; no redirect followed, no retry by the client, no authentication on a fetch; result hosts %s"
               % (", ".join("%s %s%s" % (st, tr[st]["method"], " " + tr[st]["path"] if "path" in tr[st] else "") for st in ("submit", "poll", "fetch")),
                  ", ".join(g["service"]["download_hosts"]) or "none listed"))
    for n in notes_of(g):
        out.append("  note: %s" % n)
    return out


def src_text(s):
    return "%s (accessed %s)" % (s["url"], s["accessed"])


def cmd_show(args):
    if len(args) != 1:
        raise Usage("usage: qargi generator show NAME")
    p = pack_of("generator show", args[0])
    if p is None:
        return 1
    state, want, have = M.approval(p)
    found, pack = lint(p)
    rec = M.record(p)
    origin = rec.get("origin") if isinstance(rec.get("origin"), dict) else {}
    g = pack["generator"] if pack and not found else None
    if g:
        print(esc("generator %s %s: %s" % (g["name"], g["version"], g["description"])))
    else:
        print("generator %s" % args[0])
    print("approval: %s (content %s%s%s)" % (state, have, ", approved %s" % want if want and want != have else "",
                                               "; origin %s" % esc(origin.get("type")) + (" %s" % esc(origin.get("version")) if origin.get("version") else "") if origin.get("type") else ""))
    if found:                                     # no field of the pack is printed: it may be a secret
        for f in found:
            print(M.finding_line("invalid:", f))
        return 1
    if not g:
        return 0
    sv, un, pt, ur, lm = g["service"], g["units"], g["price_table"], g["usage_report"], g["limits"]
    out = []
    out.append("modality: %s; service: %s; hosts %s; regions %s" % (g["modality"], sv["vendor"], ", ".join(sv["hosts"]), ", ".join(sv["regions"])))
    for n in sv.get("notes", []):
        out.append("  note: %s" % n)
    out.append("credential: %s (a name the trusted side resolves; the pack holds no value)" % g["credential"]["credential_ref"])
    out.append("models (a model id is a name read from the vendor's pages until a real call answers with it):")
    for m in g["models"]:
        out.append("  %s: %s; source %s%s" % (m["id"], "verified on %s" % m["verified_on"] if m["verified_on"] else "not verified (no real call yet)", src_text(m["source"]),
                                               "; %s" % m["note"] if m.get("note") else ""))
    wc = un["worst_case"]
    bound = ", ".join("%s %s" % (k, wc[k]) for k in sorted(set(wc) & ALL_FIELDS))
    out.append("units: enforced %s (the meter counts it; a cap is written in it); worst case of a request by %s with %s%s"
               % (un["enforced"], wc["formula"], bound, "; %s" % wc["note"] if wc.get("note") else ""))
    out += broker_lines(g)
    out.append("price table: estimate as of %s, %s, source %s; an estimate from a list price, which the vendor can change: it is never a cap and never what a call cost"
               % (pt["as_of"], pt["currency"], src_text(pt["source"])))
    for pr in pt["list_prices"]:
        out.append("  %-40s %s%s" % (pr["name"], pr["amount"], " (%s)" % pr["applies_to"] if pr.get("applies_to") else ""))
    for pm in pt.get("promotions", []):
        out.append("  promotion until %s, not in the estimate: %s; source %s" % (pm["ends"], pm["description"], src_text(pm["source"])))
    out.append("usage report (%s; money %s):" % (src_text(ur["source"]), "reported" if ur["reports_money"] else "not reported, so cents stay an estimate"))
    for f in ur["fields"]:
        out.append("  %-40s %s in %s%s" % (f["path"], f["reports"], f["unit"], ", may be null or absent" if f["nullable"] else ""))
    out.append("limits (%s): concurrency %s; rate %s (%s); references %s; formats %s; size %s (%s)%s"
               % ("; ".join(src_text(x) for x in lm["sources"]), "unknown" if lm["concurrency"] is None else lm["concurrency"],
                  "unknown" if lm["rate"]["per_minute"] is None else "%s a minute" % lm["rate"]["per_minute"], lm["rate"]["note"],
                  "unknown" if lm["max_references"] is None else lm["max_references"], ", ".join(lm["output_formats"]),
                  "unknown" if lm["max_size"]["megapixels"] is None else "%s MP" % lm["max_size"]["megapixels"], lm["max_size"]["note"],
                  "; a result can be fetched for %s s" % lm["result_lifetime_seconds"] if lm.get("result_lifetime_seconds") else ""))
    pv = g["provenance"]
    out.append("provenance: embedded content credentials (C2PA) %s, watermark %s; %s" % ("expected" if pv["c2pa_expected"] else "not expected", pv["watermark"],
                                                                                          ("%s; " % pv["note"] if pv.get("note") else "") + "; ".join(src_text(s) for s in pv["sources"])))
    t = g["terms"]
    out.append("terms (read on the dates shown):")
    out.append("  commercial use: %s; %s [%s]" % (t["commercial_use"]["allowed"], t["commercial_use"]["summary"], "; ".join(src_text(s) for s in t["commercial_use"]["sources"])))
    out.append("  training licence: on what you send %s, on what comes back %s; %s [%s]" % (t["training_licence"]["inputs"], t["training_licence"]["outputs"],
                                                                                         t["training_licence"]["summary"], "; ".join(src_text(s) for s in t["training_licence"]["sources"])))
    out.append("  opt-out: %s; %s [%s]" % (t["opt_out"]["available"], t["opt_out"]["procedure"], "; ".join(src_text(s) for s in t["opt_out"]["sources"])))
    out.append("  children's content: %s [%s]" % (t["children_content"]["summary"], "; ".join(src_text(s) for s in t["children_content"]["sources"])))
    out.append("  disclosure: %s; %s [%s]" % (t["required_disclosure"]["required"], t["required_disclosure"]["summary"], "; ".join(src_text(s) for s in t["required_disclosure"]["sources"])))
    d = g["rights_decision"]
    out.append("rights decision: %s (decided %s)" % (d["decision"], d["decided_on"]))
    for c in d["conditions"]:
        out.append("  condition: %s" % c)
    if not d["conditions"]:
        out.append("  no condition")
    out.append("recorded for each item: %s" % ", ".join(g["record_per_item"]))
    out.append("egress: the service receives %s; everything else stays" % ", ".join(g["egress"]["receives"]))
    out.append("a generator describes a service: it makes no call, holds no credential, sets no cap and accepts nothing (the render, the meter and the acceptance are the lead's and yours)")
    for line in out:
        print(esc(line))
    return 0


def cmd_lint(args):
    name, rest = None, []
    while args:
        a = args.pop(0)
        if a == "--name":
            if not args or name is not None:
                raise Usage("usage: qargi generator lint DIR [--name NAME]")
            name = args.pop(0)
        elif a.startswith("-"):
            raise Usage("usage: qargi generator lint DIR [--name NAME]")
        else:
            rest.append(a)
    if len(rest) != 1 or name == "":
        raise Usage("usage: qargi generator lint DIR [--name NAME]")
    found, pack = lint(rest[0], name)
    for f in found:
        print(M.finding_line("FAIL", f))
    if pack and not found:
        for n in notes_of(pack["generator"]):
            print(esc("note generator.json: %s" % n))
    print("generator lint: %s" % ("fail (%d)" % len(found) if found else "ok"))
    sys.stdout.flush()
    if found:
        refuse_invalid("generator lint", name or os.path.basename(os.path.abspath(rest[0])), found[0])
        return 1
    return 0


VERBS = {"list": cmd_list, "show": cmd_show, "lint": cmd_lint}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] not in VERBS:
        sys.stderr.write("usage: qargi generator list | show NAME | lint DIR [--name NAME]\n")
        return 2
    try:
        return VERBS[argv[0]](argv[1:])
    except Usage as e:
        sys.stderr.write("qargi: %s\n" % e)
        return 2


if __name__ == "__main__":
    sys.exit(main())

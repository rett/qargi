#!/usr/bin/env python3
"""Generator packs: a media service described as data. The read-only verbs of `qargi generator` and the one validator of the format. Standard library only.

  generator.py list                      the generator packs of the library (QARGI_CONF/packs/generators/NAME/): name, version, modality, enforced unit,
                                         rights decision, approval, description; for a pack that breaks a rule its approval and its count of findings,
                                         and none of its fields
  generator.py show NAME                 one generator pack: its service, models, enforced unit and worst case, price table (an estimate as of a date,
                                         never a cap), usage report, limits, provenance, terms, rights decision with its conditions, what is recorded
                                         per item and what it receives, with its approval; when it breaks a rule its approval and the findings of the
                                         validator, and none of its fields (exit 1)
  generator.py lint DIR [--name NAME]    the validator on one pack directory (a draft, or a pack before it is shipped): exit 0 when it breaks no rule,
                                         1 when it does (the refusal generator-invalid for the first finding), 2 on a usage error

A generator pack describes one media service (an image, speech, audio or text model behind an API): what it produces, the hosts it is called at, the
unit of its use that the lead's meter counts, how the worst case of a request is computed from its parameters, its list prices (an estimate, never what
a call cost and never a cap), which fields of its answer report usage or cost, its limits, the credential it needs (a reference by name, never a value),
what provenance its output carries, its terms and the rights decision made from them, and which parts of a request it receives. It is not a runtime: it
hosts no agent, so it has no tier and no effort. A generator is a directory in the pack library (packs/generators/NAME), approved by content hash like
a skill; it comes in through `qargi packs seed` (import, seal and link of a generator are a later stage), and it holds generator.json and nothing else.
The format is docs/skills-tools-and-memory/generators.md and the schema lib/generator-schema.json (the subset of JSON Schema lib/medium.py reads).

A pack never holds a credential (credential.credential_ref names one, and a value that looks like a secret is refused anywhere), never sets a cap and
never accepts an output: the validator refuses a key that looks like any of them. The paid call, the cap and the acceptance are the lead's and the
owner's, in later stages; this stage describes services and makes no call, holds no credential and renders nothing.

The verbs read and write nothing of the library, the state or a project, so a member and a coordinator may run them; a member's guard refuses any other
generator verb."""
import json
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import medium as M  # noqa: E402  (the reader of a pack directory, the schema subset, the findings and the approval, which a generator shares)

SCHEMA_FILE = os.path.join(HERE, "generator-schema.json")
SLUG = M.SLUG
MAX_JSON = M.MAX_JSON
Usage = M.Usage
esc = M.esc

# A key anywhere in generator.json that names a credential, a cap or an acceptance. The schema refuses unknown keys anyway; these rules come first, so
# the finding says what the key is and why no generator may hold it. A generator is allowed prices and costs (the price table and the usage report
# are what it is for) and tokens as a unit (max_output_tokens), but not a token as a secret: a key of the secret kind is the one a prefix names
# (access_token, api_token) or a bare token. The only credential words a pack may hold are credential and credential.credential_ref, the name by
# which the trusted side finds a credential.
CREDENTIAL_KEY = re.compile(r"(^|[_-])(api[_-]?keys?|apikeys?|secrets?|passwords?|passwd|credentials?|vault[_-]?ids?|auth|authorization|bearer|cookies?|"
                            r"private[_-]?keys?|access[_-]?keys?)([_-]|$)|^tokens?$|(^|[_-])(access|auth|api|bearer|refresh|id|session|secret|bot)[_-]?tokens?$", re.I)
CAP_KEY = re.compile(r"(^|[_-])(caps?|budgets?|spend|spending|cents|allowance|ceiling)([_-]|$)|^max[_-]?(units|cents|spend)$", re.I)
ACCEPT_KEY = re.compile(r"(^|[_-])(accept\w*|approv\w*)([_-]|$)", re.I)
CREDENTIAL_OK = {"credential", "credential.credential_ref"}      # the paths of the one reference by name
# What looks like a secret: the patterns a medium and a skill are scanned for, and the shapes of a service's own keys (a generator names services, so a key
# of a service is the likeliest thing to be pasted into one)
SECRET_TEXT = re.compile(M.SECRET_TEXT.pattern + r"|\bsk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|xox[abprs]-[A-Za-z0-9-]{10,}")

# The unit a modality may enforce, and what the formula of each unit is, with the fields it needs and the price lines that bound it.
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
    """The keys of generator.json that name a credential, a cap or an acceptance, and the values that look like a secret."""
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
    """A control, bidi or invisible formatting character in a key or a text of the parsed document (an escape in the file hides one from a line scan)."""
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
    """What the schema cannot say, for a document that matches it: the unit, the worst case and the prices agree; the rights decision agrees with the terms."""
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


def lint(root, name=None):
    """(findings, pack): the validator. pack is {generator, files} when generator.json could be read and matched the schema, else None. No finding quotes
    text that looks like a secret."""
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
    with open(SCHEMA_FILE, encoding="utf-8") as f:
        schema = json.load(f)
    found = []
    M.validate(g, schema, schema, "", found)
    for path, msg in found:
        out.append(M.finding("schema", "generator.json", "%s: %s" % (path or "the document", msg)))
    if found or not isinstance(g, dict):
        return out, None
    if g["name"] != name:
        out.append(M.finding("name", "generator.json", "the name is %s, and the pack is %s" % (esc(g["name"]), esc(name))))
    out += rule_findings(g)
    return out, {"generator": g, "files": files}


def no_secret(f):
    """A finding that quotes no text that looks like a secret: the schema check quotes a short value, and a value of a service's key must never be echoed."""
    if SECRET_TEXT.search("%s %s" % (f["file"], f["text"])):
        return M.finding(f["rule"], "generator.json", "(a finding that quotes text that looks like a credential)")
    return f


# ---------------------------------------------------------------------------------------------------------------------------- the verbs

def pack_of(verb, name):
    """The library path of the generator NAME, or None after the message."""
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
        if found:                                 # no field of a pack that breaks a rule is printed: it may be one the secret scan flags
            print("%-24s %-8s %-7s %-6s %-12s %-10s invalid: %d finding%s (qargi generator show %s)" % (n, "?", "?", "?", "?", state, len(found), "" if len(found) == 1 else "s", n))
            continue
        g = pack["generator"]
        print(esc("%-24s %-8s %-7s %-6s %-12s %-10s %s" % (n, g["version"], g["modality"], g["units"]["enforced"], g["rights_decision"]["decision"], state, g["description"])))
    return 0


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
    if found:                                     # the findings, and no field of the pack: its declaration is not the format, and may hold what the
        for f in found:                           # secret scan flags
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
    found, _ = lint(rest[0], name)
    for f in found:
        print(M.finding_line("FAIL", f))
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

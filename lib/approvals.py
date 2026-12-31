"""The class table of the verbs that ask the owner (lib/approvals.json). A verb, class or table that is missing or unreadable means ask."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CLASSES = ("go", "ask", "terminal", "lead")
ORDER = ("terminal", "ask", "lead", "go")                            # from the class that asks most
KEYS = {"schema", "about", "always", "verbs", "reads", "unclassed"}
SAID = ("say", "go", "lead", "tty_in", "group", "token", "part")
ROW_KEYS = {"class", "group", "why", "undo", "say", "go", "lead", "tty_in", "token", "checks", "part"}


def load(root=None):
    """The table, or None when it cannot be read or is not of its form. Every function below that takes DOC takes that None; looser and added need two tables."""
    try:
        with open(os.path.join(root or HERE, "approvals.json"), "rb") as f:
            return parse(f.read())
    except OSError:
        return None


def parse(data):
    try:
        doc = json.loads(data.decode("utf-8"))
        ids = [g["id"] for g in doc["always"]]
        ok = doc["schema"] == 1 and all(isinstance(g["say"], str) and isinstance(g["why"], str) for g in doc["always"])
        ok = ok and all(isinstance(r, dict) and r.get("group") in [None] + ids for r in doc["verbs"].values())
        ok = ok and all(isinstance(doc[k], list) and all(isinstance(v, str) for v in doc[k]) for k in ("reads", "unclassed"))
        ok = ok and all(isinstance(c, str) for r in doc["verbs"].values() for c in r.get("checks", []))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return doc if ok else None


def class_of(doc, verb):
    if verb in (doc or {}).get("reads", ()):
        return "go"
    c = ((doc or {}).get("verbs", {}).get(verb) or {}).get("class")
    return c if c in CLASSES else "ask"


def looser(old, new):
    """What the table NEW asks less than OLD, one text each. What cannot be compared counts too."""
    if set(new) - KEYS or any(set(r) - ROW_KEYS or r.get("class") not in CLASSES for r in new["verbs"].values()):
        return ["it has a class or a key that this version does not know"]
    rows, places = new["verbs"], set(new["verbs"]) | set(new["reads"]) | set(new["unclassed"])
    say = {g["id"]: g["say"] for g in new["always"]}
    out = ["the entry %s of what is always asked is %s" % (g["id"], "worded otherwise" if g["id"] in say else "gone") for g in old["always"] if say.get(g["id"]) != g["say"]]

    def rank(doc, verb):
        return ORDER.index(class_of(doc, verb))
    for verb in list(old["verbs"]) + old["reads"] + old["unclassed"]:
        a, b = old["verbs"].get(verb), rows.get(verb)
        if verb not in places or a and not b and rank(new, verb) <= rank(old, verb) < ORDER.index("go"):
            out.append("%s left the table" % verb)
        elif rank(new, verb) > rank(old, verb) or not a and b and b.get("go") and class_of(old, verb) != "go":
            out.append("%s asks less" % verb)
        elif a and b:
            other = [k for k in SAID if a.get(k) != b.get(k)] + ["checks"] * bool(set(a.get("checks", [])) - set(b.get("checks", [])))
            if other:
                out.append("%s differs in %s" % (verb, ", ".join(other)))
    return out


def added(old, new):
    have = set(old["verbs"]) | set(old["reads"]) | set(old["unclassed"])
    out = []
    for v, r in new["verbs"].items():
        said = r.get("say") if class_of(new, v) == "go" else r.get("go")
        if v not in have and (class_of(new, v) == "go" or said):
            out.append("%s (%s)" % (v, said or "it says nothing of itself"))
    return out + ["%s (reading and checking)" % v for v in new["reads"] if v not in have]


def _says(doc, pick):
    out = []
    for verb, row in (doc or {}).get("verbs", {}).items():
        text = pick(class_of(doc, verb), row)
        if text and text not in out:
            out.append(text)
    return out


def runs(doc):
    return (["reading and checking"] if doc and doc["reads"] else []) + _says(doc, lambda c, r: r.get("say") if c == "go" else r.get("go"))


def lead_asks(doc):
    return _says(doc, lambda c, r: r.get("lead"))


def at_terminal(doc):
    return [v for v in (doc or {}).get("verbs", {}) if class_of(doc, v) == "terminal"]


def still_asked(doc):
    return _says(doc, lambda c, r: r.get("say") if c == "ask" and not r.get("group") else None)


def always(doc):
    return [g["say"] for g in (doc or {}).get("always", [])]


def topic(doc):
    if doc is None:
        return ["The class table (lib/approvals.json) could not be read: every verb that takes a plan is asked."]
    rows = doc["verbs"]
    out = ["Without the owner's words, when the checks pass: %s." % "; ".join(runs(doc)),
           "Of these, %s print a plan first and apply with its token alone (--plan TOKEN): a changed plan and a member run are refused." % ", ".join(v for v, r in rows.items() if r.get("token")),
           "Asked each time, and no stored rule shortens this list (the verbs of an entry are those that take the owner's words for it):"]
    for g in doc["always"]:
        verbs = [v + (" (%s)" % r["part"] if r.get("part") else "") for v, r in rows.items() if r.get("group") == g["id"] and class_of(doc, v) == "ask"]
        out.append("%s, because %s%s." % (g["say"][0].upper() + g["say"][1:], g["why"], ": " + ", ".join(verbs) if verbs else ""))
    rest = [v for v, r in rows.items() if not r.get("group") and class_of(doc, v) == "ask"]
    out.append("Asked by the verb in this version, though not on that list: %s." % ", ".join(rest))
    out.append("On the list, but not asked by the verb yet, so the lead asks before it runs one: %s." % "; ".join(
        "%s (%s)" % (say, ", ".join(v for v, r in rows.items() if r.get("lead") == say)) for say in lead_asks(doc)))
    out.append("The person's own, at a terminal: %s (prefs set and unset only for a change that asks less). %s read the answer from the file QARGI_TTY_IN names when that is set, "
               "so an answer they took does not show that a person typed it: a lead never sets it." % (", ".join(at_terminal(doc)), ", ".join(v for v, r in rows.items() if r.get("tty_in"))))
    out.append("Not classed, so not declared free, though the verb asks for no words: %s." % ", ".join(doc["unclassed"]))
    out.append("What no line names is not declared free: ask when it changes something others use or cannot be taken back. Where two lines meet, what is asked each time wins.")
    return out

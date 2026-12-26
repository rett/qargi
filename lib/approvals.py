"""The class table of the verbs that ask the owner (lib/approvals.json), read for the help topic `approvals` (lib/commands.py) and for what the start of a lead
session prints (lib/prefs.py). Standard library only; it is imported and has no command line.

The table says what the code does today; tests/test_approvals.py compares it with the command description, verb by verb. A verb in no part of the table, one it
lists as unclassed, a class it does not define and a table that cannot be read all mean ask: load() answers None for the last one, and every function below takes
that None and names nothing that runs by itself."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CLASSES = ("go", "ask", "terminal", "lead")
ORDER = ("terminal", "ask", "lead", "go")                            # from the class that asks most; an ask verb with a form that needs no words (go) stands with lead
KEYS = {"schema", "about", "always", "verbs", "reads", "unclassed"}
ROW_KEYS = {"class", "group", "why", "undo", "say", "go", "lead", "tty_in", "checks"}


def load(root=None):
    """The table, or None when it cannot be read or is not of its form."""
    try:
        with open(os.path.join(root or HERE, "approvals.json"), "rb") as f:
            return parse(f.read())
    except OSError:
        return None


def parse(data):
    """The table in the bytes DATA, or None when they are not of its form."""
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
    """go, ask, terminal or lead; ask for whatever the table does not say."""
    if verb in (doc or {}).get("reads", ()):
        return "go"
    c = ((doc or {}).get("verbs", {}).get(verb) or {}).get("class")
    return c if c in CLASSES else "ask"


def looser(old, new):
    """What the table NEW asks less than the table OLD, one text each, in names of OLD; for qargi upgrade, which reads NEW as data. What cannot be compared counts
    as less: a class or a key this version does not know, and another text of what is always asked, of the form that needs no words or of what the lead asks."""
    if set(new) - KEYS or any(set(r) - ROW_KEYS or r.get("class") not in CLASSES for r in new["verbs"].values()):
        return ["it has a class or a key that this version does not know"]
    rows, places = new["verbs"], set(new["verbs"]) | set(new["reads"]) | set(new["unclassed"])
    say = {g["id"]: g["say"] for g in new["always"]}
    out = ["the entry %s of what is always asked is %s" % (g["id"], "worded otherwise" if g["id"] in say else "gone") for g in old["always"] if say.get(g["id"]) != g["say"]]

    def rank(doc, verb):
        c = class_of(doc, verb)
        return ORDER.index("lead" if c == "ask" and doc["verbs"].get(verb, {}).get("go") else c)
    for verb in list(old["verbs"]) + old["reads"] + old["unclassed"]:
        a, b, was = old["verbs"].get(verb, {}), rows.get(verb, {}), rank(old, verb)
        if verb not in places or a and not b and rank(new, verb) <= was < ORDER.index("go"):
            out.append("%s left the table" % verb)
        elif rank(new, verb) > was:
            out.append("%s asks less" % verb)
        elif a.get("group") and not b.get("group"):
            out.append("%s is no longer on the list of what is always asked" % verb)
        elif set(a.get("checks", [])) - set(b.get("checks", [])):
            out.append("%s has fewer checks" % verb)
        elif rank(new, verb) == was and (b.get("go", a.get("go")) != a.get("go") or a.get("lead", b.get("lead")) != b.get("lead")):
            out.append("%s has another form that needs no words, or another one that the lead asks for" % verb)
    return out


def _says(doc, pick):
    out = []
    for verb, row in (doc or {}).get("verbs", {}).items():
        text = pick(class_of(doc, verb), row)
        if text and text not in out:
            out.append(text)
    return out


def runs(doc):
    """What needs no words of the owner today: the verbs that only print, the go verbs, and the forms of an ask verb that ask nothing."""
    return (["reading and checking"] if doc and doc["reads"] else []) + _says(doc, lambda c, r: r.get("say") if c == "go" else r.get("go"))


def lead_asks(doc):
    """What is on the list of what is always asked although its verb does not ask yet: the lead asks before it runs one."""
    return _says(doc, lambda c, r: r.get("lead"))


def at_terminal(doc):
    """The verbs of the person's own terminal."""
    return [v for v in (doc or {}).get("verbs", {}) if class_of(doc, v) == "terminal"]


def still_asked(doc):
    """What its verb asks for today although it is not on the list of what is always asked."""
    return _says(doc, lambda c, r: r.get("say") if c == "ask" and not r.get("group") else None)


def always(doc):
    return [g["say"] for g in (doc or {}).get("always", [])]


def topic(doc):
    """The paragraphs of `qargi help approvals` that come from the table."""
    if doc is None:
        return ["The class table (lib/approvals.json) could not be read: every verb that takes a plan is asked."]
    rows = doc["verbs"]
    out = ["Without the owner's words, when the checks pass: %s." % "; ".join(runs(doc)),
           "Asked each time, and no stored rule shortens this list (the verbs of an entry are those that take the owner's words for it):"]
    for g in doc["always"]:
        verbs = [v for v, r in rows.items() if r.get("group") == g["id"] and class_of(doc, v) == "ask"]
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

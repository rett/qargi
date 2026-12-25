"""The class table of the verbs that ask the owner (lib/approvals.json), read for the help topic `approvals` (lib/commands.py) and for what the start of a lead
session prints (lib/prefs.py). Standard library only; it is imported and has no command line.

The table says what the code does today; tests/test_approvals.py compares it with the command description and with the verbs only a terminal runs. A verb with
no row, a class the table does not define and a table that cannot be read all mean ask: load() answers None for the last one, and every function below takes
that None and names nothing that runs by itself."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
CLASSES = ("go", "ask", "terminal")


def load(root=None):
    """The table, or None when it cannot be read or is not of its form."""
    try:
        with open(os.path.join(root or HERE, "approvals.json"), encoding="utf-8") as f:
            doc = json.load(f)
        ids = [g["id"] for g in doc["always"]]
        ok = doc["schema"] == 1 and all(isinstance(g["say"], str) and isinstance(g["why"], str) for g in doc["always"])
        ok = ok and all(isinstance(r, dict) and r.get("group") in [None] + ids for r in doc["verbs"].values())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return doc if ok else None


def class_of(doc, verb):
    """go, ask or terminal; ask for whatever the table does not say."""
    c = ((doc or {}).get("verbs", {}).get(verb) or {}).get("class")
    return c if c in CLASSES else "ask"


def _says(doc, pick):
    out = []
    for verb, row in (doc or {}).get("verbs", {}).items():
        text = pick(class_of(doc, verb), row)
        if text and text not in out:
            out.append(text)
    return out


def runs(doc):
    """What needs no words of the owner today: the go verbs, and the forms of an ask verb that ask nothing."""
    return _says(doc, lambda c, r: r.get("say") if c == "go" else r.get("go"))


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
           "Asked each time, and no stored rule shortens this list (the verbs of an entry are those that take --approved for it):"]
    for g in doc["always"]:
        verbs = [v for v, r in rows.items() if r.get("group") == g["id"] and class_of(doc, v) == "ask"]
        out.append("%s, because %s%s." % (g["say"][0].upper() + g["say"][1:], g["why"], ": " + ", ".join(verbs) if verbs else ""))
    rest = [v for v, r in rows.items() if not r.get("group") and class_of(doc, v) == "ask"]
    out.append("Asked by the verb in this version, though not on that list: %s." % ", ".join(rest))
    out.append("The person's own, at a terminal: %s (prefs set and unset only for a change that asks less)."
               % ", ".join(v for v in rows if class_of(doc, v) == "terminal"))
    out.append("A verb that takes --approved and has no row in the table is asked too; one that takes none needs no words.")
    return out

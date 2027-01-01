"""The owner's rule `always_ask` (docs/flow/owner-rules.md): bin/qargi calls main() with the command line before any verb runs. A
member's run is not judged here: its guard and the verbs refuse it.

Prints the words of the command line to run, NUL-separated. Exit 0: go on; else the refusal is on standard error."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import approvals
import commands as C
import help
import prefs
import procenv
import refusal

# the verbs that without a --plan change nothing, each with the options that act at once
PLANS = {"backlog done": (), "branch prune": ("--agents",), "upstream sync": ()}
OWN_JSON = ("campaign", "flow", "medium", "artifact", "generator", "render", "gate", "secret-scan", "owner", "history", "report", "suite", "try")     # bin/qargi runs these before its --json wrapper


def verb_of(words):
    spec = C.COMMANDS.get(words[0]) if words else None
    if spec is None:
        return None
    verbs = spec.get("verbs")
    if isinstance(verbs, dict):
        if len(words) < 2 or words[1] not in verbs:
            return None
        name, opts, n = " ".join(words[:2]), verbs[words[1]].get("opts", ()), 2
        more = C.ACTOR_WORDS.get((words[0], words[1]), ())
    else:
        name, opts, n, more = words[0], spec.get("opts", ()), 1, C.ACTOR_WORDS.get((words[0], ""), ())
    act = help.action_word(words[n:], more, opts)
    if act:
        name = "%s %s" % (name, act)
    return name, {o["flag"]: o for o in opts}, n


def gated(table, verb):
    if verb in (table or {}).get("reads", ()):
        return False
    row = (table or {}).get("verbs", {}).get(verb)
    if row is None:
        return True
    return approvals.class_of(table, verb) in ("go", "lead") or bool(row.get("go") or row.get("lead"))


def options(words, opts):
    """({option: its last value, or True}, the places of --approved with its value)"""
    got, places, i = {}, [], 0
    while i < len(words) and words[i] != "--":
        flag, eq, value = words[i].partition("=") if words[i].startswith("--") else (words[i], "", "")
        takes = flag in ("--approved", "--plan") or (opts.get(flag) or {}).get("arg")
        if flag.startswith("-"):
            n = 2 if takes and not eq else 1
            got[flag] = value if eq else (words[i + 1] if i + 1 < len(words) else "") if takes else True
            if flag == "--approved":
                places += range(i, min(i + n, len(words)))
            i += n
        else:
            i += 1
    return got, places


def projects(words, got):
    """The projects whose lists count. A project too many asks more, never less."""
    names = set(prefs.stored())
    said = [w for w in words + [v for v in got.values() if isinstance(v, str)] if w]
    named = {n for n in names for w in said if w == n or w.startswith(n + "-")}
    runs = help._registry()
    for w in said:
        row = runs.get(os.path.realpath(w)) or next((r for p, r in runs.items() if os.path.basename(p) == w), None)
        if row and row.get("project") in names:
            named.add(row["project"])
    out = []
    for n in [None] + sorted(named):
        out += [p for p in prefs.holding(n) if p not in out]
    return out


def asked(verb, words, got):
    """(from where the owner's rule names the verb, "" for not at all; what is not understood)"""
    rules, bad = prefs.effective(projects(words, got)), []
    files = [prefs.file_of()] + [prefs.file_of(p) for p in projects(words, got)]
    for path in files:
        doc, problem = prefs.load(path)
        if doc is None:
            bad.append("the rules file %s %s" % (path, problem))
        elif "always_ask" in doc["values"] and not isinstance(doc["values"]["always_ask"]["value"], list):
            bad.append("always_ask of %s holds no list" % path)
    return next((frm for w, frm, _ in rules["lists"]["always_ask"] if w == verb), ""), bad


def judge(words):
    """The command line to run; raises prefs.Refused."""
    env = os.environ
    found = verb_of(words)
    if found is None or words[0] == "hook" or any(w in ("-h", "--help") for w in words[1:3]) or prefs.in_member():
        return words
    verb, opts, n = found
    got, places = options(words[n:], opts)
    if "--json" in got and words[0] not in OWN_JSON and not env.get("QARGI_NO_JSON_WRAP"):          # lib/jsonplan.py runs this call again without it, and that one is judged
        return words
    if verb in prefs.OWN_KEY or not gated(approvals.load(), verb):          # feature finish and upgrade have a rule of their own and judge an unreadable file themselves
        return words
    frm, bad = asked(verb, words[n:], got)
    if not frm and not bad:
        return words
    approved = got.get("--approved")
    if isinstance(approved, str) and approved.strip():
        if "--approved" in opts and "--plan" in got:
            return words
        procenv.audit("always-ask", " ".join(words[:n] + [w for i, w in enumerate(words[n:]) if i not in places])[:300], approved=approved)
        return words[:n] + [w for i, w in enumerate(words[n:]) if i not in places]
    if "--dry-run" in got or verb in PLANS and "--plan" not in got and not any(o in got for o in PLANS[verb]):
        return words
    after = ["  always_ask names %s (%s)" % (verb, frm)] if frm else ["  not understood, so any verb could be on the list: %s; correct or remove it" % b for b in bad]
    raise prefs.Refused("always-ask", [("verb", verb)], after)


def main(argv):
    try:
        words = judge(list(argv))
    except prefs.Refused as e:
        rc = refusal.refuse("always-ask", e.pairs, verb=dict(e.pairs)["verb"])
        for line in e.after:
            print(line, file=sys.stderr)
        return rc
    except Exception as e:  # a rule that cannot be asked is not passed over
        print("qargi: whether the owner's rule always_ask names this verb could not be told (%s: %s); nothing was run" % (type(e).__name__, ascii(str(e))[:200]), file=sys.stderr)
        return 1
    sys.stdout.buffer.write(b"".join(os.fsencode(w) + b"\0" for w in words))
    return 0

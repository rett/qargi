"""The owner's rule `always_ask` at the one place every verb passes: bin/qargi calls main() with the command line before any verb runs, when a rules file holds the
key or cannot be read (docs/flow/owner-rules.md). The verbs of the list that would run without the owner's words, in whole or in a form (gated), are refused without
them (always-ask). It is here and not in lib/lib.sh because the verbs that python runs never read that file, and a verb that is new could forget a call.

With the words (--approved) a call goes on. The option is taken out unless the verb takes it and a --plan is given: the words are then an audit line of their own
(always-ask), and the verb reads the command line it knows. A call of a verb that shows its plan first (PLANS) passes without words until it has a --plan, and so do
a dry run and a request for help. A member's run is not judged here: its guard and the verbs refuse it.

Prints, on standard output, the words of the command line to run, NUL-separated. Exit 0: go on; else the refusal is on standard error."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import approvals  # noqa: E402
import commands as C  # noqa: E402
import help  # noqa: E402
import prefs  # noqa: E402
import procenv  # noqa: E402
import refusal  # noqa: E402

# the verbs that without a --plan print their plan and change nothing; a form that acts at once is named: the option that asks for it
PLANS = {"backlog done": (), "branch prune": ("--agents",), "upstream sync": ()}
OWN_JSON = ("campaign", "flow", "medium", "artifact", "generator", "render", "gate", "secret-scan", "owner", "history", "report", "suite")     # bin/qargi runs these before its --json wrapper


def verb_of(words):
    """(the verb as the class table names it, its options, how many words it has), or None for a command line that names none."""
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
    act = help.action_word(words[n:], more, opts)                          # the form of a verb that reads which writes, wherever the word is: a row of its own
    if act:
        name = "%s %s" % (name, act)
    return name, {o["flag"]: o for o in opts}, n


def gated(table, verb):
    """Does the verb run without the owner's words, in whole or in a form? One that only reads does not count, one that the table does not name does; one of the terminal and one that asks for every form asks by itself."""
    if verb in (table or {}).get("reads", ()):
        return False
    row = (table or {}).get("verbs", {}).get(verb)
    if row is None:
        return True
    return approvals.class_of(table, verb) in ("go", "lead") or bool(row.get("go") or row.get("lead"))


def options(words, opts):
    """({option: its last value, or True}, the places of --approved with its value): the words up to a --, read with the options that the verb describes."""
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
    """The projects whose lists count: those the command line names (a project, one of its roles or features by a word that begins with its name, a run of it), and
    those that hold their repository or the current directory. A project too many asks more, never less."""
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
    """(from where the owner's rule names the verb, "" for not at all, what is not understood). A file or a list that cannot be read could name it."""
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
    """The command line to run, or a refusal (prefs.Refused)."""
    env = os.environ
    found = verb_of(words)
    if found is None or words[0] == "hook" or any(w in ("-h", "--help") for w in words[1:3]) or prefs.in_member():
        return words
    verb, opts, n = found
    got, places = options(words[n:], opts)
    if "--json" in got and words[0] not in OWN_JSON and not env.get("QARGI_NO_JSON_WRAP"):          # lib/jsonplan.py runs this call again without it, and that one is judged
        return words
    if verb in prefs.OWN_KEY or not gated(approvals.load(), verb):          # feature finish and upgrade have a rule of their own and judge a file that cannot be read themselves
        return words
    frm, bad = asked(verb, words[n:], got)
    if not frm and not bad:
        return words
    approved = got.get("--approved")
    if isinstance(approved, str) and approved.strip():
        if "--approved" in opts and "--plan" in got:
            return words                                                   # the verb's own words, which it records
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
    except Exception as e:  # noqa: BLE001  a rule that cannot be asked is not passed over
        print("qargi: whether the owner's rule always_ask names this verb could not be told (%s: %s); nothing was run" % (type(e).__name__, ascii(str(e))[:200]), file=sys.stderr)
        return 1
    sys.stdout.buffer.write(b"".join(os.fsencode(w) + b"\0" for w in words))
    return 0

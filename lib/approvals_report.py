#!/usr/bin/env python3
"""What was asked of the owner and what was not, counted from the audit log. Read only: it writes nothing, and it never prints the owner's words nor a hash of them.

  approvals_report.py approvals [--days N] [--project P] [--json]    qargi report approvals
  approvals_report.py status PROJECT                                 the lines `rules` and `no words` of qargi lead status

The audit log ($QARGI_STATE/audit.log) has one JSON object a line: ts, verb, detail, asked, approved. The words of a line are `approved`, else `asked`. The log is a
record that whoever writes it, or imports an archive, can add to: the counts are no proof of consent, and no verb decides from them.

docs/flow/owner-rules.md says what each count means. Exit status: 0, also with no log; 1 when the log cannot be read; 2 usage; 70 a document that breaks its kind."""
import argparse
import calendar
import glob
import json
import os
import re
import stat
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import approvals  # noqa: E402
import history as H  # noqa: E402
import paths  # noqa: E402

KIND = "qargi-report-approvals"
DAYS, MAX_DAYS = 30, 3650
ONE_CALL = 60                         # seconds: the lines of one call carry the same words, so sooner is no repeat
MANY = 5                              # repeats that make a verb a candidate, when they are at least half of its lines with words
TAIL = 4 << 20
NAMED = 5
STATUS_DAYS = 7                       # when no start of a session is recorded
VERB = re.compile(r"[A-Za-z][A-Za-z0-9:._-]{0,79}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")
TIME = re.compile(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)Z")
SECOND = re.compile(r": (stopped, the checkout is at |git did not move the checkout, )")
END = re.compile(r", (?:by qargi's rule|((?:begun )?with the owner's words(?: for a finish without a review)?, unmet [a-z]+(?:,[a-z]+)*))\Z")
# where the detail names the project, for the verbs that do not write project=NAME: the first word, or the word at this place
FIRST = ("feature:", "history:", "release:", "branch:", "project:", "backlog:", "upstream:", "ref:", "verify:", "marshal:", "provider:enable", "provider:disable", "provider:set-option",
         "provider:unset-option", "lead-", "credential-", "canon-apply", "packs-apply-", "packs-link", "packs-unlink", "packs-archive-unmanaged")
AT = {"provider:accept": 2, "provider:accept-reads": 2, "provider:accept-no-sandbox": 2, "provider:accept-exec": 2, "provider:accept-exec-clear": 2, "marshal:signers": 1}
NOT_MEASURED = (
    "how often a question was put, and whether its first option was taken: qargi never sees the questions",
    "whether an answer changed the work",
    "what was done outside qargi's verbs, such as a push with git",
)


class Unread(Exception):
    """The log cannot be read; the text says why."""


def stamp(text):
    m = TIME.fullmatch(text) if isinstance(text, str) else None
    try:
        return calendar.timegm(time.strptime(text, "%Y-%m-%dT%H:%M:%SZ")) if m else None
    except (ValueError, OverflowError):
        return None


def utc(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def lines_of(path, tail=None):
    """(number, bytes) of each line that is not blank. With tail only the whole lines of the last TAIL bytes, after a first item (0, whether something was left out).
    No file is no line. Raises Unread."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY | os.O_CLOEXEC)
    except FileNotFoundError:
        if os.path.islink(path):
            raise Unread("it is a link to a file that is not there")
        if tail:
            yield 0, False
        return
    except OSError:
        raise Unread("it cannot be opened")
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise Unread("it is no regular file")
    with os.fdopen(fd, "rb") as f:
        left = st.st_size
        try:
            if tail:
                cut = left > tail
                if cut:
                    f.seek(left - tail - 1)
                    left = tail + 1 - len(f.readline(tail + 1))         # from one byte earlier, so a line that starts at the cut is kept
                yield 0, cut
            n = 0
            while left > 0:
                raw = f.readline(left)
                if not raw:
                    break
                left -= len(raw)
                n += 1
                if raw.strip():
                    yield n, raw
        except OSError:
            raise Unread("a read of it failed")


def parse(raw):
    """The object of an audit line with `at` (seconds since the epoch), or None for a damaged one."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(doc, dict) or not all(isinstance(doc.get(k, ""), str) for k in ("detail", "asked", "approved")):
        return None
    doc["at"] = stamp(doc.get("ts"))
    return doc if doc["at"] is not None and isinstance(doc.get("verb"), str) and VERB.fullmatch(doc["verb"]) else None


def words_of(doc):
    return " ".join((doc.get("approved") or doc.get("asked") or "").split())


def project_of(doc):
    detail, verb = [w.rstrip(":") for w in doc.get("detail", "").split(None, 3)[:3]], doc["verb"]
    for w in detail:
        if w.startswith("project="):
            return w[8:] if H.PROJECT_RE.match(w[8:]) else None
    at = AT.get(verb, 0 if verb.startswith(FIRST) else None)
    return detail[at] if at is not None and len(detail) > at and H.PROJECT_RE.match(detail[at]) else None


def worded(doc):
    """Whether the owner's words began or completed the finish of the line: a completion by the plan token alone has none of its own."""
    end = END.search(doc.get("detail", ""))
    return bool(words_of(doc)) or bool(end and (end[1] or "").startswith("begun "))


def fact(doc, name):
    """The word after NAME in the line of a finish (`P FEATURE merge SHA ... suite-run ID ...`), or None."""
    text = doc.get("detail", "")
    end, detail = END.search(text), text.split()
    if not end or (end[1] or "").startswith("with ") != bool(words_of(doc)) or name not in detail[2:-1]:
        return None
    word = detail[detail.index(name, 2) + 1].rstrip(",")
    return None if word == "unknown" else word


def why(finishes):
    """The field `asked` of the kind."""
    of = [f for f in finishes if worded(f)]
    unmet = [(fact(f, "unmet") or "").split(",") for f in of]
    ids = [i for u in unmet for i in u if i not in ("", "none")]
    return {"unmet": [{"condition": i, "finishes": ids.count(i)} for i in sorted(set(ids), key=lambda i: (-ids.count(i), i))], "all_met": unmet.count(["none"]),
            "no_sign_off": sum(fact(f, "review") == "none" for f in of), "without_review": sum(" for a finish without a review, unmet " in (END.search(f["detail"]) or ("",))[0] for f in of),
            "sign_off_unknown": sum(fact(f, "review") is None and fact(f, "unmet") is not None for f in of), "not_said": unmet.count([""])}


FINISH_LINES = ("feature:finish", "feature:finish-begin", "feature:finish-dropped")


class Finishes:
    """done: the lines of the finishes; open: {(project, feature): begin line} of those not completed. take() wants them in order and says whether a line is a finish."""

    def __init__(self):
        self.done, self.open, self.merges = [], {}, set()

    def take(self, doc):
        detail = doc.get("detail", "").split()
        key = (project_of(doc), detail[1] if len(detail) > 1 and NAME.fullmatch(detail[1]) else "?")
        if doc["verb"] == "feature:finish-begin":
            self.open[key] = doc
            return False
        self.open.pop(key, None)
        if doc["verb"] == "feature:finish-dropped":
            return False
        merge = fact(doc, "merge")
        if merge and (key, merge) in self.merges:                       # a finish killed after its line, before it marked it written, writes it again
            return False
        self.merges.add((key, merge))
        self.done.append(dict(doc, project=key[0], feature=key[1]))
        return True


def waited(finishes, project, state):
    """(the seconds from the passing suite run to each finish, how many have none that can be told)"""
    try:
        entries = [e for e in H.read(project, state, warn=False)[0] if e["entry_kind"] == "suite" and e.get("result") == "pass" and e.get("verb") == "feature verify"] if project else []
    except (H.HistoryError, OSError):
        entries = []
    out = []
    for f in finishes:
        run = fact(f, "suite-run")
        mine = [stamp(e.get("time")) for e in entries if (e["id"] == run if run else e.get("name") == f["feature"])]
        mine = [t for t in mine if t is not None and t <= f["at"]]
        if mine:
            out.append(f["at"] - max(mine))
    return sorted(out), len(finishes) - len(out)


def class_name(table, verb):
    known = set((table or {}).get("verbs", ())) | set((table or {}).get("reads", ()))
    return next((n for n in (verb.replace(":", " "), verb.replace("-", " ", 1)) if n in known), None)


def report(days=DAYS, project=None, state=None, now=None):
    state = state or paths.state()
    now = int(time.time() if now is None else now)
    since, path = now - days * 86400, os.path.join(state, "audit.log")
    rows, last, fin = {}, {}, Finishes()
    total, damaged, bad, unnamed, second, starts = 0, 0, [], 0, 0, None
    for n, raw in lines_of(path):
        total += 1
        doc = parse(raw)
        if doc is None:
            damaged += 1
            bad += [n] * (len(bad) < 20)
            continue
        starts = starts or doc["ts"]
        words, again = words_of(doc), False
        if words and doc["verb"] != "feature:finish-begin":             # the line that completes the finish has the same words
            again = words in last and doc["at"] - last[words] >= ONE_CALL and doc.get("nested") is not True
            last[words] = doc["at"]
        named = project_of(doc)
        mine = doc["at"] >= since and (project is None or named == project)
        if doc["verb"] in FINISH_LINES and not fin.take(doc) or doc["verb"] == "upgrade" and SECOND.search(doc.get("detail", "")):
            second += mine and doc["verb"] == "upgrade"
            continue
        if doc["at"] >= since and named is None:
            unnamed += 1
        if mine:
            row = rows.setdefault((doc["verb"], named), {"verb": doc["verb"], "project": named, "lines": 0, "with_words": 0, "repeated": 0, "without_words": 0})
            row["lines"] += 1
            row["with_words" if words or doc["verb"] == "feature:finish" and worded(doc) else "without_words"] += 1
            row["repeated"] += again
    ours = [f for f in fin.done if f["at"] >= since and (project is None or f["project"] == project)]
    begun = [k[0] for k, d in fin.open.items() if d["at"] >= since and (project is None or k[0] == project)]
    finishes = []
    for p in sorted({f["project"] for f in ours} | set(begun), key=lambda p: p or ""):
        of = [f for f in ours if f["project"] == p]
        took, none = waited(of, p, state)
        finishes.append({"project": p, "with_words": sum(worded(f) for f in of), "without_words": sum(not worded(f) for f in of), "not_completed": begun.count(p),
                         "timed": len(took), "median_seconds": took[(len(took) - 1) // 2] if took else None, "longest_seconds": took[-1] if took else None, "no_suite_run": none, "asked": why(of)})
    table, candidates = approvals.load(), []
    for verb in sorted({v for v, _ in rows}):
        have = [r for (v, _), r in rows.items() if v == verb]
        with_words, repeated = sum(r["with_words"] for r in have), sum(r["repeated"] for r in have)
        name = class_name(table, verb)
        if repeated >= MANY and 2 * repeated >= with_words and not (name and approvals.class_of(table, name) == "go"):
            row = (table or {}).get("verbs", {}).get(name) or {}
            candidates.append({"verb": verb, "with_words": with_words, "repeated": repeated, "class": approvals.class_of(table, name) if name else None, "always": bool(row.get("group"))})
    rotated = sorted(H.vis(os.path.basename(f)) for g in (".", "-") for f in glob.glob(glob.escape(path) + g + "*") if not f.endswith(".lock"))
    return {"days": days, "since": utc(since), "until": utc(now), "project": project,
            "log": {"link": os.path.islink(path), "lines": total, "damaged": damaged, "damaged_at": bad, "starts": starts, "not_read": rotated},
            "rows": [rows[k] for k in sorted(rows, key=lambda k: (k[0], k[1] or ""))], "no_project": unnamed, "second_lines": second,
            "finishes": finishes, "candidates": candidates, "not_measured": list(NOT_MEASURED)}


def count(n, one, many=None):
    return "%d %s" % (n, one if n == 1 else many or one + "s")


def some(items):
    return ", ".join(str(i) for i in items[:NAMED]) + (", +%d more" % (len(items) - NAMED) if len(items) > NAMED else "")


def length(seconds):
    m = (seconds + 30) // 60
    return "%d min" % m if m < 60 else "%d h %02d min" % divmod(m, 60)


def text(d):
    log = d["log"]
    out = ["approvals in the audit log, %s to %s (%s)%s" % (d["since"], d["until"], count(d["days"], "day"), ", project %s" % d["project"] if d["project"] else ""), ""]
    if d["rows"]:
        table = [("VERB", "PROJECT", "LINES", "WITH WORDS", "REPEATED", "WITHOUT")]
        table += [(r["verb"], r["project"] or "-", str(r["lines"]), str(r["with_words"]), str(r["repeated"]), str(r["without_words"])) for r in d["rows"]]
        wide = [max(len(r[i]) for r in table) for i in range(6)]
        out += ["  ".join(c.ljust(w) if i < 2 else c.rjust(w) for i, (c, w) in enumerate(zip(r, wide))) for r in table]
        out += ["", "A line is not a call: a verb can write several. REPEATED: the same words were in an earlier line, a minute or more before."]
    else:
        out.append("no line of a verb in this time")
    if d["project"] and d["no_project"]:
        out.append("%s no project and %s not in the table." % (count(d["no_project"], "line names", "lines name"), "is" if d["no_project"] == 1 else "are"))
    if d["second_lines"]:
        out.append("%s of an upgrade that did not go through: not counted." % count(d["second_lines"], "second line"))
    for f in d["finishes"]:
        out += ["", "feature finish%s: %d without words, %d with words" % (" of %s" % f["project"] if f["project"] else "", f["without_words"], f["with_words"])
                + ("; %d begun and not completed" % f["not_completed"] if f["not_completed"] else "")]
        a = f["asked"]
        if f["with_words"] > a["not_said"]:
            unknown = "; %d where the line does not say whether there was one" % a["sign_off_unknown"] if a["sign_off_unknown"] else ""
            out.append("  asked for: %s; %s without a sign-off%s%s" % (", ".join(["%s %d" % (u["condition"], u["finishes"]) for u in a["unmet"]] + ["nothing, every condition held %d" % a["all_met"]] * bool(a["all_met"])),
                                                                      a["no_sign_off"], " (%d on words for exactly that)" % a["without_review"] if a["without_review"] else "", unknown))
        if a["not_said"]:
            out.append("  the line of %s does not say what it was asked for" % count(a["not_said"], "finish with words", "finishes with words"))
        if f["timed"]:
            out.append("  from the passing suite run to the finish, at most this long waiting (reviews are in it): median %s, longest %s, over %s"
                       % (length(f["median_seconds"]), length(f["longest_seconds"]), count(f["timed"], "finish", "finishes")))
        if f["no_suite_run"]:
            out.append("  no passing suite run found in the history for %s" % count(f["no_suite_run"], "finish", "finishes"))
    if d["candidates"]:
        out += ["", "Candidates for a change of class, since most of their words repeat (nothing is changed; the owner decides):"]
        for c in d["candidates"]:
            out.append("  %s: %d of %d repeated; %s" % (c["verb"], c["repeated"], c["with_words"], "no row of the class table has this name" if c["class"] is None else
                       "class %s%s" % (c["class"], ", on the list of what is asked each time" if c["always"] else "")))
    notes = []
    if log["damaged"]:
        notes.append("%s of %d cannot be read and %s in no count: line %s" % (count(log["damaged"], "damaged line"), log["lines"], "is" if log["damaged"] == 1 else "are",
                     some(log["damaged_at"] + [None] * (log["damaged"] - len(log["damaged_at"])))))
    if log["link"]:
        notes.append("it is a link; the file it names was read")
    if log["not_read"]:
        notes.append("not read, beside it: %s" % some(log["not_read"]))
    if log["starts"] and log["starts"] > d["since"]:
        notes.append("its first line is of %s: what came before is not in the counts" % log["starts"])
    out += [""] * bool(notes) + ["The log: %s." % n for n in notes]
    return "\n".join(out + ["", "Not measured: %s." % "; ".join(d["not_measured"]), "The log is a record, not a proof of consent: whoever writes it, or imports an archive, can add lines."]) + "\n"


def last_start(project, state, now):
    """(since when, what that time is): the last time the start hook gave a session of the project the owner's rules, else STATUS_DAYS days."""
    try:
        with open(os.path.join(state, "rules-delivered", project + ".json"), encoding="utf-8") as f:
            at = stamp(json.load(f)["at"])
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        at = None
    if at is None or at > now:
        return now - STATUS_DAYS * 86400, "the last %d days, as no start of a session is recorded" % STATUS_DAYS
    return at, "the last recorded start, resume or compaction of a session of %s" % project


def rules_line(project):
    import prefs
    rules, spec = prefs.effective(prefs.holding(project, cwd=False)), prefs.keys()
    said = ["%s: %s%s" % (spec[k]["title"][0].lower() + spec[k]["title"][1:], rules["values"][k][0], "" if spec[k].get("read", True) else " (no verb reads it yet)")
            for k in ("autonomy", "finish", "upgrade")]
    for key, what in (("always_ask", "verb asked in addition"), ("ask_paths", "guarded path")):
        n = len(rules["lists"][key])
        said += [count(n, what, what.replace("verb ", "verbs ").replace("path", "paths"))] * bool(n)
    if rules["defects"]:
        said.append("%d not understood" % len(rules["defects"]))
    return "%s (qargi prefs show --project %s)" % ("; ".join(said), project)


def status(project, state=None, now=None):
    state = state or paths.state()
    now = int(time.time() if now is None else now)
    out = []
    try:
        out.append(("rules", rules_line(project)))
    except Exception:  # noqa: BLE001
        out.append(("rules", "they could not be read (qargi prefs show --project %s): ask before every operation that changes something others use" % project))
    since, what = last_start(project, state, now)
    fin, upgrades, damaged, cut, said = Finishes(), [], 0, [], []
    try:
        for n, raw in lines_of(os.path.join(state, "audit.log"), TAIL):
            if n == 0:
                cut += ["audit log"] * raw
                continue
            doc = parse(raw)
            if doc is None:
                damaged += 1
            elif doc["at"] < since:
                continue
            elif doc["verb"] in FINISH_LINES and project_of(doc) == project:
                fin.take(doc)
            elif doc["verb"] == "upgrade":
                if not SECOND.search(doc.get("detail", "")):
                    upgrades.append(not words_of(doc))
                elif upgrades:
                    upgrades[-1] = False
        names = [f["feature"] for f in fin.done if not worded(f)]
        said.append(count(len(names), "finish", "finishes") + (" (%s)" % some(names[::-1]) if names else ""))
        said.append(count(sum(upgrades), "upgrade"))
        begun = [k[1] for k, d in fin.open.items() if not worded(d)]
        if begun:
            said.append("%s begun and not completed (%s)" % (count(len(begun), "finish", "finishes"), some(begun)))
    except Unread as e:
        said.append("finishes and upgrades unknown, the audit log could not be read (%s)" % e)
    pushes = {}
    try:
        for n, raw in lines_of(os.path.join(state, "ref-journal.jsonl"), TAIL):
            if n == 0:
                cut += ["ref journal"] * raw
                continue
            try:
                doc = json.loads(raw.decode("utf-8"))
                at, verb = stamp(doc["at"]), doc["verb"]
                good = at is not None and isinstance(verb, str) and VERB.fullmatch(verb)
            except (ValueError, KeyError, TypeError, RecursionError):
                good = False
            if not good:
                damaged += 1
            # a line with a why records a step made by hand with git
            elif at >= since and doc.get("remote") and "why" not in doc and doc.get("project") == project and verb in ("feature:push", "branch:prune"):
                pushes[verb] = pushes.get(verb, 0) + 1
        said.insert(1, count(sum(pushes.values()), "push", "pushes") + " by verbs that need no words" * bool(pushes)
                    + (" (%s)" % ", ".join("%d %s" % (n, v.replace(":", " ")) for v, n in sorted(pushes.items())) if pushes else ""))
    except Unread as e:
        said.append("pushes unknown, the ref journal could not be read (%s)" % e)
    out.append(("no words", "since %s, %s: %s" % (utc(since), what, "; ".join(said))))
    notes = [count(damaged, "damaged line") + " not counted"] * bool(damaged) + ["only the last %d MiB of the %s read" % (TAIL >> 20, " and the ".join(cut))] * bool(cut)
    if notes:
        out.append(("", "%s (qargi report approvals reads the whole audit log)" % "; ".join(notes)))
    return out


def main(argv):
    if len(argv) == 2 and argv[0] == "status" and H.PROJECT_RE.match(argv[1]):
        for label, line in status(argv[1]):
            print("  %-9s %s" % (label, line))
        return 0
    p = argparse.ArgumentParser(prog="qargi report", allow_abbrev=False)
    p.add_argument("what", choices=("approvals",))
    p.add_argument("--days", type=int, default=DAYS)
    p.add_argument("--project")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if not 1 <= a.days <= MAX_DAYS:
        p.error("--days is a number from 1 to %d" % MAX_DAYS)
    if a.project is not None and not H.PROJECT_RE.match(a.project):
        p.error("--project is the name of a project")
    try:
        doc = report(a.days, a.project)
        return H.emit(H.document(KIND, dict(doc, schema=1, kind=KIND)) if a.json else text(doc))
    except Unread as e:
        print("qargi: the audit log %s could not be read: %s" % (os.path.join(paths.state(), "audit.log"), e), file=sys.stderr)
        return 1
    except H.Defect as e:
        print("qargi: %s; this is a defect of qargi, not of the log" % e, file=sys.stderr)
        return 70


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

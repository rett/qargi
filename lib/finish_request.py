#!/usr/bin/env python3
"""The finish in two halves of a lead that cannot write to origin (lib/finish_request.sh is the caller, docs/flow/push-requests.md the page).

  finish_request.py plan|verdict|end|make|again|close|line|notes   one JSON object on standard input, one on standard output

end: a person looked; make, again: the merge commit from its kept bytes, and another commit of the same merge; close: keep that it was refused; line: the last
line of the ref journal about the ref of the merges; notes: the lines of a session's start. Exit 10: refused, as lib/push_request.py. Standard library only."""
import base64
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import push_request as P  # noqa: E402

SCHEMA = 3      # of the finish record; 1 is the finish that pushes, 2 the owner-signed one of a release
PHASES = ("made", "placed", "sent", "landed")
LOOK = "a person looks at origin's develop, then this finish ends with --origin-has or --origin-lacks"


def record(path):
    """The finish record at PATH when it is one of two halves, None when it is another kind; one that this version does not know is refused, never passed over."""
    try:
        doc = json.loads(P.slurp(path))
    except (OSError, ValueError, RecursionError) as e:
        raise P.Refused("finish-request-record", "%s: %s" % (path, ascii(str(e))[:200])) from None
    schema = doc.get("schema") if isinstance(doc, dict) else None
    if schema in (None, 1):
        return None
    if schema != SCHEMA or doc.get("mode") != "request" or doc.get("phase") not in PHASES or not all(isinstance(doc.get(k), str) and P.SHA.fullmatch(doc[k]) for k in ("old", "merge", "head")):
        raise P.Refused("finish-request-record", "%s: this version does not know a record of schema %s" % (path, P.show(schema, 40)))
    return doc


def open_finishes(state, project, bad=None):
    """[(feature, record)] that wait for origin. BAD, a list, takes what is wrong with a record that cannot be read; without it that is refused."""
    d, out = os.path.join(state, "finish-intent"), []
    for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        m = re.fullmatch(re.escape(project) + r"-feature-([a-z0-9]+(?:-[a-z0-9]+)*)\.json", name)
        try:
            doc = record(os.path.join(d, name)) if m else None
        except P.Refused as e:
            if bad is None:
                raise
            bad.append((m[1], e.more))
            continue
        if doc:
            out.append((m[1], doc))
    return out


def waits(state, project, name=None):
    """A line for each finish that waits for origin (NAME: only of that feature, or of a join that holds it)."""
    bad = []
    out = ["the finish of feature/%s waits for origin (%s): qargi feature finish %s reads the answer and goes on" % (n, d["phase"], n) for n, d in open_finishes(state, project, bad)
           if name in (None, n) or any(m.get("name") == name for m in (d.get("ctx") or {}).get("members") or [])]
    return out + ["the finish of feature/%s has a record that this version cannot use (%s)" % (n, why) for n, why in bad if name in (None, n) and os.path.isdir(os.path.join(state, "push-requests", project))]


def notes(ctx):
    """What a session is told at its start. Writes nothing."""
    out = waits(ctx["state"], ctx["home"])
    if ctx["pushes"]:
        bad = broken(ctx, P.take_in(ctx))
        if bad:
            out.append("the run of develop failed at %s, which origin holds: mend that first, on a feature that contains it, and finish that one with --fixes-develop; "
                       "no other feature is finished until then, and the owner gets a report" % ", ".join(b[:12] for b in bad))
    return {"lines": out}


def broken(ctx, recs):
    """The merges at origin whose run failed, without one above them whose run passed."""
    mine = [r for r in recs if r["req"]["branch"] == "develop"]
    there = P.tip(ctx, "refs/remotes/origin/develop")
    bad = [r["req"]["new"] for r in mine if r["req"]["new"] in ctx["failed"] and (P.held(ctx, r) or there and P.is_commit(ctx, r["req"]["new"]) and P.is_ancestor(ctx, r["req"]["new"], there))]
    good = [r["req"]["new"] for r in mine if P.runs_of(ctx, recs, r["req"]["new"])[-1:] == ["pass"] and P.is_commit(ctx, r["req"]["new"])]
    return sorted({b for b in bad if not any(g != b and P.is_ancestor(ctx, b, g) for g in good)})


def closed(ctx, sha):
    return os.path.join(ctx["dir"], "closed-%s.json" % sha)


def busy(ctx):
    for name, doc in open_finishes(ctx["state"], ctx["home"]):
        if name != ctx["name"]:
            raise P.Refused("develop-next-busy", "the merge %s of feature/%s waits (%s): qargi feature finish %s goes on with it" % (doc["merge"], name, doc["phase"], name), branch="feature/" + name)


def stale(ctx, at):
    """Why the commit AT, where the ref of the merges stands, may be taken away, or a refusal: nobody but a finish puts something there."""
    dev = P.tip(ctx, "refs/heads/develop")
    if dev and P.is_ancestor(ctx, at, dev):
        return "develop here holds it"
    if os.path.isfile(closed(ctx, at)):
        return "its finish was closed"
    busy(ctx)      # it may have begun since the first look
    raise P.Refused("develop-next-unknown", "%s stands at %s, which no finish here explains" % (ctx["next"], at), commit=at[:12])


def plan(ctx):
    for cause, text in P.clashes(json.loads(P.slurp(ctx["answers"])), ctx["state"]):
        raise P.Refused("finish-request-setting", text, cause=cause)
    recs, branch, head, dev = P.take_in(ctx), "feature/" + ctx["name"], ctx["head"], ctx["develop"]
    busy(ctx)
    P.hold(ctx, recs)
    P.waiting(ctx, recs, next((r for r in reversed(recs) if ctx.get("merge") and r["req"]["new"] == ctx["merge"]), None))
    known, named = P.origin_has(ctx, recs, "develop", None), P.named_last(ctx, recs, "develop")
    has = P.newest_of(ctx, "develop", known)
    if has is None:
        raise P.Refused("finish-request-base", "no answered push of develop and no refs/remotes/origin/develop", cause="unknown")
    if named and not (P.is_commit(ctx, named) and any(P.is_ancestor(ctx, named, k) for k in known)):
        raise P.Refused("finish-request-base", "the last answer says that origin has develop at %s: bring it in, so that refs/remotes/origin/develop stands there" % named, cause="unknown")
    if has != dev:
        raise P.Refused("finish-request-base", "develop here is at %s, origin's as far as is known at %s" % (dev, has), cause="differs")
    bad = broken(ctx, recs)
    if bad and not ctx["fixes"]:
        raise P.Refused("develop-run-failed", "the run of %s failed, and origin holds it" % ", ".join(bad), commit=bad[0][:12])
    if ctx["fixes"] and not all(P.is_ancestor(ctx, b, head) for b in bad):
        raise P.Refused("develop-run-failed", "%s does not contain %s" % (branch, bad[0]), commit=bad[0][:12])
    if not P.run_passed(ctx, recs, branch, head):
        raise P.shape("feature-not-passed", "no answer says that %s was pushed at %s and passed its run: qargi push-request feature %s asks for it" % (branch, head, ctx["name"]))
    at = None if ctx.get("merge") else P.tip(ctx, "refs/heads/" + ctx["next"])
    return {"known": has, "next": at or "", "why": stale(ctx, at) if at else "", "mends": bad}


def doubt(ctx, mine):
    """Why origin may hold the merge that the requests MINE sent, though nothing proves it; "" for none. Only a pushed merge has a run."""
    for r in mine:
        state, torn = r["state"], P.torn(ctx, r)
        for n in P.said_of(ctx, r):
            rule = P.rule_of(ctx, state["answers"][n], r["req"]["new"]) or {"state": "look"}
            if n in torn or rule["state"] == "look" or rule.get("proves"):
                return "the answer %s leaves open whether origin holds the merge" % P.show(state["answers"][n]["word"], 60)
        if state["looked"] or state["closed"]:
            return "a person looked because nobody could tell whether origin holds the merge"
        seen = {P.content(n) for n in state["bad_before"]}
        if any(P.content(n) not in seen and ctx["bad_of"].get(n, r["nonce"]) == r["nonce"] for n in ctx["bad"]):
            return "an answer that cannot be read may be the one that says that origin holds the merge"
    return ""


def verdict(ctx):
    """What becomes of the merge: land, drop, anew (a new request), open, stuck, look, or none (it was never requested)."""
    recs, merge, form = P.take_in(ctx), ctx["merge"], ctx["form"]
    mine = [r for r in recs if (r["req"]["branch"], r["req"]["new"]) == ("develop", merge)]
    if not mine and ctx.get("sent"):
        return {"is": "look", "exit": 4, "word": "", "nonce": "", "giveup": "no", "lines": ["the merge was requested, and the kept request is gone", "next: " + LOOK]}
    if not mine:
        return {"is": "none", "exit": 3, "word": "", "nonce": "", "giveup": "now", "lines": ["the merge was not requested yet"]}
    rec = mine[-1]
    if not any(P.said_of(ctx, r) or r["state"]["sent"] or r["state"].get("ended") for r in mine):
        return {"is": "none", "exit": 3, "word": "", "nonce": rec["nonce"], "giveup": "close", "lines": ["the request was made and never sent"]}
    j = P.judge(ctx, rec)
    names = P.said_of(ctx, rec)
    out = {"word": j["word"] or "", "nonce": rec["nonce"], "giveup": "close" if j["open"] else "now", "exit": form["states"][j["state"]]["exit"],
           "lines": ["answer: %s%s" % (P.show(j["word"], 60) + ": " if j["word"] else "", j["meaning"])]}

    def is_(kind, step=j["next"], code=None, giveup=None):
        return dict(out, **{"is": kind, "lines": out["lines"] + ["next: " + step], "exit": out["exit"] if code is None else code, "giveup": "no" if kind == "look" else giveup or out["giveup"]})
    if any(P.held(ctx, r) for r in mine):
        return dict(out, **{"is": "land", "exit": 0, "lines": ["origin holds the merge, as %s said" % ("a person" if rec["state"].get("ended") else "an answer")]})
    if rec["state"].get("ended"):
        return dict(out, **{"is": "drop", "exit": 0, "word": "origin-lacks", "lines": ["origin does not hold the merge and will not, as a person said"]})
    looks = [n for r in mine for n in P.judge(ctx, r)["look"]]
    if looks:
        return is_("look", "a person looks at origin first (%s); then end this finish with what they saw: --origin-has or --origin-lacks" % ", ".join(P.show(n) for n in looks[:5]), 4)
    why = doubt(ctx, mine)
    if why:
        out["giveup"] = "no"
    if merge in ctx["failed"] or names and names[-1] in P.torn(ctx, rec):
        return is_("look", "%s: %s" % (why or "the run of the merge failed", LOOK), 4)
    kind = names and (P.rule_of(ctx, rec["state"]["answers"][names[-1]], merge) or {}).get("finish") or "open"
    if kind == "anew" and ctx["closing"]:
        kind = "drop"
    if kind == "moved":
        at = rec["state"]["answers"][names[-1]]["origin"]
        if not P.SHA.fullmatch(at or ""):
            return is_("look", "the answer does not say where origin's develop is: " + LOOK, 4)
        if not P.is_commit(ctx, at):
            return is_("open", "bring in %s, where origin's develop is, so that it is known whether it holds the merge; then the same command" % at, 3, "no")
        if P.is_ancestor(ctx, merge, at):
            return is_("land", code=0)
        if not why:
            return is_("drop", "bring develop here to what origin holds, qargi feature sync %s, verify and request it, then finish again" % ctx["name"])
    if why and kind in ("drop", "moved"):
        return is_("look", "%s: %s" % (why, LOOK), 4)
    if kind == "open":
        step = "qargi push-request develop %s --commit %s sends the same request again when its cause is gone; " % (ctx["name"], merge)
        step += "%s, so it is not given up; a person who looks at origin ends it with --origin-has or --origin-lacks" % why if why else "--give-up gives this finish up"
        return is_("open", j["next"] + ". " + step if names else step.replace("when its cause is gone", "when no answer comes for long"), 3)
    return is_(kind)


def end(ctx):
    """Note what a person who looked saw at origin: has or lacks."""
    recs = P.take_in(ctx)
    mine = [r for r in recs if (r["req"]["branch"], r["req"]["new"]) == ("develop", ctx["merge"])]
    for r in mine:
        look = P.judge(ctx, r)["look"]
        r["state"]["looked"] += [n for n in look if n not in r["state"]["looked"]]
        r["state"]["closed"], r["state"]["ended"] = True, ctx["ended"]
        P.save(ctx, r)
    return {"requests": [r["nonce"] for r in mine]}


def make(ctx, again=False):
    """Write the merge commit from its kept bytes; AGAIN: the same merge with a later date, so that it is another commit."""
    raw = base64.b64decode(ctx["raw"], validate=True)
    if again:
        raw, n = re.subn(rb"(?m)^(committer .* )([0-9]+)( [-+][0-9]{4})$", lambda m: m[1] + b"%d" % (int(m[2]) + 1) + m[3], raw, count=1)
        if n != 1:
            raise P.Failed("the kept merge has no committer line")
    return {"commit": P.git(ctx, "hash-object", "-t", "commit", "-w", "--stdin", data=raw).decode().strip()}


def close(ctx):
    """Keep what became of a refused merge under each commit the ref may stand at, so that a removal that was cut off is explained."""
    doc = {"schema": 1, "feature": ctx["name"], "merge": ctx["merge"], "word": ctx["word"], "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    for sha in ctx["commits"]:
        P.put(closed(ctx, sha), (json.dumps(doc, sort_keys=True) + "\n").encode())
    return {}


def main(argv):
    verb = argv[0] if argv else ""
    verbs = {"line": lambda c: dict(zip(("verb", "new"), (P.journaled(c, "refs/heads/" + c["next"]) or [("", "")])[-1])), "plan": plan, "verdict": verdict, "end": end, "make": make, "again": lambda c: make(c, True), "close": close, "notes": notes}
    if verb not in verbs:
        print(__doc__, file=sys.stderr)
        return 2
    ctx = json.load(sys.stdin)
    ctx["form"] = P.contract()
    os.umask(0o077)
    try:
        doc = json.loads(P.slurp(ctx["answers"]))
        ctx["pushes"] = isinstance(doc.get("push_request"), dict)
        if ctx["pushes"] or verb != "notes":
            if not ctx["pushes"]:
                raise P.Refused("push-request-unset")
            bad = P.config_problems(doc)
            if bad:
                raise P.Failed("; ".join(bad))
            ctx.update({**ctx["form"]["defaults"], **doc["push_request"]})
        out = verbs[verb](ctx)
    except P.Refused as e:
        print(json.dumps({"refuse": e.code, "fields": e.fields, "more": e.more}))
        return 10
    except (P.Failed, OSError, ValueError, RecursionError) as e:
        print("qargi: feature finish: %s; nothing was changed" % e, file=sys.stderr)
        return 1
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

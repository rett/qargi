#!/usr/bin/env python3
"""Memory planning: split, merge, copy and the canon plan, as pure functions from stores to steps ({"target": {"ops", "expect"}, "source": {...}, "notes"}).

memplan.py plan VERB --source REF --target REF [selector and policy options] --out FILE | show FILE | apply FILE     (the approval gate is in memory.sh)
Nothing is deleted: moved notes go to /_archive/DATE/PATH, collisions to /_conflicts/DATE/PATH, with the origin in a segment of the Sources: line. A segment
ends in @ and 12 hex digits of the note as it was: only a segment whose digest matches is ours, and removing it restores the note byte for byte."""
import argparse, datetime, json, os, re, sys
from urllib.parse import quote, unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import canon as C
import membackend as B

POLICIES = ("conflicts", "keep")
NO_SOURCE = "origin not recorded (qargi memory)"      # the Sources: value of a note that had no such line
SEGMENT = re.compile(r"; (copied|archived) from ([^;\s]+)@([0-9a-f]{12})(?: on \d{4}-\d{2}-\d{2})?(\r?)$")


class PlanRefused(ValueError):
    """A note the plan would write cannot be stored where it would go."""


def today_utc():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def q(s):
    return quote(s, safe="/")


def _header(L):
    """(title index or -1, first, one past the last) of the header block: only there is a Sources: line the note's own."""
    skip = C.fenced(L)
    t = next((j for j, l in enumerate(L) if l.startswith("# ") and j not in skip), -1)
    i = t + 1
    while i < len(L) and not L[i].strip():
        i += 1
    e = i
    while e < len(L) and L[e].strip():
        e += 1
    return t, i, e, skip


def _sources_line(L):
    t, i, e, skip = _header(L)
    return next((j for j in range(i, e) if L[j].startswith("Sources:") and j not in skip), None)


def add_origin(content, segment):
    L = content.split("\n")
    i = _sources_line(L)
    if i is None:
        t = _header(L)[0]
        cr = "\r" if L[t if t >= 0 else 0].endswith("\r") else ""     # the line the new one sits beside decides
        L.insert(t + 1, "Sources: %s; %s" % (NO_SOURCE, segment) + cr)
    else:
        cr = "\r" if L[i].endswith("\r") else ""
        L[i] = L[i][:len(L[i]) - len(cr)] + "; " + segment + cr
    return "\n".join(L)


def _strip(content):
    """(text without the last segment, how, reference), or None when no segment is ours. A bare placeholder line may be ours or the note's own: only the digest
    tells, so the text is tried both without and with it."""
    L = content.split("\n")
    i = _sources_line(L)
    m = SEGMENT.search(L[i]) if i is not None else None
    if not m:
        return None
    L[i] = L[i][:m.start()] + m.group(4)
    kept = "\n".join(L)
    texts = [kept]
    if L[i].rstrip("\r") == "Sources: " + NO_SOURCE:
        del L[i]
        texts.append("\n".join(L))
    text = next((t for t in texts if B.digest(t)[:12] == m.group(3)), None)
    return (text, m.group(1), m.group(2)) if text is not None else None


def core(content):
    r = _strip(content)
    return r[0] if r else content


def full(content):
    while True:
        r = _strip(content)
        if not r:
            return content
        content = r[0]


def origin(content):
    """(how, path) of the last origin segment of ours: copied or archived, and where the note was."""
    r = _strip(content)
    if not r:
        return None, None
    return r[1], unquote(r[2].split(":", 1)[1] if r[1] == "copied" else r[2])


def same(a, b):
    return a == b or full(a) == full(b)


def d(m):
    return B.digest(m["content"])


def copied(label, p, content):
    """A note that already carries our segment for this label and path gets it replaced: copying again does not grow the line."""
    ref = "%s:%s" % (quote(label, safe=""), q(p))
    r = _strip(content)
    if r and r[1] == "copied" and r[2] == ref:
        content = r[0]
    return add_origin(content, "copied from %s@%s" % (ref, B.digest(content)[:12]))


def select(store, sel, require=False):
    """Every given criterion must hold. /CANON.md is never picked, and /_archive/ only by a prefix that names it."""
    sel = {k: v for k, v in (sel or {}).items() if v}
    if require and not sel:
        raise ValueError("a selector is needed: a path prefix, a role or a Kind:")
    named = any(x.rstrip("/") == B.ARCHIVE.rstrip("/") or x.startswith(B.ARCHIVE) for x in sel.get("prefix", []))
    out = []
    for p, m in sorted(store.items()):
        if p == "/CANON.md" or (p.startswith(B.ARCHIVE) and not named):
            continue
        if "prefix" in sel and not any(p == x or p.startswith(x.rstrip("/") + "/") for x in sel["prefix"]):
            continue
        if "role" in sel and not p.startswith("/roles/%s/" % sel["role"]):
            continue
        if "kind" in sel and C.note_fields(m["content"]).get("Kind") != sel["kind"]:
            continue
        out.append(p)
    return out


def _refuse(refused, fits, path, content):
    why = fits(path, content) if fits else B.path_problem(path)
    if why:
        refused.append("%s (%s)" % (path, why))


def merge(a, b, policy="conflicts", today=None, label="source", only=None, fits=None):
    """The union as steps on a; b is only read. A note whose original is in a's archive is moved back, so merging a split's target undoes the split.
    fits(path, content) -> why the target cannot hold it, or None; PlanRefused names every such path."""
    if policy not in POLICIES:
        raise ValueError("policy is one of %s" % ", ".join(POLICIES))
    today = today or today_utc()
    ops, expect, notes, read, refused = [], {}, [], {}, []
    taken = set(a)
    arch = {}
    for p, m in a.items():
        how, op = origin(m["content"])
        if p.startswith(B.ARCHIVE) and how == "archived":
            arch.setdefault(op, []).append(p)
    paths = sorted(b if only is None else only)
    if only is None:
        skipped = [p for p in paths if p.startswith(B.ARCHIVE)]
        paths = [p for p in paths if p not in skipped]
        if skipped:
            notes.append("not copied: %d note(s) under /_archive/ (history of the other store; copy --prefix /_archive/ picks them)" % len(skipped))
    for p in paths:
        if p == "/CANON.md":
            notes.append("not copied: /CANON.md (a store keeps its own marker)")
            continue
        c = b[p]["content"]
        read[p] = d(b[p])
        if p in a:
            expect[p] = d(a[p])
            if same(a[p]["content"], c):
                continue
            if policy == "keep":
                notes.append("kept %s: the other store's version differs" % p)
                continue
            base, dest, n = "/_conflicts/%s%s" % (today, p), None, 1
            while dest is None:
                cand = base if n == 1 else "%s.%d" % (base, n)
                if cand in a:
                    expect[cand] = d(a[cand])
                    if same(a[cand]["content"], c):
                        break                              # an earlier run put it there
                elif cand not in taken:
                    expect[cand] = None
                    dest = cand
                n += 1
            if dest is None:
                continue
            taken.add(dest)
            out = copied(label, p, c)
            _refuse(refused, fits, dest, out)
            ops.append({"op": "create", "path": dest, "content": out})
            notes.append("conflict: %s exists with different content; the incoming note goes to %s" % (p, dest))
            continue
        expect[p] = None
        back = next((x for x in sorted(arch.get(p, []), reverse=True) if full(a[x]["content"]) == full(c)), None)
        if back:
            expect[back] = d(a[back])
            _refuse(refused, fits, p, core(a[back]["content"]))
            ops.append({"op": "move", "from": back, "to": p, "sha": d(a[back]), "content": core(a[back]["content"])})
            notes.append("restored %s from %s" % (p, back))
            arch[p].remove(back)
        else:
            out = copied(label, p, c)
            _refuse(refused, fits, p, out)
            ops.append({"op": "create", "path": p, "content": out})
        taken.add(p)
    if refused:
        raise PlanRefused("refused, the target cannot hold: " + "; ".join(refused) + " (pick other notes with --prefix, --role or --note-kind)")
    return {"target": {"ops": ops, "expect": expect}, "read": read, "notes": notes}


def copy(store, target, selector=None, policy="conflicts", today=None, label="source", fits=None):
    sel = select(store, selector)
    plan = merge(target, store, policy, today, label, sel, fits)
    plan["source"] = {"ops": [], "expect": plan.pop("read")}
    return plan


def archive_ops(store, sel, today, src_fits=None):
    """The archive steps in the order of sel. src_fits: the store's own limits, since archive paths are longer than the originals (PlanRefused)."""
    ops, taken, refused = [], set(store), []
    for p in sel:
        base, dest, n = "/_archive/%s%s" % (today, p), None, 1
        while dest is None:
            cand = base if n == 1 else "%s.%d" % (base, n)
            if cand not in taken:
                dest = cand
            n += 1
        taken.add(dest)
        out = add_origin(store[p]["content"], "archived from %s@%s on %s" % (q(p), d(store[p])[:12], today))
        _refuse(refused, src_fits, dest, out)
        ops.append({"op": "archive", "from": p, "to": dest, "sha": d(store[p]), "content": out})
    if refused:
        raise PlanRefused("refused, the source cannot hold the archive paths: " + "; ".join(refused))
    return ops


def split(store, selector, target, move=False, today=None, label="source", fits=None, src_fits=None):
    today = today or today_utc()
    sel = select(store, selector, require=True)
    plan = copy(store, target, selector, "conflicts", today, label, fits)
    if move:
        ops = archive_ops(store, sel, today, src_fits)
        for op in ops:
            plan["source"]["expect"][op["to"]] = None
        plan["source"]["ops"] = ops
    return plan


def canon_plan(store, kind, project, roles, seed, today=None):
    today = today or today_utc()
    p = C.make_plan(kind, store, project, roles, seed, today)
    byid = {m["id"]: path for path, m in store.items() if m.get("id")}
    expect, ops = {}, []
    for op in p["ops"]:
        op = dict(op)
        for path in (op.get("from"), op.get("path"), op.get("to")):
            if path:
                expect.setdefault(path, d(store[path]) if path in store else None)
        if op.get("sha") is not None:
            if op.get("id") in byid:
                op["sha"] = d(store[byid[op["id"]]])
            else:
                del op["sha"]
        ops.append(op)
    return {"target": {"ops": ops, "expect": expect}, "notes": p["notes"], "from_version": p["from_version"], "to_version": p["to_version"]}


def apply_plan(plan, backends, dry_run=True):
    """Every store is checked before any is changed (StaleError); the target is written first, so an interrupted split leaves copies and a new plan finishes it."""
    steps = [(k, plan[k]) for k in ("target", "source") if plan.get(k) and k in backends]
    for k, s in steps:
        B.apply_ops(backends[k], s["ops"], s["expect"], True)
    done = []
    for k, s in steps:
        done += ["%s: %s" % (k, x) for x in B.apply_ops(backends[k], s["ops"], s["expect"], dry_run)]
    return done


def load(backend):
    return backend.list()


def show(plan):
    out = []
    for k in ("target", "source"):
        s = plan.get(k)
        if not s or not s["ops"]:
            continue
        out.append("%s store:" % k)
        for op in s["ops"]:
            if op["op"] in ("move", "archive"):
                out.append("  %-7s %s -> %s" % (op["op"], op["from"], op["to"]))
            else:
                out.append("  %-7s %s  (%d chars)" % (op["op"], op["path"], len(op["content"])))
    out += ["  note: " + n for n in plan["notes"]]
    if not any(plan.get(k) and plan[k]["ops"] for k in ("target", "source")):
        out.append("nothing to do")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("plan")
    s.add_argument("verb", choices=["split", "merge", "copy"])
    s.add_argument("--source", required=True)
    s.add_argument("--target", required=True)
    s.add_argument("--prefix", action="append", default=[])
    s.add_argument("--role")
    s.add_argument("--note-kind")
    s.add_argument("--archive", action="store_true")
    s.add_argument("--policy", default="conflicts")
    s.add_argument("--today")
    s.add_argument("--out", required=True)
    for n in ("show", "apply"):
        sub.add_parser(n).add_argument("file")
    a = ap.parse_args()
    try:
        if a.cmd == "plan":
            src, dst = B.open_store(a.source, write=a.archive), B.open_store(a.target, write=True)
            if os.path.realpath(a.source) == os.path.realpath(a.target):
                raise ValueError("the source and the target are the same store")
            sel = {"prefix": a.prefix, "role": a.role, "kind": a.note_kind}
            if a.verb == "merge":
                if any(sel.values()) or a.archive:
                    raise ValueError("merge takes the whole store; use copy or split to pick notes")
                plan = merge(dst.list(), src.list(), a.policy, a.today, src.label, None, dst.refusal)
                plan["source"] = {"ops": [], "expect": plan.pop("read")}
            elif a.verb == "copy":
                if a.archive:
                    raise ValueError("copy never changes the source; use split --archive")
                plan = copy(src.list(), dst.list(), sel, a.policy, a.today, src.label, dst.refusal)
            else:
                plan = split(src.list(), sel, dst.list(), a.archive, a.today, src.label, dst.refusal, src.refusal)
            plan.update(verb=a.verb, stores={"source": a.source, "target": a.target})
            with open(a.out, "w") as f:
                json.dump(plan, f, sort_keys=True)
        else:
            with open(a.file) as f:
                plan = json.load(f)
            if a.cmd == "show":
                print("%s %s -> %s" % (plan["verb"], plan["stores"]["source"], plan["stores"]["target"]))
                print(show(plan))
            else:
                backends = {k: B.open_store(v, write=bool(plan.get(k) and plan[k]["ops"])) for k, v in plan["stores"].items()}
                done = apply_plan(plan, backends, dry_run=False)
                print("applied %d step(s)" % len(done))
    except (B.StoreError, ValueError, OSError) as x:
        print("qargi: %s" % x, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

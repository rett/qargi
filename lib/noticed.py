#!/usr/bin/env python3
"""qargi noticed: the things members saw and did not act on (noticed_not_acted_on in a manifest), each with a
disposition. Raw events go to the append-only $QARGI_STATE/events.jsonl; a disposition is a later event that names the
note, so nothing is rewritten. Notes are agent-written text: they are stored short, with secret-looking strings
redacted, and are shown only by `list`; `qargi report` shows counts and ages. A note is data: it approves nothing, and
nothing reads it as an instruction.

Usage: noticed.py ingest SID DIR            (collect.sh calls it; reads DIR/manifest.json and DIR/*/manifest.json)
       noticed.py ingest-run DIR SLUG
                                            (local verify calls it after it saved a run's output: DIR is the lead's saved copy
                                            STATE/runs/RUNID; the notes are recorded under the session local:RUNID and the member SLUG)
       noticed.py list [--all]              open notes, oldest first (--all: every note with its disposition)
       noticed.py resolve ID DISPOSITION [--why CODE]
DISPOSITION is followup, dismissed (needs --why CODE), accepted or superseded."""
import errno, hashlib, json, os, re, stat, sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths as P  # noqa: E402

DISPOSITIONS = ("followup", "dismissed", "accepted", "superseded")
MAXLEN = 300
MAX_MANIFEST = 1 << 20      # ingest-run reads a saved manifest of at most 1 MiB
MAX_RUN_NOTES = 100         # and keeps at most this many notes of one run, over all its verifies
MAX_MARKER = 96             # the attempt marker of a saved copy (lib/attempts.py _marker: IDENTITY N NONCE)
RUN_ID = re.compile(r"qargi\.[A-Za-z0-9]{6}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")   # valid_slug of lib/lib.sh
IDENTITY = re.compile(rb"[0-9a-f]{32}")
SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{12,}|[A-Za-z0-9+/_-]{40,}={0,2})")


def events_path():
    return os.path.join(P.state(), "events.jsonl")


def reasons():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "reasons.json")) as f:
        return json.load(f)["codes"]


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def clean(text):
    t = " ".join(str(text).split())
    t = SECRET.sub("[redacted]", t)
    return t if len(t) <= MAXLEN else t[:MAXLEN - 1] + "…"


def read_events(path=None):
    out = []
    try:
        with open(path or events_path()) as f:
            for line in f:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict):
                    out.append(e)
    except OSError:
        pass
    return out


def append(event):
    path = events_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(event, sort_keys=True) + "\n").encode())   # one write: appends do not interleave
    finally:
        os.close(fd)


def fold(events):
    """{id: note} where note has ts, session, member, text, disposition (open until resolved), why, resolved_at."""
    notes = {}
    for e in events:
        if e.get("kind") == "noticed" and e.get("id"):
            notes.setdefault(e["id"], {"id": e["id"], "ts": e.get("ts"), "session": e.get("session"), "member": e.get("member") or "",
                                       "text": e.get("text") or "", "disposition": "open", "why": None, "resolved_at": None})
        elif e.get("kind") == "noticed_disposition" and e.get("id") in notes:
            n = notes[e["id"]]
            n.update(disposition=e.get("disposition") or "open", why=e.get("why"), resolved_at=e.get("ts"))
    return notes


def summary(events, now_dt):
    """Counts for the report: open notes with the age of the oldest, and the dispositions given. No text."""
    notes = fold(events).values()
    ages = []
    for n in notes:
        if n["disposition"] == "open":
            try:
                t = datetime.strptime(n["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                ages.append(max(0, int((now_dt - t).total_seconds())))
            except (TypeError, ValueError):
                pass
    done = {}
    for n in notes:
        if n["disposition"] != "open":
            done[n["disposition"]] = done.get(n["disposition"], 0) + 1
    return {"open": sum(1 for n in notes if n["disposition"] == "open"), "oldest_open_seconds": max(ages) if ages else None, "resolved": done}


def manifests(d):
    out = []
    if os.path.isfile(os.path.join(d, "manifest.json")):
        out.append(("", os.path.join(d, "manifest.json")))
    try:
        for sub in sorted(os.listdir(d)):
            m = os.path.join(d, sub, "manifest.json")
            if os.path.isfile(m):
                out.append((sub, m))
    except OSError:
        pass
    return out


def ingest(sid, d):
    seen = set(fold(read_events()))
    added = 0
    for member, m in manifests(d):
        try:
            with open(m) as f:
                items = (json.load(f) or {}).get("noticed_not_acted_on") or []
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(items, list):
            continue
        for it in items:
            text = clean(it if isinstance(it, str) else json.dumps(it, sort_keys=True))
            if not text:
                continue
            nid = hashlib.sha256(("%s\0%s\0%s" % (sid, member, text)).encode()).hexdigest()[:10]
            if nid in seen:
                continue
            seen.add(nid)
            append({"kind": "noticed", "id": nid, "ts": now(), "session": sid, "member": member, "text": text})
            added += 1
    print("noticed: %d new note(s) recorded" % added if added else "noticed: nothing new")
    return 0


def read_file(dfd, name, limit):
    """The bytes of NAME in the directory DFD: a regular file, never through a link, at most LIMIT bytes. (None, why) otherwise."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=dfd)
    except FileNotFoundError:
        return None, "missing"
    except OSError as e:
        return None, "a link" if e.errno == errno.ELOOP else "unreadable (%s)" % e.strerror   # ELOOP: O_NOFOLLOW met a link
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "not a regular file"
        data = b""
        while len(data) <= limit:
            chunk = os.read(fd, limit + 1 - len(data))
            if not chunk:
                break
            data += chunk
        if len(data) > limit:
            return None, "larger than %d bytes" % limit
        return data, None
    except OSError as e:
        return None, "unreadable (%s)" % e.strerror
    finally:
        os.close(fd)


def run_notes(d):
    """(run id, prepared identity, [item]) from the lead's saved copy D of a run, or (None, None, why)."""
    run_id = os.path.basename(os.path.normpath(d))
    if not RUN_ID.fullmatch(run_id):
        return None, None, "%s is not the saved copy of a run (its name is not qargi.XXXXXX)" % d
    try:
        dfd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as e:
        return None, None, "no saved copy at %s (%s)" % (d, "a link" if os.path.islink(d) else e.strerror)
    try:
        raw, why = read_file(dfd, "attempt", MAX_MARKER)
        if raw is None:
            return None, None, "the attempt marker of the saved copy is %s" % why
        first = raw.split(b" ", 1)[0]
        if not IDENTITY.fullmatch(first):
            return None, None, "the attempt marker of the saved copy does not begin with a prepared identity"
        try:
            out = os.open("out", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
        except FileNotFoundError:
            return None, None, "the saved copy holds no out/manifest.json"
        except OSError as e:
            try:
                link = stat.S_ISLNK(os.lstat("out", dir_fd=dfd).st_mode)   # O_DIRECTORY with O_NOFOLLOW says ENOTDIR for a link
            except OSError:
                link = False
            return None, None, "out of the saved copy is %s" % ("a link" if link else "not a directory (%s)" % e.strerror)
        try:
            data, why = read_file(out, "manifest.json", MAX_MANIFEST)
        finally:
            os.close(out)
    finally:
        os.close(dfd)
    if data is None:
        return None, None, ("the saved copy holds no out/manifest.json" if why == "missing"
                            else "out/manifest.json of the saved copy is %s" % why)
    try:
        doc = json.loads(data)
    except (ValueError, RecursionError):
        return None, None, "out/manifest.json of the saved copy does not parse as JSON"
    if not isinstance(doc, dict):
        return None, None, "out/manifest.json of the saved copy is not a JSON object"
    items = doc.get("noticed_not_acted_on")
    if items is None:
        items = []
    if not isinstance(items, list):
        return None, None, "noticed_not_acted_on in out/manifest.json of the saved copy is not a list"
    return run_id, first.decode(), items


def ingest_run(d, label):
    """Record the notes of the lead's saved copy D of a local run (after local verify saved it). The member's own files in the
    run directory are never read here: an edit of them after the save does not reach the store. One line on standard output;
    0 whether or not anything could be recorded (a note is the member's data and its failure is the member's), 1 only when the
    events file cannot be written."""
    run_id, ident, items = run_notes(d)
    if run_id is None:
        print("noticed: not recorded (%s)" % items)
        return 0
    sid = "local:" + run_id
    notes = fold(read_events())
    seen = set(notes)
    room = MAX_RUN_NOTES - sum(1 for n in notes.values() if n["session"] == sid)   # the bound holds over every verify of the run
    added = skipped = 0
    for it in items:
        try:
            # a lone surrogate (JSON allows one, \ud800) would end the hash here and every later noticed list: it becomes "?"
            text = clean(it if isinstance(it, str) else json.dumps(it, sort_keys=True)).encode("utf-8", "replace").decode("utf-8")
        except (RecursionError, ValueError):
            continue
        if not text:
            continue
        nid = hashlib.sha256(("local\0%s\0%s\0" % (run_id, ident) + text).encode()).hexdigest()[:10]
        if nid in seen:
            continue
        seen.add(nid)
        if added >= room:
            skipped += 1
            continue
        try:
            append({"kind": "noticed", "id": nid, "ts": now(), "session": sid, "member": label, "text": text})
        except OSError as e:
            print("qargi: noticed: could not write %s: %s (%d note(s) of %s recorded before)" % (events_path(), e.strerror, added, run_id),
                  file=sys.stderr)
            return 1
        added += 1
    line = "noticed: %d new note(s) recorded" % added if added else "noticed: nothing new"
    if skipped:
        line += "; %d more not recorded (at most %d of one run)" % (skipped, MAX_RUN_NOTES)
    print(line)
    return 0


def main(argv):
    if not argv:
        print("usage: qargi noticed list [--all] | resolve ID followup|dismissed|accepted|superseded [--why CODE]", file=sys.stderr)
        return 2
    verb, rest = argv[0], argv[1:]
    if verb == "ingest" and len(rest) == 2:
        return ingest(rest[0], rest[1])
    if verb == "ingest-run":
        if len(rest) != 2 or not SLUG.fullmatch(rest[1]):
            print("qargi: usage: noticed.py ingest-run DIR SLUG (a run's slug: lower-case letters, digits and '-')", file=sys.stderr)
            return 2
        return ingest_run(rest[0], rest[1])
    if verb == "list":
        if rest not in ([], ["--all"]):
            print("qargi: usage: qargi noticed list [--all]", file=sys.stderr)
            return 2
        notes = sorted(fold(read_events()).values(), key=lambda n: n["ts"] or "")
        shown = [n for n in notes if rest or n["disposition"] == "open"]
        for n in shown:
            print("%s  %s  %-10s %s%s  %s" % (n["id"], n["ts"], n["disposition"], n["session"] or "-", ("/" + n["member"]) if n["member"] else "", n["text"]))
        if not shown:
            print("no open notes" if not rest else "no notes")
        return 0
    if verb == "resolve":
        why = None
        args = []
        i = 0
        while i < len(rest):
            if rest[i] == "--why" and i + 1 < len(rest):
                why = rest[i + 1]
                i += 2
            else:
                args.append(rest[i])
                i += 1
        if len(args) != 2:
            print("qargi: usage: qargi noticed resolve ID followup|dismissed|accepted|superseded [--why CODE]", file=sys.stderr)
            return 2
        nid, disp = args
        if disp not in DISPOSITIONS:
            print("qargi: a disposition is one of %s" % ", ".join(DISPOSITIONS), file=sys.stderr)
            return 2
        if disp == "dismissed" and why is None:
            print("qargi: dismissing a note needs --why CODE (%s)" % ", ".join(reasons()), file=sys.stderr)
            return 2
        if why is not None and why not in reasons():
            print("qargi: --why is one of %s" % ", ".join(reasons()), file=sys.stderr)
            return 2
        if nid not in fold(read_events()):
            print("qargi: no note %s (qargi noticed list --all)" % nid, file=sys.stderr)
            return 1
        append({"kind": "noticed_disposition", "id": nid, "ts": now(), "disposition": disp, "why": why})
        print("note %s: %s%s" % (nid, disp, " (%s)" % why if why else ""))
        return 0
    print("qargi: usage: qargi noticed list [--all] | resolve ID DISPOSITION [--why CODE]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""The history of the whole-suite runs, of the checks and hand runs of the suite queue and of the review reports of one project: one append-only file of JSON lines, kept as evidence.

  $QARGI_STATE/history/PROJECT.jsonl    one JSON object per line (kind qargi-history-entry, lib/kinds/qargi-history-entry.json)
  $QARGI_STATE/suite-logs/runs/ID.log   the log of one suite run or check, the newest KEEP_LOGS runs and the newest KEEP_LOGS checks of each project (and the latest pass of each branch)

The file is evidence and no gate: no verb decides anything from it. The mark `signoff` of a review entry says that `qargi feature review` took the review in as
the sign-off of exactly that head (lib/signoff.py, its one writer and reader); it is shown, and nothing is accepted or refused because of it. An entry of kind check (`qargi suite run --at REV`) or hand (a plain `qargi suite run`) is
evidence of a run outside feature verify and release verify, and no verb accepts it as a verdict. `verified()` and the per-branch record of lib/gitflow.sh decide what a
verify means; an entry only says that a run happened, on which commit and tree, with which command, and how it ended. A line is written once, by
one write(2) of one buffer on a descriptor opened with O_APPEND, under an flock on the file itself, and fsynced; no entry is ever rewritten, and nothing
else in the file is touched but by `qargi history repair`, which blanks out the lines that are no entry once they are kept elsewhere (a line a crash left without its newline gets the newline first, as the start of the next line). The reader skips a
line it cannot read and says so on standard error; it never fails because of one. The directory has mode 700 and the file and the logs mode 600.

As a library (import history; standard library and lib/jsonkind.py only, no recursion):
  history_path(project, state=None)     the file of a project
  append(project, entry, state=None, prepare=None)
                                        validates entry against its registry file and appends it; prepare(earlier, entry) may complete the entry
                                        (the attempt number) from the entries read under the same lock
  read(project, state=None, warn=True)  (entries, skipped): the readable entries in file order, and the number of lines that were not
  select(entries, kind=None, head=None) the entries of an entry_kind, and of a head (a hex prefix; a review entry's base sha counts)
  attempt_number(entries, head, tree, command, env_id)
                                        1 and the number of earlier suite entries of the same head, tree and command identity
  keep_logs(project, state=None, keep=KEEP_LOGS)
                                        removes the logs the cap leaves out, never the log of the latest pass of a branch
  figures(entries, since=None)          the figures of `stats`, one dict of the kind qargi-history-stats, worked out from the entries alone
  expected(entries, command, env_id)    (seconds, approximate): how long the next run of this command identity is expected to take here (the queue of the whole-suite
                                        runs shows it, lib/suite_queue.py), from the runs of this host only; (None, False) when no pass says

Command line: `qargi history` is lib/history.py (read: the list and show); lib/history_write.py is what the verbs of lib/gitflow.sh and lib/review.sh call to append.
  history.py [--project P] [--kind suite|review|check|hand] [--head SHA] [--limit N] [--json]
  history.py show ID [--project P] [--json]
  history.py stats [--project P] [--since DATE] [--json]
                                        the figures of the suite entries (read only: no record, cache, ref or lock file is written); see "the figures"
  history.py repair [--project P]       moves the lines that cannot be read to STATE/history/repaired (repair()); the lead's, logged in the audit log
Exit status: 0, 1 for an ID that no entry has or a history that cannot be read, 2 a wrong call, 70 a document that fails its registry file (a defect, nothing printed).
"""
import argparse
import errno
import fcntl
import calendar
import io
import json
import os
import re
import secrets
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # -I does not put the script's directory on sys.path
import jsonkind as K  # noqa: E402

ENTRY_KIND = "qargi-history-entry"
LIST_KIND = "qargi-history"
STATS_KIND = "qargi-history-stats"
SCHEMA = 1
KEEP_LOGS = 20                        # the newest logs kept for each project, of its runs and apart of its checks
MAX_FAILING = 200                     # failing test names kept in an entry
MAX_NAME = 300                        # characters of one stored name
MAX_LIMIT = 1000
DEFAULT_LIMIT = 20
ENTRY_KINDS = ("suite", "review", "check", "hand")
EVIDENCE_KINDS = ("check", "hand")    # the runs of `qargi suite run`: evidence, never a verdict (no verb reads them; `stats` counts them apart)
RESULTS = ("pass", "fail", "interrupted")
VERBS = ("feature verify", "release verify")
PROJECT_RE = re.compile(r"^[a-z][a-z0-9]{0,23}$")
ID_RE = re.compile(r"^[0-9a-f]{16}$")
HEX_RE = re.compile(r"^[0-9a-f]{4,64}$")
SHA_RE = re.compile(r"^[0-9a-f]{40}([0-9a-f]{24})?$")
LOAD_RE = re.compile(r"^[0-9]+\.[0-9]+$")
HOST_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+@-]{0,127}")     # a principal, as lib/marshal_sign.py has it
TIME_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})(?:T([0-9]{2}):([0-9]{2}):([0-9]{2})Z)?$")
EXPECT_PASSES = 3                     # the passes whose median is the expected length of a run
TEXT_NAMES = 10                       # the names `stats` prints in text (all of them in JSON)
TEXT_HEADS = 10                       # the heads with several interruptions `stats` prints in text
TEXT_COMMAND = 60                     # the characters of a command `stats` prints in text (the whole command is in JSON)


class HistoryError(Exception):
    """Something the history cannot do (a bad project name, a file that is a link, a file that cannot be written)."""


class Defect(HistoryError):
    """A document of qargi that fails the registry file of its own kind: a defect of qargi, never of the history."""


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def state_dir():
    import paths
    return paths.state()


def check_project(project):
    if not isinstance(project, str) or not PROJECT_RE.match(project):
        raise HistoryError("%r is not a project name" % (project,))
    return project


def history_dir(state=None):
    return os.path.join(state or state_dir(), "history")


def history_path(project, state=None):
    return os.path.join(history_dir(state), check_project(project) + ".jsonl")


def runs_dir(state=None):
    return os.path.join(state or state_dir(), "suite-logs", "runs")


def load_average():
    """The first field of /proc/loadavg as the text it has ("0.52"), or None when it cannot be read. A document holds integers only, so it stays text."""
    try:
        with open("/proc/loadavg") as f:
            word = f.read().split()[0]
    except (OSError, IndexError, ValueError):
        return None
    return word if LOAD_RE.match(word) else None


def vis(text):
    """text with every control character written as \\xNN (a command or a test name is printed to a terminal)."""
    return "".join(c if c >= " " and c != "\x7f" and not "\x80" <= c <= "\x9f" else "\\x%02x" % ord(c) for c in str(text))


# ---- the file ---------------------------------------------------------------------------------------------------------------

def make_dir(path):
    """The directory with mode 700: made when it is missing, set to 700 when group or others may use it. A link in its place is refused."""
    if os.path.islink(path):
        raise HistoryError("%s is a link" % path)
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    except OSError as e:
        raise HistoryError("cannot make %s: %s" % (path, e.strerror or e))
    try:
        if os.stat(path).st_mode & 0o077:
            os.chmod(path, 0o700)
    except OSError:
        pass


def read_all(fd):
    chunks, off = [], 0
    while True:
        chunk = os.pread(fd, 1 << 20, off)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)
        off += len(chunk)


def parse(data):
    """(entries, skipped) of the bytes of a history file: every line that is a JSON object of the entry kind is an entry, every other
    non-empty line is skipped (a torn last line is the one to expect)."""
    entries, skipped = [], 0
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            skipped += 1
            continue
        if isinstance(doc, dict) and doc.get("kind") == ENTRY_KIND and isinstance(doc.get("id"), str) and isinstance(doc.get("entry_kind"), str):
            entries.append(doc)
        else:
            skipped += 1
    return entries, skipped


def other_kind(line):
    """True when the readable start of a line says that it is no review: an object whose entry_kind is suite, check or hand, and no other one after it (two lines
    that ran into each other)."""
    if line.count(b'"entry_kind"') != 1:
        return False
    text, dec = line.decode("utf-8", "replace"), json.JSONDecoder()
    at = re.match(r"\s*\{\s*", text)
    pos = at.end() if at else -1
    while pos >= 0:
        try:
            key, pos = dec.raw_decode(text, pos)
            pos = re.compile(r"\s*:\s*").match(text, pos).end()
            value, pos = dec.raw_decode(text, pos)
            if key == "entry_kind":
                return value in ("suite",) + EVIDENCE_KINDS
            pos = re.compile(r"\s*,\s*").match(text, pos).end()
        except (ValueError, AttributeError, RecursionError):
            return False
    return False


def unreadable(data):
    """[(number, offset, line, may be a review)] of the lines that are no entry, and of the review entries without a verdict."""
    out, at = [], 0
    for n, line in enumerate(data.split(b"\n"), 1):
        entries, skipped = parse(line)
        if skipped:
            out.append((n, at, line, not other_kind(line)))
        elif entries and entries[0]["entry_kind"] == "review" and entries[0].get("verdict") not in ("accept", "revise"):
            out.append((n, at, line, True))
        at += len(line) + 1
    return out


def data(project, state=None):
    """The bytes of the history of a project; no file is none."""
    path = history_path(project, state)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return b""
    except OSError as e:
        raise HistoryError("cannot read %s: %s" % (path, e.strerror or e))
    try:
        return read_all(fd)
    finally:
        os.close(fd)


def read(project, state=None, warn=True):
    """(entries, skipped) of the history of a project, in file order; no file is no entry. A line that cannot be read is skipped with a warning
    on standard error (warn), never an error."""
    entries, skipped = parse(data(project, state))
    if skipped and warn:
        print("qargi: warning: history: skipped %d line(s) of %s that cannot be read (a line cut off by a crash is skipped); qargi history repair moves them out"
              % (skipped, history_path(project, state)), file=sys.stderr)
    return entries, skipped


def dumps(entry):
    return json.dumps(entry, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def check_entry(entry):
    """The text of the entry, checked against the registry file of its kind: a document that fails it is not written (HistoryError)."""
    try:
        text = dumps(entry)
    except (ValueError, TypeError) as e:
        raise Defect("the entry cannot be written as JSON (%s)" % e)
    try:
        found = K.validate(K.registry_path(ENTRY_KIND), text)
    except K.RegistryError as e:
        raise Defect("the entry cannot be checked: %s" % e)
    if found:
        raise Defect("the entry breaks its registry file at %s %s: %s" % (found[0].rule, found[0].path, found[0].message))
    return text


def write_all(fd, data):
    while data:
        n = os.write(fd, data)
        data = data[n:]


def append(project, entry, state=None, prepare=None):
    """Appends the entry (a dict of the kind qargi-history-entry) to the history of the project and returns it. The file is made with mode 600 in a
    directory of mode 700; the append is one write on a descriptor opened with O_APPEND, under an flock on the file, and is fsynced. prepare, when
    given, is called under the lock with the entries already there and the entry, and may complete it."""
    path = history_path(project, state)
    check_entry(entry)                    # nothing is made for an entry that cannot be written
    make_dir(os.path.dirname(path))
    created = not os.path.lexists(path)
    try:
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError as e:
        raise HistoryError("cannot open %s: %s" % (path, e.strerror or e))
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.fchmod(fd, 0o600)
        data = read_all(fd)
        if prepare is not None:
            prepare(parse(data)[0], entry)
        text = check_entry(entry)
        prefix = b"\n" if data and not data.endswith(b"\n") else b""     # a torn last line stays as it is; the entry starts a line of its own
        write_all(fd, prefix + text.encode("ascii") + b"\n")
        os.fsync(fd)
    except OSError as e:
        raise HistoryError("cannot write %s: %s" % (path, e.strerror or e))
    finally:
        os.close(fd)                      # closing releases the lock
    if created:
        try:
            dfd = os.open(os.path.dirname(path), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
    return entry


def repaired_dir(state=None):
    return os.path.join(history_dir(state), "repaired")


def repair(project, state=None):
    """Moves what cannot be read out of the history: the lines unreadable() names, and the records beside it (signoff.beside). Returns None when there is nothing,
    else {path, lines: [(number, bytes, may be a review)], moved: [paths], void}. Under the file's lock the lines are first written to repaired/PROJECT-TIME-ID.lines, with a record
    beside it, and only then overwritten with blanks of the same length, which no reader counts: the file is never replaced or cut, so an entry that another
    verb appends meanwhile is not lost, and a repair that is cut off is done again. When one of them may have been a review, `void` of the record lists the
    entries that hold the mark of a sign-off now: that review may have said revise of their head, so they count no more (lib/signoff.py known)."""
    import signoff
    path = history_path(project, state)
    fd = None
    try:
        try:
            fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)       # without O_APPEND, with which a write at an offset goes to the end
            fcntl.flock(fd, fcntl.LOCK_EX)
            now_there = read_all(fd)
        except FileNotFoundError:
            now_there = b""
        lines = unreadable(now_there)
        files = [p for p, doc in signoff.beside(project) if doc is None]
        if not lines and not files:
            return None
        review = bool(files) or any(r for _, _, _, r in lines)
        void = [e["id"] for e in parse(now_there)[0] if "signoff" in e] if review else []
        make_dir(history_dir(state))
        stem = os.path.join(repaired_dir(state), "%s-%s-%s" % (project, re.sub(r"\W", "", now()), secrets.token_hex(4)))
        signoff.put(stem + ".lines", b"".join(l + b"\n" for _, _, l, _ in lines))
        signoff.put(stem + ".json", json.dumps({"project": project, "time": now(), "lines": [n for n, _, _, _ in lines], "files": files, "void": void}).encode())
        for _, at, line, _ in lines:
            os.pwrite(fd, b" " * len(line), at)
        if fd is not None:
            os.fsync(fd)
        moved = []
        for i, p in enumerate(files, 1):
            os.rename(p, "%s.%d.%s" % (stem, i, os.path.basename(p) + ".unread"))
            moved.append(p)
    except OSError as e:
        raise HistoryError("cannot repair %s: %s" % (path, e.strerror or e))
    finally:
        if fd is not None:
            os.close(fd)
    return {"path": stem + ".lines", "lines": [(n, l, r) for n, _, l, r in lines], "moved": moved, "void": len(void)}


def select(entries, kind=None, head=None, base=None):
    """The entries of the entry_kind, of the head (a hex prefix of an entry's head, or of a review entry's base_sha) and of the base (a review entry's base
    branch, the whole name)."""
    out = []
    for e in entries:
        if kind is not None and e.get("entry_kind") != kind:
            continue
        if head is not None and not any(isinstance(e.get(k), str) and e[k].startswith(head) for k in ("head", "base_sha")):
            continue
        if base is not None and e.get("base") != base:
            continue
        out.append(e)
    return out


def attempt_number(entries, head, tree, command, env_id):
    """1 + the number of earlier suite entries with this head, tree and command identity (the command and the id of verify.environment)."""
    return 1 + sum(1 for e in entries if e.get("entry_kind") == "suite" and e.get("head") == head and e.get("tree") == tree
                   and e.get("command") == command and e.get("environment_id") == env_id)


# ---- the logs -----------------------------------------------------------------------------------------------------------------

def keep_log(entry_id, source, state=None):
    """Copies the log of a run to suite-logs/runs/ID.log (mode 600, never over a file) and returns its path, or None when the log cannot be read or kept."""
    if not source:
        return None
    dest_dir = runs_dir(state)
    dest = os.path.join(dest_dir, entry_id + ".log")
    try:
        make_dir(os.path.dirname(dest_dir))
        make_dir(dest_dir)
        with open(source, "rb") as src:
            out = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            try:
                with os.fdopen(out, "wb") as dst:
                    out = None
                    shutil.copyfileobj(src, dst)
                    dst.flush()
                    os.fsync(dst.fileno())
            finally:
                if out is not None:
                    os.close(out)
    except (OSError, HistoryError):
        return None
    return dest


def keep_logs(project, state=None, keep=KEEP_LOGS):
    """Removes the logs of the project that the cap leaves out: of its suite entries that have a log the newest `keep` stay, and so do the newest `keep`
    of its check entries, a cap of their own, so that checks never push out the log of a failed run; the log of the latest pass of each branch stays too (the
    evidence a branch's last good run stands on; a check has no branch). Returns the ids whose log was removed. Best effort: a log that cannot be removed
    stays."""
    entries, _ = read(project, state, warn=False)
    logged = []
    for kind in ("suite", "check"):
        mine = [e for e in entries if e.get("entry_kind") == kind and isinstance(e.get("log"), str) and ID_RE.match(e.get("id", ""))]
        logged += mine[:max(0, len(mine) - keep)]
    protected, seen = set(), set()
    for e in reversed([e for e in entries if e.get("entry_kind") == "suite"]):
        b = e.get("branch")
        if e.get("result") == "pass" and b not in seen:
            seen.add(b)
            protected.add(e.get("id"))
    removed = []
    for e in logged:
        if e["id"] in protected:
            continue
        try:
            os.unlink(os.path.join(runs_dir(state), e["id"] + ".log"))       # the path is made from the id, never taken from the entry
            removed.append(e["id"])
        except FileNotFoundError:
            pass
        except OSError:
            pass
    return removed


# ---- the entries --------------------------------------------------------------------------------------------------------------

def read_lines(path):
    """The non-empty lines of a file, or of standard input when the path is `-`; none when there is no file."""
    if not path:
        return []
    try:
        if path == "-":
            return [l.rstrip("\n") for l in io.TextIOWrapper(sys.stdin.buffer, errors="replace") if l.strip()]
        with open(path, errors="replace") as f:
            return [l.rstrip("\n") for l in f if l.strip()]
    except (OSError, ValueError):
        return []


def gates_of(path):
    rows = []
    for line in read_lines(path):
        try:
            g = json.loads(line)
        except ValueError:
            continue
        if isinstance(g, dict) and isinstance(g.get("name"), str):
            sec = g.get("seconds")
            rows.append({"name": g["name"], "result": g["result"] if isinstance(g.get("result"), str) else "not run",
                         "seconds": sec if isinstance(sec, int) and not isinstance(sec, bool) else None})
    return rows


def suite_entry(project, a, state=None):
    """The entry of a suite run from the arguments of `write suite` (namespace a): the gates and the failing names are read from their files here."""
    host = getattr(a, "host", "")
    if host and not HOST_RE.fullmatch(host):
        raise HistoryError("%r is not the principal of a host" % (host,))
    over = getattr(a, "ended", "")                          # when a run of another host ended: the entry is written when its result is taken here
    if over and (not host or time_of(over, False) is None):
        raise HistoryError("%r is not the time a run of another host ended" % (over,))
    names = [n[:MAX_NAME] for n in read_lines(a.names)]
    eid = secrets.token_hex(8)
    ended = now()
    entry = {"schema": SCHEMA, "kind": ENTRY_KIND, "entry_kind": "suite", "id": eid, "project": project, "time": ended,
             "verb": a.verb, "name": a.name, "branch": a.branch, "head": a.head, "tree": a.tree, "command": a.command,
             "environment_id": a.env_id or None, "gates": gates_of(a.gates), "result": a.result, "started": a.started, "ended": over or ended,
             "seconds": a.seconds, "queue_wait_s": max(getattr(a, "queue_wait_s", 0), 0), "failing_tests": names[:MAX_FAILING], "failing_total": len(names),
             "load_start": a.load_start if a.load_start and LOAD_RE.match(a.load_start) else None, "load_end": None if host else load_average(),
             "attempt": 1, "log": keep_log(eid, a.log, state)}
    if host:
        entry["host"] = host                               # only for a run of another host: an entry without it is a run of this one

    def number(earlier, e):
        e["attempt"] = attempt_number(earlier, e["head"], e["tree"], e["command"], e["environment_id"])
    return entry, number


def evidence_entry(project, a, kind, state=None):
    """The entry of a run of `qargi suite run` (kind check: with --at, on the tree of a commit; hand: without it) from the arguments of `write check` or `write hand`.
    It has no verb, branch, gates or attempt: it is no run of a verify, and nothing counts it as one."""
    eid = secrets.token_hex(8)
    ended = now()
    status = None if a.result == "interrupted" or a.status == "" else int(a.status)
    entry = {"schema": SCHEMA, "kind": ENTRY_KIND, "entry_kind": kind, "id": eid, "project": project, "time": ended, "name": a.name, "command": a.command,
             "result": a.result, "status": status, "started": a.started, "ended": ended, "seconds": a.seconds, "queue_wait_s": max(a.queue_wait_s, 0),
             "load_start": a.load_start if a.load_start and LOAD_RE.match(a.load_start) else None, "load_end": load_average()}
    if kind == "check":
        names = [n[:MAX_NAME] for n in read_lines(a.names)]
        entry.update(head=a.head, tree=a.tree, environment_id=a.env_id or None, failing_tests=names[:MAX_FAILING], failing_total=len(names), log=keep_log(eid, a.log, state))
    return entry


def vendor_of(runtime):
    """The family name of the runtime's descriptor (its `family` field), or None when there is no such runtime or the descriptor has no family."""
    if not runtime:
        return None
    try:
        import provider as P
        fam = P.definition(runtime, "local").get("family")
    except Exception:                                      # a descriptor that cannot be read is no vendor, never a failure of the review check
        return None
    return fam if isinstance(fam, str) and fam else None


def tests_of(value):
    """The tests_run of a report's manifest as an entry holds it: a list of strings, a count, or None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, list):
        return [str(v)[:MAX_NAME] for v in value[:MAX_FAILING] if isinstance(v, (str, int)) and not isinstance(v, bool)]
    return None


UNKNOWN = "unknown"                                 # what an entry says of a profile, runtime or model the lead's registry does not record
REQUESTED = ("profile", "runtime", "model")


def review_entry(project, a, signoff=None):
    """The entry of a review report from the facts review_check.py wrote (the verdict word, the sha256 of the report and tests_run) and what the lead's registry records of the run.
    The profile, the runtime and the model asked for are always written, as `unknown` when the registry records none. signoff is the mark of the sign-off of a
    feature, which lib/signoff.py alone gives ({head, tree, base, ci_files}); an entry that does not accept exactly that head cannot carry it."""
    try:
        with open(a.facts) as f:
            facts = json.load(f)
    except (OSError, ValueError) as e:
        raise HistoryError("cannot read the facts of the report: %s" % e)
    if not isinstance(facts, dict) or facts.get("verdict") not in ("accept", "revise") or not re.match(r"^[0-9a-f]{64}$", str(facts.get("report_sha256"))):
        raise HistoryError("the facts of the report are not a verdict and a sha256")
    entry = {"schema": SCHEMA, "kind": ENTRY_KIND, "entry_kind": "review", "id": secrets.token_hex(8), "project": project, "time": now(),
             "run": a.run, "slug": a.slug, "verdict": facts["verdict"], "report_sha256": facts["report_sha256"],
             "base": a.base or None, "base_sha": a.base_sha if a.base_sha and SHA_RE.match(a.base_sha) else None,
             "role": a.role or None, "class": a.cls or None, **{k: getattr(a, k) or UNKNOWN for k in REQUESTED},
             "vendor": vendor_of(a.runtime), "tests_run": tests_of(facts.get("tests_run"))}
    if signoff is not None:
        if entry["verdict"] != "accept" or entry["base_sha"] is None or signoff.get("head") != entry["base_sha"] or entry["class"] != "read-only" \
                or not SHA_RE.match(str(signoff.get("base"))):
            raise HistoryError("a sign-off is the accept of a read-only review at its own head, with the base it began at")
        entry["signoff"] = signoff
    return entry


# ---- the figures --------------------------------------------------------------------------------------------------------------
# `stats` reads the suite entries and, counted apart in `evidence`, the check and hand entries, and writes nothing. It is arithmetic on the entries, no verdict: a figure says what the history
# holds, not what was merged or what to do. An entry that lacks the field a figure needs is left out of that figure and counted in `without`.

WITHOUT = ("started", "seconds", "queue_wait_s", "result", "names", "superseded", "reruns_head", "reruns_tree", "interruptions", "commands",
           "gates", "gate_rows", "gate_seconds")


def whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def time_of(text, date_ok=True):
    """The seconds since the epoch of a UTC time (YYYY-MM-DDTHH:MM:SSZ) or, with date_ok, of a UTC date (YYYY-MM-DD, its midnight); None for any other text."""
    m = TIME_RE.match(text) if isinstance(text, str) else None
    if not m or (m.group(4) is None and not date_ok):
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups(default="0"))
    try:
        if not (1 <= mo <= 12 and 1 <= d <= calendar.monthrange(y, mo)[1] and h < 24 and mi < 60 and s < 60):
            return None
        return calendar.timegm((y, mo, d, h, mi, s))
    except (ValueError, OverflowError):
        return None


def time_text(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def rank(values, pct):
    """The nearest-rank percentile: the value at the 1-based position ceil(pct * n / 100) of the sorted values (so the median of an even number of
    values is the lower of the middle two, and every figure is one of the values); None for no value."""
    if not values:
        return None
    s = sorted(values)
    return s[-(-pct * len(s) // 100) - 1]


def seconds_of(e):
    v = e.get("seconds")
    return v if whole(v) else None


def expected(entries, command, env_id):
    """(seconds, approximate) of the next run of this command and environment id (None or empty: verify.environment is off): the median of the seconds of the last
    EXPECT_PASSES passes with that identity; with fewer of them the median of the last passes of the project under any identity, as many as there are up to
    EXPECT_PASSES, and approximate is True. (None, False) when the project has no pass with whole seconds. Each id counts once, as in the figures. An entry with
    `host` ran on another host and says nothing of the length of a run here: it is left out of both."""
    passes, seen = [], set()
    for e in entries:
        if e.get("entry_kind") != "suite" or "host" in e or e["id"] in seen:
            continue
        seen.add(e["id"])
        if e.get("result") == "pass" and seconds_of(e) is not None and seconds_of(e) >= 0:
            passes.append(e)
    same = [e for e in passes if key_of(e, ("command", "environment_id")) == (command, env_id or None)]
    near = len(same) < EXPECT_PASSES
    return rank([seconds_of(e) for e in (passes if near else same)[-EXPECT_PASSES:]], 50), near and bool(passes)


def key_of(e, fields):
    """The tuple of the fields of the entry, or None when one is absent or not text (environment_id may be null when it is there: the setting was off)."""
    key = []
    for f in fields:
        v = e.get(f)
        if not (isinstance(v, str) or (f == "environment_id" and f in e and v is None)):
            return None
        key.append(v)
    return tuple(key)


def summary(rows):
    s = [seconds_of(e) for e in rows if seconds_of(e) is not None]
    return {"runs": len(rows), "seconds": sum(s), "median_seconds": rank(s, 50)}


def by_result(rows):
    out = {"total": summary(rows)}
    for r in RESULTS:
        out[r] = summary([e for e in rows if e.get("result") == r])
    return out


def evidence_figures(entries, since=None):
    """The runs, hours and median seconds by result of the check and hand entries (each id once; with since, those whose `started` is at or after it, and the
    number left out because their start cannot be read): counted apart from the suite entries, since none of them is a verdict."""
    out, seen, unplaced = {}, set(), 0
    rows = {k: [] for k in EVIDENCE_KINDS}
    for e in entries:
        k = e.get("entry_kind")
        if k not in rows or e["id"] in seen:
            continue
        seen.add(e["id"])
        if since is not None:
            t = time_of(e.get("started"), False)
            if t is None:
                unplaced += 1
                continue
            if t < since:
                continue
        rows[k].append(e)
    for k in EVIDENCE_KINDS:
        out[k] = by_result(rows[k])
    out["unplaced"] = unplaced
    return out


def figures(entries, since=None):
    """The figures of the suite entries among `entries` (each id once, in file order) whose `started` is at or after `since` (seconds since the
    epoch; None: all), one dict of the kind qargi-history-stats without its project and skipped. See docs/reference/history.md for what each one is."""
    without = dict.fromkeys(WITHOUT, 0)
    suite, seen, duplicates = [], set(), 0
    for e in entries:
        if e.get("entry_kind") != "suite":
            continue
        if e["id"] in seen:
            duplicates += 1
            continue
        seen.add(e["id"])
        suite.append(e)
    if since is not None:
        kept = []
        for e in suite:
            t = time_of(e.get("started"), False)
            if t is None:
                without["started"] += 1                    # its start is not known: it cannot be placed against the date
            elif t >= since:
                kept.append(e)
        suite = kept

    results = by_result(suite)
    without["seconds"] = sum(1 for e in suite if seconds_of(e) is None)
    without["result"] = sum(1 for e in suite if e.get("result") not in RESULTS)
    waits = [e["queue_wait_s"] for e in suite if whole(e.get("queue_wait_s"))]
    without["queue_wait_s"] = len(suite) - len(waits)

    named = {}
    for e in suite:
        v, n = e.get("verb"), e.get("name")
        if not isinstance(v, str) or not isinstance(n, str):
            without["names"] += 1
            continue
        row = named.setdefault((v, n), {"verb": v, "name": n, "runs": 0, "passes": 0, "fails": 0, "interruptions": 0, "seconds": 0})
        row["runs"] += 1
        which = {"pass": "passes", "fail": "fails", "interrupted": "interruptions"}.get(e.get("result"))
        if which:
            row[which] += 1
        row["seconds"] += seconds_of(e) or 0
    names = sorted(named.values(), key=lambda r: (-r["seconds"], -r["runs"], r["verb"], r["name"]))

    passes_of, superseded = {}, {"passes": 0, "seconds": 0}
    for e in suite:
        if e.get("result") != "pass":
            continue
        k = key_of(e, ("verb", "name", "head"))
        if k is None:
            without["superseded"] += 1
            continue
        passes_of.setdefault(k[:2], []).append(e)
    for passes in passes_of.values():
        later = set()                                      # the heads of the later passes of this name
        for e in reversed(passes):
            if later - {e["head"]}:
                superseded["passes"] += 1
                superseded["seconds"] += seconds_of(e) or 0
            later.add(e["head"])

    def reruns(fields, which):
        failed, count, passed = set(), 0, 0
        for e in suite:
            k = key_of(e, fields)
            if k is None:
                without[which] += 1
                continue
            if k in failed:
                count += 1
                passed += e.get("result") == "pass"
            if e.get("result") == "fail":
                failed.add(k)
        return {"runs": count, "passed": passed}
    rerun = {"by_head": reruns(("head", "tree", "command", "environment_id"), "reruns_head"), "by_tree": reruns(("tree", "command", "environment_id"), "reruns_tree")}

    interrupted = {}
    for e in suite:
        if e.get("result") == "interrupted":
            if isinstance(e.get("head"), str):
                interrupted[e["head"]] = interrupted.get(e["head"], 0) + 1
            else:
                without["interruptions"] += 1
    heads = sorted(({"head": h, "interruptions": c} for h, c in interrupted.items() if c > 1), key=lambda r: (-r["interruptions"], r["head"]))

    timed = {}
    for e in suite:
        if e.get("result") != "pass":
            continue
        k = key_of(e, ("command", "environment_id"))
        if k is None or seconds_of(e) is None:
            without["commands"] += 1
            continue
        timed.setdefault(k, []).append(seconds_of(e))
    commands = sorted(({"command": c, "environment_id": env, "passes": len(s), "median_seconds": rank(s, 50), "p90_seconds": rank(s, 90), "last_seconds": s[-3:]}
                       for (c, env), s in timed.items()), key=lambda r: (-r["passes"], r["command"], r["environment_id"] or ""))

    by_gate, late = {}, {"fails": 0, "seconds_before": 0}
    for e in suite:
        rows = e.get("gates")
        if not isinstance(rows, list):
            without["gates"] += 1
            continue
        spent, slowest = 0, None                           # the seconds of the gates of this run that ended before, and the longest of them
        for g in rows:
            if not isinstance(g, dict) or not isinstance(g.get("name"), str) or not isinstance(g.get("result"), str):
                without["gate_rows"] += 1
                continue
            if g["result"] not in ("pass", "fail"):
                continue                                   # a gate that did not run, or that another one covers, has no figure of its own
            row = by_gate.setdefault(g["name"], {"name": g["name"], "passes": 0, "fails": 0, "late_fails": 0, "late_seconds_before": 0, "seconds": []})
            row["passes" if g["result"] == "pass" else "fails"] += 1
            s = g.get("seconds") if whole(g.get("seconds")) else None
            if s is None:
                without["gate_seconds"] += 1
                continue
            row["seconds"].append(s)
            if g["result"] == "fail" and slowest is not None and slowest > s:
                row["late_fails"] += 1
                row["late_seconds_before"] += spent
                late["fails"] += 1
                late["seconds_before"] += spent
            spent += s
            slowest = s if slowest is None else max(slowest, s)
    gates = []
    for name in sorted(by_gate):
        row = by_gate[name]
        row["median_seconds"] = rank(row.pop("seconds"), 50)
        gates.append(row)

    return {"schema": SCHEMA, "kind": STATS_KIND, "since": None if since is None else time_text(since), "suite_entries": len(suite), "duplicate_ids": duplicates,
            "results": results, "queue_wait": {"seconds": sum(waits), "runs": len(waits)}, "names": names, "superseded_passes": superseded,
            "reruns": rerun, "interrupted_heads": heads, "commands": commands, "gates": gates, "late_gate_fails": late, "without": without,
            "evidence": evidence_figures(entries, since)}


def hours(seconds):
    return "%.1f" % (seconds / 3600.0)


def cut(text, n):
    text = vis(text)
    return text if len(text) <= n else text[:n - 3] + "..."


def grid(rows):
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return ["  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in rows]


def number(v):
    return "-" if v is None else str(v)


def stats_text(project, doc):
    """The text of the figures: hours with one decimal (the document has the seconds), at most TEXT_NAMES names, the commands cut at TEXT_COMMAND."""
    if not doc["suite_entries"]:
        return "no suite entries of %s%s\n" % (project, "" if doc["since"] is None else " since " + doc["since"]) + evidence_text(doc["evidence"])
    r = doc["results"]
    out = ["%d suite %s of %s%s" % (doc["suite_entries"], "run" if doc["suite_entries"] == 1 else "runs", project, "" if doc["since"] is None else " since " + doc["since"]), ""]
    out += grid([("RESULT", "RUNS", "HOURS", "MEDIAN_S")] + [(k, str(r[k]["runs"]), hours(r[k]["seconds"]), number(r[k]["median_seconds"])) for k in ("total",) + RESULTS])
    out.append("queue wait: %s hours (recorded for %d runs)" % (hours(doc["queue_wait"]["seconds"]), doc["queue_wait"]["runs"]))
    out += ["", "by name, the %d with the most hours:" % TEXT_NAMES if len(doc["names"]) > TEXT_NAMES else "by name:"]
    out += grid([("VERB", "NAME", "RUNS", "PASS", "FAIL", "INTERRUPTED", "HOURS")]
                + [(n["verb"], cut(n["name"], TEXT_COMMAND), str(n["runs"]), str(n["passes"]), str(n["fails"]), str(n["interruptions"]), hours(n["seconds"]))
                   for n in doc["names"][:TEXT_NAMES]])
    if len(doc["names"]) > TEXT_NAMES:
        out.append("(%d more with fewer hours are left out; --json has all)" % (len(doc["names"]) - TEXT_NAMES))
    s = doc["superseded_passes"]
    out += ["", "superseded passes: %d, %s hours (a pass that a later pass of the same verb and name on another head follows: it cannot have been the last one)" % (s["passes"], hours(s["seconds"]))]
    out.append("reruns of a key that already had a fail: %d by head, %d of them passed; %d by tree, %d of them passed"
               % (doc["reruns"]["by_head"]["runs"], doc["reruns"]["by_head"]["passed"], doc["reruns"]["by_tree"]["runs"], doc["reruns"]["by_tree"]["passed"]))
    out.append("heads with more than one interruption: %s" % (len(doc["interrupted_heads"]) or "none"))
    out += ["  %s  %d" % (short(h["head"]), h["interruptions"]) for h in doc["interrupted_heads"][:TEXT_HEADS]]
    if len(doc["interrupted_heads"]) > TEXT_HEADS:
        out.append("  (%d more; --json has all)" % (len(doc["interrupted_heads"]) - TEXT_HEADS))
    if doc["commands"]:
        out += ["", "passes by command and environment id (nearest-rank percentiles; the last three of the seconds, oldest first):"]
        out += grid([("PASSES", "MEDIAN_S", "P90_S", "LAST_S", "ENV", "COMMAND")]
                    + [(str(c["passes"]), number(c["median_seconds"]), number(c["p90_seconds"]), ",".join(map(str, c["last_seconds"])),
                        "-" if c["environment_id"] is None else cut(c["environment_id"], 12), cut(c["command"], TEXT_COMMAND)) for c in doc["commands"]])
    if doc["gates"]:
        out += ["", "gates (a fail is late when a slower gate had ended before it in the same run):"]
        out += grid([("GATE", "PASS", "FAIL", "MEDIAN_S", "LATE_FAILS", "SECONDS_BEFORE")]
                    + [(cut(g["name"], TEXT_COMMAND), str(g["passes"]), str(g["fails"]), number(g["median_seconds"]), str(g["late_fails"]), str(g["late_seconds_before"]))
                       for g in doc["gates"]])
        out.append("late fails: %d, with %s hours spent before them" % (doc["late_gate_fails"]["fails"], hours(doc["late_gate_fails"]["seconds_before"])))
    left = ["%s %d" % (k, v) for k, v in doc["without"].items() if v]
    if left:
        out += ["", "left out of a figure for a missing field: " + ", ".join(left)]
    if doc["duplicate_ids"]:
        out.append("%d line(s) with an id already counted were left out" % doc["duplicate_ids"])
    return "\n".join(out) + "\n" + evidence_text(doc["evidence"], "\n")


def evidence_text(ev, before=""):
    """The lines of the check and hand runs (qargi suite run), none when there was none: their runs and hours by result. They are evidence, no verdict."""
    if not any(ev[k]["total"]["runs"] for k in EVIDENCE_KINDS) and not ev["unplaced"]:
        return ""
    out = ["runs of qargi suite run (evidence, no verdict: not in the figures above):"]
    for k, what in (("check", "check (--at REV)"), ("hand", "hand (without --at)")):
        r = ev[k]
        out.append("  %s: %d, %s hours; pass %d, fail %d, interrupted %d" % (what, r["total"]["runs"], hours(r["total"]["seconds"]), r["pass"]["runs"], r["fail"]["runs"], r["interrupted"]["runs"]))
    if ev["unplaced"]:
        out.append("  %d left out: their start cannot be placed against --since" % ev["unplaced"])
    return before + "\n".join(out) + "\n"


# ---- the read command ---------------------------------------------------------------------------------------------------------

def short(sha):
    return sha[:8] if isinstance(sha, str) and sha else "-"


def cell(v):
    return "-" if v is None or v == "" else vis(v)


def table(entries):
    rows = [("TIME", "KIND", "NAME", "HEAD", "TREE", "RESULT", "SECONDS", "ATTEMPT", "ID")]
    for e in entries:
        suite = e.get("entry_kind") in ("suite",) + EVIDENCE_KINDS     # a run: its name, head and result (a hand run has no head)
        rows.append((cell(e.get("time")), cell(e.get("entry_kind")), cell(e.get("name") if suite else e.get("slug")),
                     short(e.get("head") if suite else e.get("base_sha")), short(e.get("tree")),
                     cell(e.get("result") if suite else e.get("verdict")) + (" (sign-off)" if isinstance(e.get("signoff"), dict) else ""), cell(e.get("seconds")), cell(e.get("attempt")), cell(e.get("id"))))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in rows) + "\n"


SHOW_ORDER = ("id", "entry_kind", "project", "time", "verb", "name", "branch", "host", "head", "tree", "result", "status", "attempt", "started", "ended", "seconds", "queue_wait_s",
              "load_start", "load_end", "command", "environment_id", "log", "run", "slug", "verdict", "report_sha256", "base", "base_sha", "role",
              "class", "profile", "runtime", "model", "vendor", "tests_run")


def log_note(path):
    """What `show` adds to the log line: a pruned log is said to be gone (the entry keeps its path)."""
    return "" if not isinstance(path, str) or os.path.isfile(path) else " (the file is gone)"


def show_text(e):
    """The text of an entry. A review entry that lacks one of the REQUESTED fields, or has null in it, is shown with `unknown` there; --json prints it as stored."""
    if e.get("entry_kind") == "review":
        e = dict(e, **{k: UNKNOWN for k in REQUESTED if e.get(k) is None})
    lines = []
    for k in SHOW_ORDER:
        if k in e and k not in ("gates", "failing_tests"):
            v = e[k]
            lines.append("%s: %s%s" % (k, cell(", ".join(map(str, v)) if isinstance(v, list) else v), log_note(v) if k == "log" else ""))
    for k, v in sorted(e.items()):
        if k not in SHOW_ORDER and k not in ("schema", "kind", "gates", "failing_tests", "failing_total"):
            lines.append("%s: %s" % (vis(k), cell(json.dumps(v, sort_keys=True) if isinstance(v, (list, dict)) else v)))
    if e.get("gates"):
        lines.append("gates:")
        for g in e["gates"]:
            lines.append("  %s: %s%s" % (cell(g.get("name")), cell(g.get("result")), "" if g.get("seconds") is None else " (%ss)" % g["seconds"]))
    if "failing_tests" in e:
        total = e.get("failing_total", len(e["failing_tests"]))
        lines.append("failing tests: %s" % (total if total else "none") + (" (the first %d are listed)" % len(e["failing_tests"]) if total > len(e["failing_tests"]) else ""))
        lines += ["  " + vis(n) for n in e["failing_tests"]]
    return "\n".join(lines) + "\n"


def document(kind, doc):
    """The text of a document of a kind, checked against its registry file before it is printed (R-J9)."""
    try:
        text = json.dumps(doc, sort_keys=True, ensure_ascii=True, indent=1, allow_nan=False) + "\n"
    except (ValueError, TypeError) as e:
        raise Defect("the document of %s cannot be written as JSON (%s)" % (kind, e))
    try:
        found = K.validate(K.registry_path(kind), text)
    except K.RegistryError as e:
        raise Defect("the document of %s cannot be checked: %s" % (kind, e))
    if found:
        raise Defect("the document of %s breaks its registry file at %s %s: %s" % (kind, found[0].rule, found[0].path, found[0].message))
    return text


def emit(text):
    try:
        sys.stdout.write(text)
        sys.stdout.flush()
    except (OSError, ValueError) as e:
        print("qargi: cannot write the report: %s" % (getattr(e, "strerror", None) or e), file=sys.stderr)
        return 1
    return 0


def project_in_effect(name):
    if name:
        return name
    from help import infer_project
    return infer_project()


def repair_main(project):
    import marshal_refs
    import procenv
    if marshal_refs.in_member_run():
        raise HistoryError("history repair is not available in a member run: the history is the lead's; report what you need in your task output")
    if os.environ.get("QARGI_ACTOR"):                      # the one form of history that writes: the table of a coordinator's verbs lists history as one that reads
        raise HistoryError("history repair is refused under a coordinator label (QARGI_ACTOR): the history is the lead's; the lead runs it")
    done = repair(project)
    if done is None:
        return emit("the history of %s can be read whole: nothing was changed\n" % project)
    what = "%s: %d line(s) and %d file(s) moved to %s; %d sign-off(s) void" % (project, len(done["lines"]), len(done["moved"]), done["path"], done["void"])
    procenv.audit("history:repair", what)
    out = ["moved line %d%s: %s" % (n, "" if r else " (no review)", vis(l.decode("utf-8", "replace"))[:200]) for n, l, r in done["lines"]]
    out += ["moved %s" % vis(p) for p in done["moved"]] + ["kept: %s" % done["path"]]
    if done["void"]:
        out.append("what was moved may hold a review that says revise, so the %d sign-off(s) of now count no more: review a head that still needs one again (qargi feature review NAME)" % done["void"])
    return emit("\n".join(out) + "\n")


def read_main(argv):
    p = argparse.ArgumentParser(prog="qargi history", allow_abbrev=False)
    p.add_argument("action", nargs="?", choices=("show", "stats", "repair"))
    p.add_argument("id", nargs="?")
    p.add_argument("--project")
    p.add_argument("--kind", choices=ENTRY_KINDS)
    p.add_argument("--head")
    p.add_argument("--base")
    p.add_argument("--limit", type=int)
    p.add_argument("--since")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    if (a.action == "show") != (a.id is not None):
        p.error("usage: qargi history show ID [--project P] [--json] | qargi history stats [--project P] [--since DATE] [--json]")
    if a.action == "show" and (a.kind or a.head or a.base is not None or a.limit is not None):
        p.error("--kind, --head, --base and --limit belong to the list, not to show")
    if a.action == "stats" and (a.kind is not None or a.head is not None or a.base is not None or a.limit is not None):
        p.error("--kind, --head, --base and --limit belong to the list, not to stats")
    if a.action == "repair" and (a.kind is not None or a.head is not None or a.base is not None or a.limit is not None or a.json):
        p.error("usage: qargi history repair [--project P]")
    if a.since is not None and a.action != "stats":
        p.error("--since belongs to stats")
    since = None
    if a.since is not None:
        since = time_of(a.since)
        if since is None:
            p.error("--since is a date YYYY-MM-DD or a UTC time YYYY-MM-DDTHH:MM:SSZ")
    if a.head is not None and not HEX_RE.match(a.head):
        p.error("--head is a hex prefix of a commit sha, 4 to 64 digits")
    if a.base is not None and not (0 < len(a.base) <= MAX_NAME and a.base.isprintable()):
        p.error("--base is the name of a branch, 1 to %d printable characters" % MAX_NAME)
    if a.limit is not None and not 1 <= a.limit <= MAX_LIMIT:
        p.error("--limit is a number from 1 to %d" % MAX_LIMIT)
    project = project_in_effect(a.project)
    if not project or not PROJECT_RE.match(project):
        p.error("name a project with --project P")
    try:
        if a.action == "repair":
            return repair_main(project)
        entries, skipped = read(project)
        if a.action == "stats":
            doc = dict(figures(entries, since), project=project, skipped=skipped)
            return emit(document(STATS_KIND, doc) if a.json else stats_text(project, doc))
        if a.action == "show":
            if not HEX_RE.match(a.id):
                p.error("ID is a hex prefix of an entry id, 4 to 64 digits")
            found = [e for e in entries if e["id"].startswith(a.id)]
            if len(found) != 1:
                print("qargi: %s" % ("no history entry of %s has the id %s" % (project, a.id) if not found else "%d history entries of %s start with %s: give more of the id" % (len(found), project, a.id)), file=sys.stderr)
                return 1
            return emit(document(ENTRY_KIND, found[0]) if a.json else show_text(found[0]))
        chosen = select(entries, a.kind, a.head, a.base)
        chosen.reverse()                                   # newest first
        limit = a.limit or DEFAULT_LIMIT
        shown = chosen[:limit]
        if a.json:
            return emit(document(LIST_KIND, {"schema": SCHEMA, "kind": LIST_KIND, "project": project, "matched": len(chosen), "skipped": skipped, "entries": shown}))
        text = table(shown) if shown else "no history entry of %s%s\n" % (project, " matches" if entries else "")
        if len(chosen) > len(shown):
            text += "(%d more; --limit N shows more)\n" % (len(chosen) - len(shown))
        return emit(text)
    except Defect as e:
        print("qargi: %s; this is a defect of qargi, not of the history" % e, file=sys.stderr)
        return 70
    except HistoryError as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 1


def main(argv):
    return read_main(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

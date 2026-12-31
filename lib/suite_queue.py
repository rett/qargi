#!/usr/bin/env python3
"""The queue of the whole-suite runs of one user: two of them never overlap on one host. Used through lib/suite_queue.sh and lib/suite.sh.

The flock on $QARGI_STATE/suite-queue/lock is the authority; the records beside it are advisory. The shell that runs the suite holds the descriptor, and what
the suite starts never has it. Only the first live waiter tries the flock, which makes the order first in, first out.
Exit of acquire: 0 taken, 1 an error, 2 a wrong call, 3 the owner is gone, 4 the bound ran out, 5 the holder is a parent of the owner. Of quiet: 0, 1, 3 and
4 (still loaded, or too little space). Of status: 70 for a document that fails its registry file."""
import argparse
import calendar
import errno
import fcntl
import json
import math
import os
import re
import signal
import stat
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import lane as L

KIND = "qargi-suite-queue"
SCHEMA = 1
LOCK = "lock"
RECORD = "holder.json"
WAIT = "wait."
POLL = 0.2
EX_BUSY = 4
EX_GONE = 3
EX_REENTRY = 5
RETRIES = 3         # more tries of the flock, PAUSE apart: a probe of `suite status` holds the lock for a moment only
PAUSE = 0.02
GRACE = 1.0         # seconds a waiter sees a held slot without a record before it says so: a hand-over passes in milliseconds
MAX_EXPECT = 30 * 86400     # an expected length above this reads as unknown
MAX_MINUTES = 1440  # lib/suite.sh says it too
MAX_TIME = 253402214400     # the last day of the year 9999: a later time is unknown
UTC = "%Y-%m-%dT%H:%M:%SZ"
NOTHING = object()   # describe() was given no record to go by: it reads one
TEXT = re.compile(r"[^A-Za-z0-9._:@+/ -]")
HEAD = re.compile(r"^[0-9a-f]{7,64}$")
PROJECT = re.compile(r"^[a-z][a-z0-9]{0,23}$")
QUIET = "quiet.json"   # {schema, load_per_cpu, wait_s, free_mib}; no file, no setting
QUIET_POLL = 1.0
QUIET_LOAD = re.compile(r"^[0-9]{1,2}(\.[0-9]{1,2})?$")
QUIET_WAIT_MAX = 86400
QUIET_FREE_MAX = 16 * 1024 * 1024


class QueueError(Exception):
    pass


class Defect(QueueError):
    """A document that fails the registry file of its own kind: a defect of qargi, never of the queue."""


def text(value, limit=80):
    """What another process wrote is never printed as it is."""
    return TEXT.sub("", value).strip()[:limit] if isinstance(value, str) else ""


def whole(value, high=2 ** 40):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= high else None


def queue_dir(state):
    return os.path.join(state, "suite-queue")


def prepare(state):
    """Made when missing (700, 600); a link in their place is refused."""
    d = queue_dir(state)
    try:
        if os.path.islink(d):
            raise QueueError("%s is a link" % d)
        os.makedirs(state, exist_ok=True)
        try:
            os.mkdir(d, 0o700)
        except FileExistsError:
            pass
        if not stat.S_ISDIR(os.lstat(d).st_mode):
            raise QueueError("%s is not a directory" % d)
        if os.lstat(d).st_mode & 0o077:
            os.chmod(d, 0o700)
        fd = os.open(os.path.join(d, LOCK), os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            if os.fstat(fd).st_mode & 0o077:
                os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
    except OSError as e:
        raise QueueError("cannot make %s: %s" % (d, e.strerror or e))
    return d


def who(pid):
    """{pid, start}, or None when it is not alive."""
    start = L.token(pid)
    return None if start is None else {"pid": pid, "start": start}


def ancestors(pid):
    """Nearest first; empty where there is no /proc."""
    out = []
    while pid > 1:
        try:
            with open("/proc/%d/status" % pid) as f:
                pid = next((int(l.split()[1]) for l in f if l.startswith("PPid:")), 0)
        except (OSError, ValueError, IndexError):
            break
        if pid <= 1 or pid in out:
            break
        out.append(pid)
    return out


def info(project, verb, name, head, expect=(None, False)):
    """`expect` is (seconds, approximate); an unknown length (None) adds no field."""
    head = head if isinstance(head, str) and HEAD.match(head) else ""
    project = project if isinstance(project, str) and PROJECT.match(project) else ""
    out = {"project": project, "verb": text(verb, 40), "name": text(name, 80), "head": head}
    if expect[0] is not None:
        out.update(expected_s=expect[0], expected_approx=bool(expect[1]))
    return out


def expected_of(state, project, command, env_id):
    """(seconds, approximate), or (None, False). Advice: whatever goes wrong here, the run goes on without it."""
    try:
        import history as H
        if not stat.S_ISREG(os.lstat(H.history_path(project, state)).st_mode):         # a FIFO in its place would block the run that asks
            return None, False
        seconds, near = H.expected(H.read(project, state, warn=False)[0], command, env_id)
    except Exception:
        return None, False
    return (None, False) if whole(seconds, MAX_EXPECT) is None else (seconds, near)


def _write(path, doc):
    L._atomic(path, (json.dumps(doc, sort_keys=True) + "\n").encode("utf-8"))


def _clean(doc, extra):
    """The fields as plain values; None when it names no process."""
    pid, start = whole(doc.get("pid"), 2 ** 31), doc.get("start")
    if not pid or not isinstance(start, str) or not re.fullmatch(r"[0-9]{1,24}", start):
        return None
    out = {"pid": pid, "start": start, "project": text(doc.get("project"), 24), "verb": text(doc.get("verb"), 40), "name": text(doc.get("name"), 80),
           "head": doc.get("head") if isinstance(doc.get("head"), str) and HEAD.match(doc["head"]) else "",
           "expected": whole(doc.get("expected_s"), MAX_EXPECT)}
    out["approx"] = out["expected"] is not None and doc.get("expected_approx") is not False     # a length that does not say how it was found is a guess
    out.update(extra)
    return out


def read_holder(d):
    """The record, or None. Whether its process lives is for the caller: see live_holder."""
    doc = L._read(os.path.join(d, RECORD))
    if doc is None:
        return None
    return _clean(doc, {"started": whole(doc.get("started"), 2 ** 40)})


def live_holder(d):
    rec = read_holder(d)
    return rec if rec and L.alive(rec["pid"], rec["start"]) else None


def waiters(d, remove=False):
    """In the order they began to wait. `remove` deletes the files of processes that are gone, and nothing else."""
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        m = re.fullmatch(re.escape(WAIT) + r"([0-9]{1,9})\.([0-9]{1,24})", n)
        if not m:
            continue
        pid, start = int(m.group(1)), m.group(2)
        path = os.path.join(d, n)
        if not L.alive(pid, start):
            if remove:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            continue
        doc = L._read(path) or {}
        enq = whole(doc.get("enqueued"), 2 ** 63)
        if enq is None:
            try:
                enq = os.lstat(path).st_mtime_ns
            except OSError:
                enq = 0
        row = _clean(dict(doc, pid=pid, start=start), {"enqueued": enq})
        if row:
            out.append(row)
    return sorted(out, key=lambda w: (w["enqueued"], w["pid"]))


def waiter_path(d, me):
    return os.path.join(d, "%s%d.%s" % (WAIT, me["pid"], me["start"]))


def holder_text(rec):
    return " ".join(w for w in (rec["project"], rec["verb"], rec["name"]) if w) or "unknown"


def age_text(seconds):
    return L.age_text(seconds)


def minutes(seconds):
    return max(int(math.ceil(seconds / 60.0)), 1)


def length_text(seconds, near):
    return "unknown" if seconds is None else "%s%d min" % ("~" if near else "", minutes(seconds))


def clock_text(when, near, now):
    return ("~" if near else "") + time.strftime("%H:%M" if abs(when - now) < 86400 else "%Y-%m-%d %H:%M", time.localtime(when))


def forecast(held, rec, ws, now):
    """(end of the holder, [(start, approximate)] of ws), None for an unknown time. For a reader only: nothing decides from it."""
    now = int(now)
    end, at, near = None, None, False
    if rec:
        if rec["started"] is not None and rec["expected"] is not None and rec["started"] + rec["expected"] < MAX_TIME:
            end = rec["started"] + rec["expected"]
            at, near = max(end, now), rec["approx"] or end < now
    elif held is False:
        at = now
    starts = []
    for w in ws:
        starts.append((at, near and at is not None))
        if rec and (w["pid"], w["start"]) == (rec["pid"], rec["start"]):
            continue                                    # it has just taken the slot and its waiter file is not removed yet: its length is counted already
        at = None if at is None or w["expected"] is None or at + w["expected"] >= MAX_TIME else at + w["expected"]
        near = near or w["approx"]
    return end, starts


def lock_held(d):
    """True, False, or None when that cannot be told. It may probe the lock for a moment (lib/lane.py held())."""
    h = L.held(os.path.join(d, LOCK))
    return None if h is None or h == L.UNKNOWN else bool(h)


def describe(d, ahead, now=None, raw=NOTHING, ws=()):
    """The line of the wait for the place `ahead` of `ws`. `raw`: the record the caller decided on, so the line does not say what a second read finds."""
    now = now or time.time()
    gone = read_holder(d) if raw is NOTHING else raw
    rec = gone if gone and L.alive(gone["pid"], gone["start"]) else None
    held = True if rec else lock_held(d)
    if rec and rec["started"] is not None:
        who_ = "holder is %s (running %s)" % (holder_text(rec), age_text(now - rec["started"]))
    elif rec:
        who_ = "holder is %s" % holder_text(rec)
    elif held and gone:
        who_ = "holder is %s, whose verb is gone (its suite still holds the slot)" % holder_text(gone)
    elif held:
        who_ = "holder is not recorded"
    else:
        who_ = "no holder, the run ahead takes the slot"
    start, near = (forecast(held, rec, ws, now)[1][ahead:] or [(None, False)])[0]
    return "qargi: suite queue: position %d, %s%s" % (ahead + 1, who_, "" if start is None else ", starts about " + clock_text(start, near, now))


def try_flock(fd, again=0, pause=PAUSE):
    """False when another open file description holds it. The retries are for a probe (lib/lane.py), which holds the lock for a moment only."""
    for i in range(again + 1):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError as e:
            if e.errno not in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                raise QueueError("cannot take the lock: %s" % (e.strerror or e))
        if i < again:
            time.sleep(pause)
    return False


def acquire(d, fd, owner, inf, bound=None, err=None, poll=POLL, clock=time.monotonic, parents=None, wall=time.time):
    """(ok | busy | gone | reentry, waited seconds, holder text). reentry: the holder is a parent of the owner, so the run would wait for itself for ever. The
    waiter file is removed whatever way this ends. `wall` is only for the times that are printed."""
    err = err if err is not None else sys.stderr
    me = who(owner)
    if me is None:
        return "gone", 0, ""
    parents = set(ancestors(owner) if parents is None else parents)
    path = waiter_path(d, me)
    doc = dict(inf, schema=SCHEMA, pid=me["pid"], start=me["start"], enqueued=time.time_ns())

    def put():
        try:
            _write(path, doc)
        except OSError as e:
            raise QueueError("cannot write %s: %s" % (path, e.strerror or e))

    def take(again=0):
        """The flock, then the record; False when another open file description holds the slot."""
        if not try_flock(fd, again):
            return False
        try:
            _write(os.path.join(d, RECORD), dict(inf, schema=SCHEMA, pid=me["pid"], start=me["start"], started=int(time.time())))
        except OSError:
            pass                                        # the record is advisory: a slot that is held is held
        return True

    put()
    t0, shown, had_to_wait = clock(), None, False
    seen, since = None, t0
    try:
        while True:
            if not L.alive(me["pid"], me["start"]):
                return "gone", 0, ""
            ws = waiters(d, remove=True)
            ahead = next((i for i, w in enumerate(ws) if w["pid"] == me["pid"] and w["start"] == me["start"]), None)
            if ahead is None:                           # the file was removed under us: it stands again, with the time it always had
                put()
                continue
            if ahead == 0 and take():
                return "ok", int(math.ceil(clock() - t0)) if had_to_wait else 0, ""
            had_to_wait = True
            raw = read_holder(d)                        # read once a poll: the key, the grace and the line all go by this one read
            rec = raw if raw and L.alive(raw["pid"], raw["start"]) else None
            if rec and rec["pid"] in parents:
                return "reentry", 0, holder_text(rec)
            key = (ahead, rec["pid"] if rec else None, rec["start"] if rec else None)
            if key != seen:
                seen, since = key, clock()
            # no record at all is what a hand-over looks like for a moment: it gets a line only when it lasts
            unsettled = raw is None
            if key != shown and (not unsettled or clock() - since >= GRACE):
                print(describe(d, ahead, wall(), raw, ws), file=err)
                err.flush()
                shown = key
            elapsed = clock() - t0
            if bound is not None and elapsed >= bound:
                if ahead == 0 and take(RETRIES):        # the bound is no reason to give up on a slot that a probe of `suite status` holds for a moment
                    return "ok", int(math.ceil(clock() - t0)), ""
                return "busy", int(elapsed), holder_text(rec) if rec else "unknown"      # rounded down: never less than the bound
            time.sleep(poll if bound is None else max(min(poll, bound - elapsed), 0.005))
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def release(d, owner):
    """The caller closes its descriptor only after this: the other way round the unlink could remove the record of a successor."""
    me = who(owner)
    if me is None:
        return
    rec = read_holder(d)
    if rec and rec["pid"] == me["pid"] and rec["start"] == me["start"]:
        try:
            os.unlink(os.path.join(d, RECORD))
        except OSError:
            pass
    try:
        os.unlink(waiter_path(d, me))
    except OSError:
        pass


def status_data(state, now=None):
    now = now or time.time()
    d = queue_dir(state)
    if not os.path.isdir(d):
        return {"schema": SCHEMA, "kind": KIND, "state": "free", "holder": None, "waiting": []}
    held = lock_held(d)
    rec = live_holder(d)
    if held is False:
        word, rec = "free", None
    elif held is True:
        word = "held"
    else:
        word = "held" if rec else "unknown"
    ws = waiters(d)
    end, starts = forecast(held, rec, ws, now)
    holder = None
    if rec:
        holder = {"pid": rec["pid"], "project": rec["project"] or None, "verb": rec["verb"], "name": rec["name"], "head": rec["head"] or None,
                  "age_seconds": max(int(now - rec["started"]), 0) if rec["started"] is not None else 0,
                  "expected_seconds": rec["expected"], "expected_approximate": rec["approx"], "ends_at": utc_text(end),
                  "overdue_seconds": None if end is None else max(int(now - end), 0)}
    waiting = [{"position": i + 1, "pid": w["pid"], "project": w["project"] or None, "verb": w["verb"], "name": w["name"], "head": w["head"] or None,
                "waiting_seconds": max(int(now - w["enqueued"] / 1e9), 0), "expected_seconds": w["expected"], "expected_approximate": w["approx"],
                "starts_at": utc_text(starts[i][0]), "starts_approximate": starts[i][1]} for i, w in enumerate(ws)]
    return {"schema": SCHEMA, "kind": KIND, "state": word, "holder": holder, "waiting": waiting}


def utc_text(when):
    return None if when is None else time.strftime(UTC, time.gmtime(when))


def time_text(utc, near, now):
    return clock_text(calendar.timegm(time.strptime(utc, UTC)), near, now)


def ends_text(h, now):
    if h["ends_at"] is None:
        return "?"
    return "ends about " + time_text(h["ends_at"], h["expected_approximate"], now) + (", %d min past" % minutes(h["overdue_seconds"]) if h["overdue_seconds"] else "")


def beside_note(state, now=None):
    """Advice: empty when it cannot be worked out, and the member run goes on."""
    now = now or time.time()
    try:
        doc = status_data(state, now)
        h = doc["holder"]
        if doc["state"] != "held":
            return ""
        until = ""
        if h and h["ends_at"] is not None:
            when = time_text(h["ends_at"], h["expected_approximate"], now)
            until = ", %d min past its expected end (about %s)" % (minutes(h["overdue_seconds"]), when) if h["overdue_seconds"] else " until about " + when
        return "a whole-suite run holds this host%s: checks of this member run beside it" % until
    except Exception:
        return ""


def status_text(doc, now=None):
    now = now or time.time()
    word = doc["state"]
    if doc["holder"] is None and not doc["waiting"]:
        return "suite queue: %s; nothing waits\n" % ("free" if word == "free" else word + ", holder not recorded")
    rows = [("POSITION", "PROJECT", "VERB", "NAME", "HEAD", "AGE", "PID", "EXPECTED")]
    h = doc["holder"]
    if h:
        rows.append(("holder", h["project"] or "-", h["verb"] or "-", h["name"] or "-", (h["head"] or "-")[:8], age_text(h["age_seconds"]), str(h["pid"]), ends_text(h, now)))
    for w in doc["waiting"]:
        rows.append((str(w["position"]), w["project"] or "-", w["verb"] or "-", w["name"] or "-", (w["head"] or "-")[:8], age_text(w["waiting_seconds"]), str(w["pid"]),
                     "?" if w["starts_at"] is None else "starts about " + time_text(w["starts_at"], w["starts_approximate"], now)))
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    head = "suite queue: %s%s" % (word, "" if h else ", holder not recorded")
    return head + "\n" + "\n".join("  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in rows) + "\n"


def document(doc):
    """Checked against its registry file before it is printed."""
    import jsonkind as K
    try:
        out = json.dumps(doc, sort_keys=True, ensure_ascii=True, indent=1, allow_nan=False) + "\n"
    except (ValueError, TypeError) as e:
        raise Defect("the document of %s cannot be written as JSON (%s)" % (KIND, e))
    try:
        found = K.validate(K.registry_path(KIND), out)
    except K.RegistryError as e:
        raise Defect("the document of %s cannot be checked: %s" % (KIND, e))
    if found:
        raise Defect("the document of %s breaks its registry file at %s %s: %s" % (KIND, found[0].rule, found[0].path, found[0].message))
    return out


def emit(out):
    try:
        sys.stdout.write(out)
        sys.stdout.flush()
    except (OSError, ValueError) as e:
        print("qargi: cannot write the report: %s" % (getattr(e, "strerror", None) or e), file=sys.stderr)
        return 1
    return 0


def _stop(signum, frame):
    raise SystemExit(128 + signum)


def acquire_main(a):
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):    # a signal ends the wait through the `finally` that removes the waiter file (a background job starts with SIGINT ignored)
        signal.signal(s, _stop)
    try:
        d = queue_dir(a.state)
        if not stat.S_ISREG(os.fstat(a.fd).st_mode):
            raise QueueError("descriptor %d is not the lock file" % a.fd)
        expect = (None, False)
        if a.expect_minutes is not None:
            expect = (a.expect_minutes * 60, False)
        elif a.command is not None:
            expect = expected_of(a.state, a.project, a.command, a.env_id)
        status, waited, holder = acquire(d, a.fd, a.owner, info(a.project, a.verb, a.name, a.head, expect), a.bound, poll=a.poll)
    except (QueueError, OSError) as e:
        print("qargi: suite queue: %s" % (getattr(e, "strerror", None) or e), file=sys.stderr)
        return 1
    lines = ["status=%s" % status, "waited=%d" % waited, "expected=%s" % length_text(*expect)]
    if status in ("busy", "reentry"):
        lines.append("holder=%s" % holder)
    if a.result:
        try:
            L._atomic(a.result, ("\n".join(lines) + "\n").encode("utf-8"))
        except OSError as e:
            print("qargi: suite queue: cannot write %s: %s" % (a.result, e.strerror or e), file=sys.stderr)
            return 1
    return {"ok": 0, "busy": EX_BUSY, "gone": EX_GONE, "reentry": EX_REENTRY}[status]


def quiet_path(state):
    return os.path.join(queue_dir(state), QUIET)


def quiet_load_value(text_):
    if not isinstance(text_, str) or not QUIET_LOAD.fullmatch(text_):
        return None
    v = float(text_)
    return v if 0 < v <= 64 else None


def quiet_read(state):
    """None when there is none. A file that is no setting is a QueueError: a host that set a bound is not run as one without it."""
    path = quiet_path(state)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise QueueError("the quiet setting %s cannot be read (%s)" % (path, e.strerror or e))
    try:
        with os.fdopen(fd, "rb") as f:
            raw = f.read(4097)
        doc = json.loads(raw.decode("utf-8")) if len(raw) <= 4096 else None
    except (OSError, ValueError):
        doc = None
    ok = isinstance(doc, dict) and set(doc) == {"schema", "load_per_cpu", "wait_s", "free_mib"} and doc["schema"] == 1
    load = quiet_load_value(doc.get("load_per_cpu")) if ok else None
    wait = whole(doc.get("wait_s"), QUIET_WAIT_MAX) if ok else None
    free = doc.get("free_mib") if ok else None
    if load is None or wait is None or not (free is None or whole(free, QUIET_FREE_MAX)):
        raise QueueError("the quiet setting %s is not one that qargi suite quiet writes: set it again (qargi suite quiet --load L --wait S) or remove it "
                         "(qargi suite quiet --off); nothing was run" % path)
    return {"load": load, "load_text": doc["load_per_cpu"], "wait": wait, "free": free}


def quiet_words(q):
    if q is None:
        return "off: a whole-suite run starts as soon as it has the slot"
    words = "on: a feature verify, release verify or suite serve that has the slot waits up to %d s while the 1-minute load per CPU is above %s, then is refused (suite-host-busy)" % (
        q["wait"], q["load_text"])
    if q["free"] is not None:
        words += "; it is refused at once when the scratch filesystem of the run has less than %d MiB free" % q["free"]
    return words


def quiet_set(state, load, wait, free):
    if quiet_load_value(load) is None:
        raise ValueError("--load is the 1-minute load per CPU: a number above 0 and at most 64, with at most two decimals (0.5)")
    if not re.fullmatch(r"[0-9]{1,5}", wait or "") or int(wait) > QUIET_WAIT_MAX:
        raise ValueError("--wait is whole seconds from 0 to %d" % QUIET_WAIT_MAX)
    if free is not None and (not re.fullmatch(r"[1-9][0-9]{0,7}", free) or int(free) > QUIET_FREE_MAX):
        raise ValueError("--free-mib is whole MiB from 1 to %d" % QUIET_FREE_MAX)
    prepare(state)
    doc = {"schema": 1, "load_per_cpu": load, "wait_s": int(wait), "free_mib": None if free is None else int(free)}
    L._atomic(quiet_path(state), (json.dumps(doc, sort_keys=True) + "\n").encode("utf-8"))
    return quiet_read(state)


def quiet_off(state):
    try:
        os.unlink(quiet_path(state))
        return True
    except FileNotFoundError:
        return False


def load_per_cpu():
    """Under the tests the first word of the file QARGI_TEST_LOAD names."""
    stand = os.environ.get("QARGI_TEST_LOAD")
    if stand:
        with open(stand, encoding="utf-8") as f:
            return float(f.read().split()[0])
    return os.getloadavg()[0] / (os.cpu_count() or 1)


def scratch_dir():
    t = os.environ.get("TMPDIR", "")
    return t if t and os.path.isdir(t) else "/tmp"


def free_mib(where):
    stand = os.environ.get("QARGI_TEST_FREE_MIB")
    if stand:
        return int(stand)
    st = os.statvfs(where)
    return st.f_bavail * st.f_frsize // (1024 * 1024)


BUSY_KINDS = {"verify": "feature verify", "release-verify": "release verify"}   # the pid files of lib/gitflow.sh busy_begin that are a suite of this host (verify-on waits for another)
TOP_SAMPLE = 0.5


def known_runs(state, owner):
    """In words, besides the run of OWNER. What cannot be read is left out: this is advice."""
    out = []
    d = os.path.join(state, "busy")
    try:
        names = sorted(os.listdir(d))
    except OSError:
        names = []
    for n in names:
        parts = n[:-4].split(".", 2) if n.endswith(".pid") else []
        if len(parts) != 3 or parts[1] not in BUSY_KINDS:
            continue
        try:
            with open(os.path.join(d, n), encoding="utf-8", errors="replace") as f:
                pid = int(f.read(64).split()[0])
        except (OSError, ValueError, IndexError):
            continue
        if pid <= 1 or pid == owner or who(pid) is None:
            continue
        out.append("%s %s of %s (pid %d)" % (BUSY_KINDS[parts[1]], text(parts[2], 60), text(parts[0], 40), pid))
    try:
        import lead_usage as LU
        import local_list as LL
        rows = LU.registry(state)
    except Exception:                                   # advice: a registry that cannot be read names no run
        rows = []
    seen = set()
    for r in rows:
        run = r.get("run")
        if not isinstance(run, str) or run in seen or r.get("cleaned") or r.get("closed"):
            continue
        seen.add(run)
        try:
            running = os.path.isdir(run) and LL.state_of(run)[0] == "running"
        except Exception:
            running = False
        if running:
            out.append("the member run %s" % text(r.get("slug") or os.path.basename(run), 60))
    return out


def top_commands(n=3, sample=TOP_SAMPLE, sleep=time.sleep):
    """Names only, never the arguments. Under QARGI_TEST_LOAD the words of the file QARGI_TEST_TOP, or none."""
    if os.environ.get("QARGI_TEST_LOAD"):
        stand = os.environ.get("QARGI_TEST_TOP")
        if not stand:
            return []
        try:
            with open(stand, encoding="utf-8", errors="replace") as f:
                return [text(w, 40) for w in f.read(4096).split()][:n]
        except OSError:
            return []

    def ticks():
        got = {}
        try:
            pids = [p for p in os.listdir("/proc") if p.isdigit()]
        except OSError:
            return got
        for p in pids:
            try:
                with open("/proc/%s/stat" % p, "rb") as f:
                    s = f.read(4096).decode("utf-8", "replace")
                rest = s[s.rindex(")") + 2:].split()
                got[p] = (s[s.index("(") + 1:s.rindex(")")], int(rest[11]) + int(rest[12]))
            except (OSError, ValueError, IndexError):
                continue
        return got
    a = ticks()
    sleep(sample)
    b = ticks()
    use = {}
    for p, (name, t) in b.items():
        if p in a and a[p][0] == name and t > a[p][1]:
            use[name] = use.get(name, 0) + t - a[p][1]
    return [text(k, 40) for k, _ in sorted(use.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def host_load_line(state, owner, top=top_commands):
    """Advice on what loads this host, never a check; an empty text for no line."""
    runs = known_runs(state, owner)
    if runs:
        return "  loading this host (advice): " + ", ".join(runs[:5]) + ("" if len(runs) <= 5 else ", +%d more" % (len(runs) - 5))
    names = top()
    if names:
        return "  loading this host (advice): no other whole-suite or member run of qargi; the commands that use the most CPU now: " + ", ".join(names)
    return ""


def wait_end_text(end, now):
    e, n = time.localtime(end), time.localtime(now)
    return time.strftime("%H:%M:%S" if e[:3] == n[:3] else "%Y-%m-%d %H:%M:%S", e)


def quiet_check(state, owner, poll=QUIET_POLL, err=None, clock=time.monotonic, wall=time.time, sleep=time.sleep, top=top_commands):
    """(ok | free | load | gone, waited, found); free: too little scratch space. ok at once without a setting."""
    err = err or sys.stderr
    q = quiet_read(state)
    if q is None:
        return "ok", 0, ""
    if q["free"] is not None:
        where = scratch_dir()
        have = free_mib(where)
        if have < q["free"]:
            return "free", 0, "the scratch filesystem of the run (%s) has %d MiB free, below the %d MiB of qargi suite quiet" % (text(where, 200), have, q["free"])
    load = load_per_cpu()
    if load <= q["load"]:
        return "ok", 0, ""
    t0 = clock()
    if q["wait"] > 0:
        w = wall()
        print("qargi: suite host: the 1-minute load is %.2f per CPU, above the %s of qargi suite quiet: this run waits for it to fall, until %s at the latest" % (
            load, q["load_text"], wait_end_text(w + q["wait"], w)), file=err, flush=True)
        advice = host_load_line(state, owner, top)
        if advice:
            print(advice, file=err, flush=True)
    while True:
        left = q["wait"] - (clock() - t0)
        if left <= 0:
            return "load", int(clock() - t0), "the 1-minute load was %.2f per CPU after %d s of waiting, above the %s of qargi suite quiet" % (
                load, int(clock() - t0), q["load_text"])
        sleep(min(poll, left))
        if who(owner) is None:
            return "gone", int(clock() - t0), ""
        load = load_per_cpu()
        if load <= q["load"]:
            return "ok", math.ceil(clock() - t0), ""


def quiet_main(a):
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, _stop)
    try:
        status, waited, found = quiet_check(a.state, a.owner, a.poll)
    except (QueueError, OSError, ValueError, IndexError) as e:
        print("qargi: suite quiet: %s" % (getattr(e, "strerror", None) or e), file=sys.stderr)
        return 1
    lines = ["status=%s" % status, "waited=%d" % waited] + (["found=%s" % found] if found else [])
    if a.result:
        try:
            L._atomic(a.result, ("\n".join(lines) + "\n").encode("utf-8"))
        except OSError as e:
            print("qargi: suite quiet: cannot write %s: %s" % (a.result, e.strerror or e), file=sys.stderr)
            return 1
    return {"ok": 0, "load": EX_BUSY, "free": EX_BUSY, "gone": EX_GONE}[status]


def main(argv):
    p = argparse.ArgumentParser(prog="suite_queue.py", allow_abbrev=False)
    sub = p.add_subparsers(dest="what", required=True)
    s = sub.add_parser("prepare")
    s.add_argument("--state", required=True)
    s = sub.add_parser("acquire")
    s.add_argument("--state", required=True)
    s.add_argument("--fd", type=int, required=True)
    s.add_argument("--owner", type=int, required=True)
    s.add_argument("--project", default="")
    s.add_argument("--verb", required=True)
    s.add_argument("--name", required=True)
    s.add_argument("--head", default="")
    s.add_argument("--bound", type=float, default=None)
    s.add_argument("--result", default="")
    s.add_argument("--poll", type=float, default=POLL)
    s.add_argument("--expect-minutes", type=int, default=None)
    s.add_argument("--command", default=None)
    s.add_argument("--env-id", default="")
    s = sub.add_parser("release")
    s.add_argument("--state", required=True)
    s.add_argument("--owner", type=int, required=True)
    s = sub.add_parser("status")
    s.add_argument("--state", required=True)
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("pids")
    s.add_argument("--state", required=True)
    sub.add_parser("project")
    s = sub.add_parser("quiet")
    s.add_argument("--state", required=True)
    s.add_argument("--owner", type=int, required=True)
    s.add_argument("--result", default="")
    s.add_argument("--poll", type=float, default=QUIET_POLL)
    s = sub.add_parser("quiet-show")
    s.add_argument("--state", required=True)
    s = sub.add_parser("quiet-set")
    s.add_argument("--state", required=True)
    s.add_argument("--load", required=True)
    s.add_argument("--wait", required=True)
    s.add_argument("--free-mib", default=None)
    s = sub.add_parser("quiet-off")
    s.add_argument("--state", required=True)
    a = p.parse_args(argv)
    try:
        if a.what == "prepare":
            print(prepare(a.state))
            return 0
        if a.what == "acquire":
            if a.bound is not None and a.bound < 0 or a.poll <= 0:
                p.error("--bound is 0 or more seconds and --poll more than 0")
            if a.expect_minutes is not None and not 1 <= a.expect_minutes <= MAX_MINUTES:
                p.error("--expect-minutes is a whole number from 1 to %d" % MAX_MINUTES)
            return acquire_main(a)
        if a.what == "release":
            release(queue_dir(a.state), a.owner)
            return 0
        if a.what == "pids":
            d = queue_dir(a.state)
            rec = live_holder(d)
            print(" ".join(str(x) for x in ([rec["pid"]] if rec else []) + [w["pid"] for w in waiters(d)]))
            return 0
        if a.what == "quiet":
            if a.poll <= 0:
                p.error("--poll is more than 0")
            return quiet_main(a)
        if a.what == "quiet-show":
            print("suite quiet: " + quiet_words(quiet_read(a.state)))
            return 0
        if a.what == "quiet-set":
            try:
                q = quiet_set(a.state, a.load, a.wait, a.free_mib)
            except ValueError as e:
                print("qargi: %s" % e, file=sys.stderr)
                return 2
            print("suite quiet: " + quiet_words(q))
            return 0
        if a.what == "quiet-off":
            gone = quiet_off(a.state)
            print("suite quiet: " + quiet_words(None) + ("" if gone else " (it was off)"))
            return 0
        if a.what == "project":
            from help import infer_project
            print(infer_project() or "")
            return 0
        doc = status_data(a.state)
        return emit(document(doc) if a.json else status_text(doc))
    except Defect as e:
        print("qargi: %s; this is a defect of qargi, not of the queue" % e, file=sys.stderr)
        return 70
    except (QueueError, OSError) as e:
        print("qargi: suite queue: %s" % (getattr(e, "strerror", None) or e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

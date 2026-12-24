#!/usr/bin/env python3
"""The queue of the whole-suite runs of one user: two of them never overlap on one host.

A whole-suite run (qargi feature verify, qargi release verify, qargi suite run -- COMMAND) takes one slot of the queue for as long as its suite runs and not
a moment longer. The slot is a kernel lock (flock) on a file of the state directory; the waiting is first in, first out. Files of the directory $QARGI_STATE/suite-queue
(mode 700; every file mode 600, advisory only: the flock stays the authority):

  lock                      the file the flock is taken on. The shell that runs the suite opens it and keeps the descriptor for exactly that long (lib/suite_queue.sh),
                            and the lock is the kernel's, so no run can leave it held: it is freed when the last process that has the descriptor ends, whatever way
                            it ends. That is the shell and the subshell that waits for the suite; what the suite starts (an exec) never has the descriptor, so a
                            daemon a test leaves behind cannot keep the slot. A verb that is killed while its suite runs leaves the slot taken until that suite ends.
  holder.json               the record of the holder, written atomically (a new file renamed over it) once the lock is held and removed before it is let go:
                            {schema, pid, start, project, verb, name, head, started} and, when the length of the run is known, {expected_s, expected_approx}.
                            `start` is the process start token (field 22 of /proc/PID/stat), so a pid that was
                            reused is not taken for the holder; pid is the shell that holds the descriptor. A record whose process is gone is ignored.
  wait.PID.START            one for each run that waits: {schema, pid, start, project, verb, name, head, enqueued (ns)} and the same two of the length; removed when the wait ends. The order of
                            the waiters is the order of `enqueued`; a file of a process that is gone is ignored and removed by the next waiter. Only the first of the live
                            waiters tries the flock, which is what makes the order first in, first out and not whoever polls first.

The line of the wait never reports a hand-over as a state. When a holder lets go, release() removes its record and only then does its shell close the descriptor, so for a
moment the lock is held and no record names anybody; the same moment comes when a new holder has the flock and has not yet written its record. Both last a few milliseconds.
A waiter that finds no record (and no record of a holder that was killed, which is a state that lasts) therefore says nothing of it until it has seen the same answer for
GRACE seconds by its own clock (the clock acquire() is given, so a test sets it); a record that appears before then ends the doubt, and the line that names the new holder
is the one that is printed. The order of release() stays (record, then descriptor): closing first would let a successor write its record between the check of the pid and
the start token and the unlink, and the unlink would remove the successor's record for as long as it runs. `qargi suite status` is a snapshot and says "holder not recorded"
when that is what it sees.

The expected length of a run (expected_s, whole seconds; expected_approx, true when it is a guess from other runs) is advice for a reader. The verb that enters the queue
works it out once, before it is in line: from the history of the project (lib/history.py expected(); a history that cannot be read makes it unknown) or from
`suite run --expect`. forecast() adds the lengths up to the times that `status`, the line of the wait and the note of a member run show. Nothing here decides from
a length or from such a time who gets the slot, when a wait ends or whether a record is dropped. A record without the fields (an older version wrote it, or
nothing is known) reads as unknown.

The shape is that of lib/lane.py (a record of the holder, waiter files, a start token to tell a reused pid), which this module uses for those parts. The files sit in a
directory only their user can write, but every field read from them is cut to plain characters before it is printed or compared.

  suite_queue.py prepare --state DIR                    make the directory and the lock file; print the directory
  suite_queue.py acquire --state DIR --fd N --owner PID --project P --verb V --name N [--head H] [--bound SECONDS] [--result FILE] [--poll S]
                         [--expect-minutes M | --command TEXT [--env-id ID]]
                                                        wait in line and take the flock on the descriptor N (an inherited descriptor of the lock file: the lock belongs to
                                                        the open file description, so it stays held by the process that owns the descriptor after this one exits), then
                                                        write the record of the holder. OWNER is the pid of that process: the waiter file and the record carry it, and
                                                        this command stops when it is gone. While it waits it prints one line on standard error naming the holder and the
                                                        position, again only when one of them changes (a holder with no record at all, as in a hand-over, only after GRACE
                                                        seconds). Exit 0 (taken), 4 (the bound ran out;
                                                        nothing was taken or left behind), 3 (the owner is gone), 5 (the holder is a parent of the owner: the run was
                                                        started from inside the suite that holds the slot, and would wait for itself for ever; nothing was taken or left behind),
                                                        1 (an error), 2 (a wrong call). RESULT gets `status=ok|busy|reentry`, `waited=SECONDS` (whole seconds, rounded up, 0 when
                                                        it did not have to wait; rounded down for busy), `expected=TEXT` (the expected length: `12 min`, `~12 min` or `unknown`) and,
                                                        for busy and reentry, `holder=TEXT`. The expected length is M minutes, or what the history of P says of the command TEXT
                                                        under the environment id ID, else unknown
  suite_queue.py release --state DIR --owner PID        remove the record of the holder and the waiter file of OWNER (the shell then closes its descriptor)
  suite_queue.py status --state DIR [--json]            the slot, its holder and the waiters in the order of the queue; with --json one document of the draft kind
                                                        qargi-suite-queue. Read-only: no lock is kept, nothing is removed, no process is signalled. Whether the lock is held is read from
                                                        /proc/locks; where that cannot decide (a device it cannot compare with stat's, as on btrfs; the file unreadable) the lock file is probed for a
                                                        moment with a non-blocking flock on a descriptor of its own, let go and closed at once (lib/lane.py held()). A run that really takes
                                                        the slot uses its own descriptor and, when the probe was there at that moment, tries again at once (RETRIES, PAUSE), also at the
                                                        end of its bound
  suite_queue.py pids --state DIR                       the pids of the holder and of the waiters that are alive, one line, space separated (for the warning of other runs)
  suite_queue.py project                                the project in effect here (QARGI_PROJECT, else the one whose repository holds the current directory), or nothing
  suite_queue.py quiet --state DIR --owner PID [--result FILE] [--poll S]
                                                        the quiet start of this host (the file quiet.json of the queue directory, written by `qargi suite quiet`), for a
                                                        feature verify, release verify or suite serve that holds the slot: with no file, exit 0 at once, reading nothing else
                                                        and printing nothing. With it, exit 4 at once when the scratch filesystem of the run (TMPDIR when it is a directory,
                                                        else /tmp) has less free space than the setting names; else, while the 1-minute load per CPU is above the bound, one
                                                        line on standard error says what it waits for and until when (the time, with its date when that is another day than
                                                        today), and a second line says, as advice, what loads the host (host_load_line: the other whole-suite runs and member
                                                        runs this user's qargi knows to be running, else the three commands that use the most CPU, by name only), and the
                                                        load is read again every POLL seconds, for at
                                                        most the wait of the setting: exit 0 once it is at or below the bound, 4 when it is still above at the end. RESULT gets
                                                        `status=ok|load|free`, `waited=SECONDS` and, for load and free, `found=TEXT` (what was found and the bound, in words).
                                                        Exit 3 when OWNER is gone, 1 for a setting that cannot be read. Tests only: QARGI_TEST_LOAD=PATH (the first word of
                                                        the file is the 1-minute load per CPU, read in place of /proc/loadavg and the count of CPUs, at every poll) and
                                                        QARGI_TEST_FREE_MIB=N (the free MiB of the scratch filesystem) stand in for the host; under QARGI_TEST_LOAD the
                                                        commands of the advice line are the words of the file QARGI_TEST_TOP, and without that file the line names none
                                                        (it is left out when no run is known either); nothing else reads them
  suite_queue.py quiet-show --state DIR                 the setting in words (off when there is none)
  suite_queue.py quiet-set --state DIR --load L --wait S [--free-mib N]
                                                        write the setting (load per CPU: a number above 0 and at most 64 with at most two decimals; wait: whole seconds,
                                                        0 to 86400; free: whole MiB, 1 to 16777216); print it in words
  suite_queue.py quiet-off --state DIR                  remove the setting; print that it is off

Exit status of status: 0 after a document or the text, 1 for a queue that cannot be read, 2 for a wrong call, 70 for a document that fails its registry file
(nothing is printed). Moving a run forward in the queue is not offered.
"""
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
import lane as L  # noqa: E402  (the record of the holder, the waiter files and the start token of a process: the shape of the lane of a sign-in)

KIND = "qargi-suite-queue"
SCHEMA = 1
LOCK = "lock"
RECORD = "holder.json"
WAIT = "wait."
POLL = 0.2
EX_BUSY = 4
EX_GONE = 3
EX_REENTRY = 5
RETRIES = 3         # more tries of the flock, PAUSE apart, before a run whose bound has run out is refused: a probe of `suite status` holds the lock for a moment only
PAUSE = 0.02
GRACE = 1.0         # seconds a waiter sees "held, no record of the holder" (or "free, no record") before it prints a line for it: a hand-over passes in milliseconds
MAX_EXPECT = 30 * 86400     # an expected length above this is no length of a suite: it reads as unknown
MAX_MINUTES = 1440  # the longest length `suite run --expect` takes (lib/suite.sh says it too)
MAX_TIME = 253402214400     # a time from the last day of the year 9999 on is not written: it is unknown
UTC = "%Y-%m-%dT%H:%M:%SZ"
NOTHING = object()   # describe() was given no record to go by: it reads one
TEXT = re.compile(r"[^A-Za-z0-9._:@+/ -]")
HEAD = re.compile(r"^[0-9a-f]{7,64}$")
PROJECT = re.compile(r"^[a-z][a-z0-9]{0,23}$")
QUIET = "quiet.json"   # the quiet start of this host (qargi suite quiet): {schema, load_per_cpu, wait_s, free_mib}; no file, no setting
QUIET_POLL = 1.0
QUIET_LOAD = re.compile(r"^[0-9]{1,2}(\.[0-9]{1,2})?$")
QUIET_WAIT_MAX = 86400
QUIET_FREE_MAX = 16 * 1024 * 1024


class QueueError(Exception):
    """The queue cannot be used (a directory that is a link, a file that cannot be made)."""


class Defect(QueueError):
    """A document of qargi that fails the registry file of its own kind: a defect of qargi, never of the queue."""


def text(value, limit=80):
    """A field cut to letters, digits and . _ : @ + - / and the space (at most limit of them): what another process wrote is never printed as it is."""
    return TEXT.sub("", value).strip()[:limit] if isinstance(value, str) else ""


def whole(value, high=2 ** 40):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= high else None


def queue_dir(state):
    return os.path.join(state, "suite-queue")


def prepare(state):
    """The queue directory (mode 700) and its lock file (mode 600), made when missing; a link in their place is refused. Returns the directory."""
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
    """{pid, start} of the process pid, or None when it is not alive."""
    start = L.token(pid)
    return None if start is None else {"pid": pid, "start": start}


def ancestors(pid):
    """The pids of the parents of pid, nearest first, read from /proc (empty where there is no /proc)."""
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
    """What a run says of itself: the project (a name, or empty), the verb, the name of the feature, version or command, and the commit (hex, or empty). `expect` is
    its expected length, (seconds, approximate); an unknown one (None) adds no field."""
    head = head if isinstance(head, str) and HEAD.match(head) else ""
    project = project if isinstance(project, str) and PROJECT.match(project) else ""
    out = {"project": project, "verb": text(verb, 40), "name": text(name, 80), "head": head}
    if expect[0] is not None:
        out.update(expected_s=expect[0], expected_approx=bool(expect[1]))
    return out


def expected_of(state, project, command, env_id):
    """(seconds, approximate) of a run of the command under the environment id, from the history of the project; (None, False) when there is no pass or the history
    cannot be read. It is advice: whatever goes wrong here, the run goes on without it."""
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
    """The fields of a record or a waiter file as plain values; None when it names no process."""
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
    """The record of the holder in d with every field cut to plain characters, or None (no record, or one that names no process). Whether its process lives is
    for the caller: see live_holder."""
    doc = L._read(os.path.join(d, RECORD))
    if doc is None:
        return None
    return _clean(doc, {"started": whole(doc.get("started"), 2 ** 40)})


def live_holder(d):
    """The record of the holder when its process is alive, else None (a record of a run that was killed stays in the file; it is no holder)."""
    rec = read_holder(d)
    return rec if rec and L.alive(rec["pid"], rec["start"]) else None


def waiters(d, remove=False):
    """The runs waiting in d, in the order they began to wait: [{pid, start, project, verb, name, head, enqueued (ns)}]. A file of a process that is gone (or
    whose pid was reused) is ignored, and removed when `remove` is true; so is nothing else: a file that is no waiter file is left alone."""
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
    """`PROJECT VERB NAME` of a record, as a refusal and a waiting line name it."""
    return " ".join(w for w in (rec["project"], rec["verb"], rec["name"]) if w) or "unknown"


def age_text(seconds):
    return L.age_text(seconds)


def minutes(seconds):
    """Whole minutes, rounded up, at least 1: a length and a delay are said in minutes."""
    return max(int(math.ceil(seconds / 60.0)), 1)


def length_text(seconds, near):
    return "unknown" if seconds is None else "%s%d min" % ("~" if near else "", minutes(seconds))


def clock_text(when, near, now):
    """The local time HH:MM of `when`, with ~ before it when it is approximate; the date is said too when it is a day or more away from now."""
    return ("~" if near else "") + time.strftime("%H:%M" if abs(when - now) < 86400 else "%Y-%m-%d %H:%M", time.localtime(when))


def forecast(held, rec, ws, now):
    """(end of the holder, [(start, approximate) of each run of ws]) in seconds since the epoch, None for a time that is not known. `held` is the state of the slot
    (lock_held), `rec` the record of the live holder or None, `ws` the waiters in the order of the queue. Each start is the end of the holder with the lengths of the
    waiters before it added; a free slot is taken now. A time that builds on an approximate length is approximate, and after an unknown length every time is
    unknown. A holder past its expected end is expected to end now, at the earliest: what follows from that is approximate. For a reader only."""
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
    """True or False (the flock on the lock file is held, or is not: read from /proc/locks, and where that cannot decide probed for a moment with a flock that is let
    go at once, lib/lane.py held()), or None when that cannot be told (the lock file cannot be opened)."""
    h = L.held(os.path.join(d, LOCK))
    return None if h is None or h == L.UNKNOWN else bool(h)


def describe(d, ahead, now=None, raw=NOTHING, ws=()):
    """The one line of the wait: the holder, the position and, when it is known, the expected start of the run at the place `ahead` of `ws` (the waiters). `raw` is the record of the holder as read_holder() gave it (None for none) when the caller read it
    already: the line then says what the caller decided on, not what a second read finds."""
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
    """True when the exclusive flock on fd was taken without waiting, False when another open file description holds it. `again` more tries, `pause` seconds
    apart, are made when it is refused: a probe (lib/lane.py probe(), run by `suite status` or by another waiter's line) holds the lock for a moment only, and a
    run must not be told the slot is busy because it came at that moment."""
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
    """Waits in line and takes the flock on fd for the process `owner`. Returns (status, waited seconds, holder text): status is ok, busy (the bound ran out),
    gone (the owner died) or reentry (the holder is a parent of the owner: a whole-suite run started from inside the suite that holds the slot would wait for
    itself for ever; `parents` are the pids to look for, by default the ancestors of the owner). The waiter file is removed whatever way this ends.
    `wall` is the clock of the times the line of the wait says, and of nothing else."""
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
        """The flock, then the record of the holder; False when the slot is held by another open file description (after `again` more tries)."""
        if not try_flock(fd, again):
            return False
        try:
            _write(os.path.join(d, RECORD), dict(inf, schema=SCHEMA, pid=me["pid"], start=me["start"], started=int(time.time())))
        except OSError:
            pass                                        # the record is advisory: a slot that is held is held
        return True

    put()
    t0, shown, had_to_wait = clock(), None, False
    seen, since = None, t0                              # the answer of the last look and the time it was first seen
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
            raw = read_holder(d)                        # the record is read once a poll: the key, the grace and the line all go by this one read
            rec = raw if raw and L.alive(raw["pid"], raw["start"]) else None
            if rec and rec["pid"] in parents:
                return "reentry", 0, holder_text(rec)
            key = (ahead, rec["pid"] if rec else None, rec["start"] if rec else None)
            if key != seen:
                seen, since = key, clock()
            # no record at all (not even one of a holder that was killed) is what a hand-over looks like for a moment: it gets a line only when it lasts
            unsettled = raw is None
            if key != shown and (not unsettled or clock() - since >= GRACE):
                print(describe(d, ahead, wall(), raw, ws), file=err)
                err.flush()
                shown = key
            elapsed = clock() - t0
            if bound is not None and elapsed >= bound:
                if ahead == 0 and take(RETRIES):        # the bound is no reason to give up on a slot that was free a few milliseconds ago: a probe of `suite status` holds it for a moment
                    return "ok", int(math.ceil(clock() - t0)), ""
                return "busy", int(elapsed), holder_text(rec) if rec else "unknown"      # whole seconds waited, rounded down: never less than the bound
            time.sleep(poll if bound is None else max(min(poll, bound - elapsed), 0.005))
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def release(d, owner):
    """Removes the record of the holder when it is the owner's, and the owner's waiter file; the caller then closes its descriptor."""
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


# ---- qargi suite status -------------------------------------------------------------------------------------------------------

def status_data(state, now=None):
    """The document of the kind qargi-suite-queue: the state of the slot (free, held, unknown), the holder (or None) and the waiters in order."""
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
    """clock_text of a UTC time of the document."""
    return clock_text(calendar.timegm(time.strptime(utc, UTC)), near, now)


def ends_text(h, now):
    """`ends about HH:MM` of the holder of a document, with the minutes it is past that time, or `?`."""
    if h["ends_at"] is None:
        return "?"
    return "ends about " + time_text(h["ends_at"], h["expected_approximate"], now) + (", %d min past" % minutes(h["overdue_seconds"]) if h["overdue_seconds"] else "")


def beside_note(state, now=None):
    """The sentence a member run says when a whole-suite run holds the slot at its start, or nothing (empty). It is a word to a reader: when it cannot be worked out,
    nothing is said and the member run goes on."""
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
    """The text of the document, checked against its registry file before it is printed (R-J9)."""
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


# ---- the command line ---------------------------------------------------------------------------------------------------------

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


# ---- the quiet start of this host (qargi suite quiet) ----------------------------------------------------------------------------

def quiet_path(state):
    return os.path.join(queue_dir(state), QUIET)


def quiet_load_value(text_):
    """The load bound as written (a string of digits with at most two decimals, above 0 and at most 64) as a float, else None."""
    if not isinstance(text_, str) or not QUIET_LOAD.fullmatch(text_):
        return None
    v = float(text_)
    return v if 0 < v <= 64 else None


def quiet_read(state):
    """The setting of this host: None when there is none, else {load (float), load_text, wait (s), free (MiB or None)}. A file that is not a setting
    (a link, not JSON, a value out of its range) is a QueueError: a host that set a bound is not run as one without it."""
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
    """The 1-minute load of this host divided by its CPUs; under the tests the first word of the file QARGI_TEST_LOAD names."""
    stand = os.environ.get("QARGI_TEST_LOAD")
    if stand:
        with open(stand, encoding="utf-8") as f:
            return float(f.read().split()[0])
    return os.getloadavg()[0] / (os.cpu_count() or 1)


def scratch_dir():
    """The directory a suite makes its temporary files in: TMPDIR when it names a directory, else /tmp."""
    t = os.environ.get("TMPDIR", "")
    return t if t and os.path.isdir(t) else "/tmp"


def free_mib(where):
    """The MiB free to this user on the filesystem of where; under the tests QARGI_TEST_FREE_MIB."""
    stand = os.environ.get("QARGI_TEST_FREE_MIB")
    if stand:
        return int(stand)
    st = os.statvfs(where)
    return st.f_bavail * st.f_frsize // (1024 * 1024)


BUSY_KINDS = {"verify": "feature verify", "release-verify": "release verify"}   # the pid files of lib/gitflow.sh busy_begin that are a suite of this host (verify-on waits for another)
TOP_SAMPLE = 0.5   # seconds between the two readings of /proc that tell which commands use the CPU now


def known_runs(state, owner):
    """The whole-suite runs and member runs this user's qargi knows to be running, besides the run of OWNER, as words: the live pid files of the verify verbs
    (STATE/busy/PROJECT.KIND.NAME.pid, lib/gitflow.sh busy_begin; a run that waits for another host is left out) and the runs of the registry of local runs that
    are not cleaned and whose runner is alive and not waiting (lib/local_list.py state_of). What cannot be read is left out: this is advice."""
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
    """The names (never the arguments: /proc/PID/comm) of the N commands that used the most CPU over SAMPLE seconds, the ticks of a name added up; under the stand-in
    of the load (QARGI_TEST_LOAD) the words of the file QARGI_TEST_TOP, or none."""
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
    """The line after the line of the wait: advice on what loads this host, never a check. The runs this user's qargi knows to be running (known_runs), else the
    commands that use the most CPU (top), else nothing (an empty text: no line)."""
    runs = known_runs(state, owner)
    if runs:
        return "  loading this host (advice): " + ", ".join(runs[:5]) + ("" if len(runs) <= 5 else ", +%d more" % (len(runs) - 5))
    names = top()
    if names:
        return "  loading this host (advice): no other whole-suite or member run of qargi; the commands that use the most CPU now: " + ", ".join(names)
    return ""


def wait_end_text(end, now):
    """The time a wait ends (epoch END) as the line of the wait says it: HH:MM:SS, with the date before it when it is another day than NOW (local time)."""
    e, n = time.localtime(end), time.localtime(now)
    return time.strftime("%H:%M:%S" if e[:3] == n[:3] else "%Y-%m-%d %H:%M:%S", e)


def quiet_check(state, owner, poll=QUIET_POLL, err=None, clock=time.monotonic, wall=time.time, sleep=time.sleep, top=top_commands):
    """(status, waited, found): ok when this host is quiet enough by its setting (or has none), free when the scratch filesystem has less room than
    it names, load when the load per CPU stayed above the bound for the whole wait, gone when the owner ended. Prints one line while it waits."""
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

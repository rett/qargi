#!/usr/bin/env python3
"""The lane of a sign-in: who holds the lock beside it and who waits; lane.py list is `qargi local list --lanes`.
The flock of lib/local_run.py is the authority. The files beside it are advisory: .qargi-lane.json names the holder (written while the lock is held, removed before it is
let go), .qargi-lane-wait.PID.START a waiter. `start` is the process start token, so a reused pid is not taken for the holder.
Other processes of the user can write there: every field is cut to plain characters before it is printed or compared."""
import errno
import fcntl
import json
import os
import re
import stat
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)

RECORD = ".qargi-lane.json"
WAIT = ".qargi-lane-wait."
LOCK_NAME = ".qargi-run.lock"          # as lib/local_run.py names it
MAX_FILE = 16384
PLAIN = re.compile(r"[^A-Za-z0-9._:@+-]")


def plain(value, limit=80):
    """What another process wrote is never printed as it is."""
    return PLAIN.sub("", value)[:limit] if isinstance(value, str) else ""


def whole(value, high=2 ** 40):
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= high else None


def token(pid):
    """Field 22 of /proc/PID/stat, or None when it cannot be told."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    try:
        with open("/proc/%d/stat" % pid, "rb") as f:
            data = f.read(8193)
        fields = data[data.rindex(b")") + 2:].split()
        return str(int(fields[19])) if len(fields) >= 20 and fields[0] not in (b"Z", b"X") else None
    except (OSError, ValueError, IndexError):
        return None


def alive(pid, start):
    now = token(pid)
    return now is not None and now == start


def lead_identity():
    """A local label, never shared or compared; never fails."""
    ident = os.environ.get("QARGI_ACTOR") or os.environ.get("QARGI_LEAD") or "anonymous"
    return plain(ident) or "unknown"


def me():
    pid = os.getpid()
    return {"pid": pid, "start": token(pid) or ""}


def _atomic(path, data):
    tmp = "%s.tmp.%d" % (path, os.getpid())
    try:
        os.unlink(tmp)
    except OSError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        view = memoryview(data)
        while view:
            view = view[os.write(fd, view):]
    finally:
        os.close(fd)
    os.replace(tmp, path)


def _read(path):
    """Not followed, at most MAX_FILE bytes; None otherwise."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, MAX_FILE + 1)
        if len(data) > MAX_FILE:
            return None
        doc = json.loads(data.decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    return doc if isinstance(doc, dict) else None


def write_record(d, runtime, kind, run):
    """The caller holds the lock. Best effort: a record that cannot be written is no reason to stop a run."""
    rec = {"schema": 1, "runtime": plain(runtime), "kind": kind, "lead": lead_identity(), "run": plain(run), "runner": me(), "member": None,
           "started": int(time.time())}
    try:
        _atomic(os.path.join(d, RECORD), (json.dumps(rec, sort_keys=True) + "\n").encode("utf-8"))
    except OSError:
        pass
    return rec


def read_record(d):
    doc = _read(os.path.join(d, RECORD))
    if doc is None:
        return None
    out = {"runtime": plain(doc.get("runtime")), "kind": plain(doc.get("kind"), 12), "lead": plain(doc.get("lead")),
           "run": plain(doc.get("run")), "started": whole(doc.get("started")), "runner": None, "member": None}
    for who in ("runner", "member"):
        v = doc.get(who)
        if isinstance(v, dict) and whole(v.get("pid")) and isinstance(v.get("start"), str):
            out[who] = {"pid": v["pid"], "start": plain(v["start"], 24)}
    return out


def set_member(d, pid):
    """pid None removes it; nothing when the record is not this process's."""
    rec = _read(os.path.join(d, RECORD))
    mine = me()
    if not rec or not isinstance(rec.get("runner"), dict) or rec["runner"].get("pid") != mine["pid"] or rec["runner"].get("start") != mine["start"]:
        return
    rec["member"] = {"pid": pid, "start": token(pid) or ""} if pid else None
    try:
        _atomic(os.path.join(d, RECORD), (json.dumps(rec, sort_keys=True) + "\n").encode("utf-8"))
    except OSError:
        pass


def clear_record(d):
    """The caller still holds the lock; another holder's record is never touched."""
    rec = _read(os.path.join(d, RECORD))
    mine = me()
    if rec and isinstance(rec.get("runner"), dict) and rec["runner"].get("pid") == mine["pid"] and rec["runner"].get("start") == mine["start"]:
        try:
            os.unlink(os.path.join(d, RECORD))
        except OSError:
            pass


def add_waiter(d, runtime, run):
    """The path for remove_waiter, or None when it cannot be made."""
    mine = me()
    path = os.path.join(d, "%s%d.%s" % (WAIT, mine["pid"], mine["start"]))
    info = {"pid": mine["pid"], "start": mine["start"], "lead": lead_identity(), "run": plain(run), "runtime": plain(runtime), "since": time.time_ns()}
    try:
        _atomic(path, (json.dumps(info, sort_keys=True) + "\n").encode("utf-8"))
    except OSError:
        return None
    return path


def remove_waiter(path):
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


def waiters(d):
    """In the order they began to wait; a file of a process that is gone is ignored."""
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        m = re.fullmatch(re.escape(WAIT) + r"([0-9]{1,9})\.([0-9]{1,24})", n)
        if not m or not alive(int(m.group(1)), m.group(2)):
            continue
        doc = _read(os.path.join(d, n)) or {}
        since = whole(doc.get("since"), 2 ** 63)
        if since is None:
            try:
                since = os.lstat(os.path.join(d, n)).st_mtime_ns
            except OSError:
                since = 0
        out.append({"pid": int(m.group(1)), "lead": plain(doc.get("lead")) or "?", "run": plain(doc.get("run")) or "?", "since": since})
    return sorted(out, key=lambda w: (w["since"], w["pid"]))


def position(d):
    """(ahead, total), this one included; behind all of them when it is not among them."""
    mine = os.getpid()
    ws = waiters(d)
    for i, w in enumerate(ws):
        if w["pid"] == mine:
            return i, len(ws)
    return 0, len(ws) + 1


def age_text(seconds):
    seconds = max(int(seconds), 0)
    if seconds >= 86400:
        return "%dd" % (seconds // 86400)
    if seconds >= 3600:
        return "%dh%02dm" % (seconds // 3600, seconds % 3600 // 60)
    if seconds >= 60:
        return "%dm" % (seconds // 60)
    return "%ds" % seconds


def holder_state(rec):
    runner_up = bool(rec["runner"]) and alive(rec["runner"]["pid"], rec["runner"]["start"])
    member_up = bool(rec["member"]) and alive(rec["member"]["pid"], rec["member"]["start"])
    return "running" if runner_up else "member alive, runner gone" if member_up else "gone"


def holder_line(d, now=None):
    rec = read_record(d)
    if rec is None:
        return "holder not recorded (a run of an earlier qargi, or one that has only just started)"
    state = holder_state(rec)
    if state == "gone":
        return "the record names lead %s, run %s, but its runner and member are not there any more" % (rec["lead"] or "?", rec["run"] or "?")
    age = age_text((now or time.time()) - rec["started"]) if rec["started"] is not None else "?"
    return "holder is lead %s, run %s, holding it for %s%s" % (rec["lead"] or "?", rec["run"] or "?", age, "" if state == "running" else " (member alive, runner gone)")


def holder_brief(d, now=None):
    """(label, age in seconds)"""
    rec = read_record(d)
    if rec is None or holder_state(rec) == "gone":
        return "unknown", 0
    return "lead %s run %s" % (rec["lead"] or "?", rec["run"] or "?"), max(int((now or time.time()) - (rec["started"] or 0)), 0) if rec["started"] else 0


UNKNOWN = "unknown"


def match_flock(text, st_dev, ino):
    """True, False (no lock of that file) or UNKNOWN. The device is compared too, as an inode number alone is no identity; one that is unknown or anonymous (major 0:
btrfs and overlays report another to stat than to /proc/locks) cannot be compared, which is UNKNOWN, never held."""
    unsure = False
    for line in text.splitlines():
        parts = line.split()
        if "->" in parts or len(parts) < 6 or parts[1] != "FLOCK":
            continue
        for p in parts:
            q = p.split(":")
            if len(q) != 3 or not q[2].isdigit() or int(q[2]) != ino:
                continue
            try:
                dev = os.makedev(int(q[0], 16), int(q[1], 16))
            except (ValueError, OverflowError):
                dev = None
            if not dev or st_dev is None:
                unsure = True
            elif dev == st_dev:
                return True
            elif os.major(dev) == 0 or os.major(st_dev) == 0:
                unsure = True
    return UNKNOWN if unsure else False


def probe(path):
    """A shared flock, so that two probes never take each other for a holder. It can refuse an exclusive flock tried at that moment, so every taker of such a lock tries again
before it says busy (suite_queue.try_flock). None when the file cannot be opened or is no regular file."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOCTTY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):      # another process of the user may have put a FIFO or a device there
            return None
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError as e:
            return True if e.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK) else None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        return False
    finally:
        os.close(fd)


PROC_LOCKS = "/proc/locks"
PID_NS = "/proc/self/ns/pid"
PID_NS_INIT = 0xEFFFFFFC               # PID_NS_INIT_INO of linux/nsfs.h


def lists_every_lock():
    """Only in the initial pid namespace: elsewhere the kernel leaves out a lock whose taker has ended or is outside the namespace."""
    try:
        return os.stat(PID_NS).st_ino == PID_NS_INIT
    except OSError:
        return False


def held(path, proc=None):
    """True, False (also when the file is not there), UNKNOWN or None (the lock file cannot be opened)."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    try:
        with open(proc or PROC_LOCKS, encoding="ascii", errors="replace") as f:
            found = match_flock(f.read(), st.st_dev, st.st_ino)
    except OSError:
        found = None
    if found is True:
        return True
    if found is False:
        if lists_every_lock():
            return False
        found = None
    p = probe(path)
    return found if p is None else p


def declared_locks():
    """The lock beside the real file of the source, as a run uses it: a source that is a link is followed."""
    import provider as P
    import paths
    seen, out = set(), []
    base = os.path.realpath(os.path.expanduser("~"))
    try:
        files = sorted(os.listdir(os.path.join(paths.conf(), "projects")))
    except OSError:
        return out
    for f in files:
        m = re.fullmatch(r"([a-z][a-z0-9]{0,23})\.json", f)
        if not m:
            continue
        try:
            primary, extra = P.local_runtimes_of(m.group(1))
        except Exception:                                  # a project with no local runtime, or with broken answers, has no lane to show
            continue
        for rt in [primary] + list(extra):
            try:
                disp = P.compose(rt, "local", m.group(1))["definition"].get("dispatch") or {}
            except Exception:
                continue
            home = disp.get("home") if isinstance(disp, dict) else None
            for ln in (home.get("link") if isinstance(home, dict) and isinstance(home.get("link"), list) else []):
                frm = ln.get("from") if isinstance(ln, dict) else None
                if not isinstance(frm, str) or not frm.startswith("~/") or P.home_link_problem(frm):
                    continue
                if "private" in ln and not (isinstance(ln["private"], dict) and "refresh" in ln["private"]):
                    continue
                real = os.path.join(os.path.dirname(os.path.realpath(os.path.join(base, frm[2:]))), LOCK_NAME)
                if real in seen:
                    continue
                seen.add(real)
                out.append((rt, os.path.join(os.path.dirname(frm), LOCK_NAME), real))
    return out


def lanes_data(now=None):
    locks = declared_locks()
    out = []
    for rt, shown, real in locks:
        d = os.path.dirname(real)
        is_held = held(real)
        rec = read_record(d)
        shown_waiters = False
        if is_held is None:
            state, who = "unknown (the lock file cannot be opened)", ""
        elif not is_held:
            state, who = "free", ""
        else:
            unsure = is_held == UNKNOWN                      # held only on the word of a record that is alive
            hs = holder_state(rec) if rec else None
            if rec is None or hs == "gone":
                state, who = ("unknown (device not comparable)", "") if unsure else ("held", "not recorded" if rec is None else "recorded for a run that is gone")
            else:
                state = ("unknown (device not comparable)" if unsure else "held") + ("" if hs == "running" else ", member alive, runner gone")
                who = "lead %s run %s (%s, %s)" % (rec["lead"] or "?", rec["run"] or "?", rec["kind"] or "run", age_text(now - rec["started"]) if rec["started"] is not None else "?")
                shown_waiters = True
            shown_waiters = shown_waiters or not unsure
        out.append({"runtime": plain(rt, 12), "lock": shown, "state": state, "word": state.split(",")[0].split(" ")[0], "holder": who,
                    "waiting": waiters(d) if shown_waiters else []})
    return out


def lanes_text(now=None):
    now = now or time.time()
    lanes = lanes_data(now)
    if not lanes:
        return ["no lane: no runtime of a stored project shares a sign-in lock (a private link takes none unless it declares a refresh)"]
    lines = ["%-12s %-34s %-26s %s" % ("RUNTIME", "LOCK", "STATE", "HOLDER")]
    for lane in lanes:
        lines.append("%-12s %-34s %-26s %s" % (lane["runtime"], lane["lock"], lane["state"], lane["holder"]))
        for i, w in enumerate(lane["waiting"]):
            lines.append("  waiting %d: lead %s run %s (%s)" % (i + 1, w["lead"], w["run"], age_text(now - w["since"] / 1e9)))
    return lines


def main(argv):
    if argv[:1] == ["list"] and len(argv) == 1:
        for line in lanes_text():
            print(line)
        return 0
    sys.stderr.write("usage: lane.py list\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

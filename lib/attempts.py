#!/usr/bin/env python3
"""Lead-owned lifecycle authority for prepared local runs.

Every transition needs fd 7 exclusively locked for this run (shell lc_lock; Python open_lock, dup2 to 7, flock EX|NB). Lock order: lifecycle, apply
pid lock, short leaf locks. Children that need no authority must not inherit fd 7 (close_fds=True, 7>&-). Never trust RUN: members write it.
CLI: COMMAND RUN, for a command with input one bounded JSON object on stdin; exit 1 refused, 2 a member's run, 3 TMP replaced (init), 4 report patches (clean)."""
import calendar
import contextlib
import ctypes
import fcntl
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import stat
import string
import struct
import subprocess
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths
import paths_doc
import packs_mcp
import provider
from procenv import now, clean_path

MAX_RECORD = 256 * 1024
DISPATCH_HEADROOM = 2048    # what end may still add to a dispatch that begin committed
MAX_REFS = 1024 * 1024
MAX_REGISTRY = 8 * 1024 * 1024
MAX_ATTEMPTS = 256
MAX_SAVED = 32
MAX_VERIFICATIONS = 32
MAX_EPOCH = 253402300799
MAX_RECEIPT = 80 * 1024    # the worst case of version 2 is 73869 bytes (48 attempts, every bound at its maximum); tests/test_attempts.py measures it
KEPT_LABEL = re.compile(r"live|staged|saved|a[0-9]{1,3}\.saved\.[0-9]{1,3}")
KEPT_DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_RECEIPT_ATTEMPTS = 48
MAX_MANIFEST = 1024 * 1024
TMP_TOKEN = ".qargi-generation"    # the file in the run's TMP whose value work.json records
RECEIPT_VERSION = 2
NO_RECEIPT = "discarded, no receipt"
NOFOLLOW = os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


class Refuse(Exception):
    pass


class Legacy(Refuse):
    """The registry row has no lifecycle marker: it is never adopted."""


class ReadOnlyPatches(Refuse):
    """Internal exit 4, read by local clean."""


class TmpReplaced(Refuse):
    """The CLI exits 3."""


def need(ok, message):
    if not ok:
        raise Refuse(message)


def integer(value, lo=1, hi=MAX_ATTEMPTS):
    return type(value) is int and lo <= value <= hi


def review_attempt(record, row):
    d = record["attempts"][-1]["dispatch"] or {}
    return row.get("class") == "read-only" or "report_scan" in d or "report_scan_required" in d


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _pairs(pairs):
    obj = dict(pairs)
    need(len(obj) == len(pairs), "duplicate JSON key")
    return obj


def _constant(_):
    need(False, "invalid JSON constant")


# json.loads with a hook makes one of these for each call
_DECODER = json.JSONDecoder(object_pairs_hook=_pairs, parse_constant=_constant)


def decode(data):
    try:
        if isinstance(data, (bytes, bytearray)):
            data = data.decode(json.detect_encoding(data), "surrogatepass")
        return _DECODER.decode(data)
    except (ValueError, RecursionError, UnicodeError) as e:
        raise Refuse("malformed lifecycle JSON") from e


def validate_clean_product(product):
    """The marker can be null: write cleanup can outlive both its saved marker and its apply record."""
    shape(product, "apply closed mail marker source")
    need(product["marker"] is None or (type(product["marker"]) is str and KEPT_DIGEST.fullmatch(product["marker"])),
         "invalid cleanup marker evidence")
    need(product["source"] is None or (type(product["source"]) is str
         and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", product["source"])), "invalid cleanup source evidence")
    applied = product["apply"]
    if applied is not None:
        shape(applied, "branch tip status digest")
        need(applied["status"] == "done" and isinstance(applied["branch"], str) and applied["branch"]
             and isinstance(applied["tip"], str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", applied["tip"])
             and isinstance(applied["digest"], str) and KEPT_DIGEST.fullmatch(applied["digest"]),
             "invalid cleanup apply evidence")
    need(type(product["closed"]) is bool and not (product["closed"] and applied), "invalid cleanup close evidence")
    mail = product["mail"]
    need(type(mail) is dict and all(KEPT_LABEL.fullmatch(label) and type(entries) is list and
         all(type(entry) is str and KEPT_DIGEST.fullmatch(entry) for entry in entries)
         for label, entries in mail.items()), "invalid cleanup patch evidence")
    need(applied or product["closed"] or not any(mail.values()), "uncovered cleanup patches")


def kept_map(value):
    need(value is None or (type(value) is dict and all(
        type(k) is str and KEPT_LABEL.fullmatch(k) and type(v) is str and KEPT_DIGEST.fullmatch(v) for k, v in value.items())),
        "invalid record of what was kept")
    return value


def kept_files(value):
    need(value is None or (type(value) is list and all(
        type(e) is list and len(e) == 2 and type(e[0]) is str and type(e[1]) is str and KEPT_DIGEST.fullmatch(e[1])
        and 0 < len(e[0]) <= 4096 and "\0" not in e[0] and not any(p in ("", ".", "..") for p in e[0].split("/")) for e in value)),
        "invalid record of the files that were kept")
    return value


def shape(value, keys):
    need(type(value) is dict and set(value) == set(keys.split()), "invalid lifecycle fields")


def checkout_names(value):
    need(type(value) is list and 1 <= len(value) <= 4096
         and all(isinstance(n, str) and 0 < len(n.encode("utf-8", "replace")) <= 255 and not re.search(r"[\x00-\x1f\x7f,]", n) for n in value)
         and value == sorted(set(value)), "invalid checkout skill names")


# Attempt facts: optional keys of a dispatch, written only by Store.begin and Store.end in the in-process runner, never through the CLI. Absent means not
# recorded. The functions that make them never raise: nothing a member prints may make end refuse.
MAX_SECONDS = 10_000_000
MAX_EVENTS = 10 ** 9
MAX_TOKENS = 2 ** 53 - 1
MAX_TOKEN_FIELDS = 8
STREAM_TEXT = re.compile(r"[\x20-\x7e]{1,80}")
FACT_RUNTIME = re.compile(r"[a-z][a-z0-9-]{0,40}")
FACT_EFFORT = re.compile(r"[a-z]{1,16}")
FACT_FIELD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,39}")   # a definition's own field name, which the schema leaves free
FACT_PIN = re.compile(r"[0-9][0-9A-Za-z.+-]{0,63}")      # the form of dispatch.qualify.client_version (lib/provider.py QUALIFIED_VERSION)
USAGE_UNKNOWN = ("unreadable", "changed", "out-of-range")


def stream_text(value):
    """Text from a member's stream, or None when it is not 1 to 80 printable ASCII characters. Never raises."""
    return value if type(value) is str and STREAM_TEXT.fullmatch(value) else None


def _form(value, pattern):
    return value if type(value) is str and pattern.fullmatch(value) else None


def launched_fact(runtime, model, effort, usage_rule, asks_version=False, pin=None, usage_model=False):
    """A value out of its form becomes None, so begin never refuses the runner's own fact."""
    return {"runtime": _form(runtime, FACT_RUNTIME), "model": stream_text(model), "effort": _form(effort, FACT_EFFORT),
            "usage_rule": usage_rule is True, "usage_model": (usage_model is True) if usage_rule is True else None,
            "client": {"version": None, "pin": _form(pin, FACT_PIN)} if asks_version is True else None}


def check_launched(value):
    shape(value, "runtime model effort usage_rule usage_model client")
    need(value["runtime"] is None or _form(value["runtime"], FACT_RUNTIME) is not None, "invalid launched runtime")
    need(value["model"] is None or stream_text(value["model"]) is not None, "invalid launched model")
    need(value["effort"] is None or _form(value["effort"], FACT_EFFORT) is not None, "invalid launched effort")
    need(type(value["usage_rule"]) is bool, "invalid launched usage rule")
    need(type(value["usage_model"]) is bool if value["usage_rule"] else value["usage_model"] is None, "invalid launched usage model")
    client = value["client"]
    if client is not None:
        shape(client, "version pin")
        need(client["version"] is None or stream_text(client["version"]) is not None, "invalid launched client version")
        need(client["pin"] is None or _form(client["pin"], FACT_PIN) is not None, "invalid launched client pin")


def seconds_fact(value):
    """None for anything that is not a finite number. Never raises."""
    if type(value) is int:
        return min(max(value, 0), MAX_SECONDS)
    if type(value) is float and math.isfinite(value):
        return int(min(max(value, 0.0), float(MAX_SECONDS)))
    return None


def usage_fact(u, forged):
    """The usage fact of what local_run.read_usage returned, or of anything else. Never raises, and always passes check_usage.
forged true: the transcript no longer matches the runner's copy."""
    try:
        if forged is True:
            return {"unknown": "changed"}
        if type(u) is not dict or type(u.get("tokens")) is not dict or type(u.get("events")) is not int:
            return {"unknown": "unreadable"}
        if not 0 <= u["events"] <= MAX_EVENTS:
            return {"unknown": "out-of-range"}
        tokens, cut = {}, u.get("note") is not None
        for name, n in u["tokens"].items():
            if type(name) is not str or not FACT_FIELD.fullmatch(name) or type(n) is not int:
                cut = True
                continue
            if not 0 <= n <= MAX_TOKENS:
                return {"unknown": "out-of-range"}
            if len(tokens) == MAX_TOKEN_FIELDS:
                cut = True
                continue
            tokens[name] = n
        return {"events": u["events"], "tokens": tokens, "model": stream_text(u.get("model")), "cut": cut}
    except Exception:  # a member's output never makes the fact fail
        return {"unknown": "unreadable"}


def check_usage(value):
    need(type(value) is dict, "invalid attempt usage")
    if set(value) == {"unknown"}:
        need(type(value["unknown"]) is str and value["unknown"] in USAGE_UNKNOWN, "invalid attempt usage")
        return
    shape(value, "events tokens model cut")
    tokens = value["tokens"]
    need(integer(value["events"], 0, MAX_EVENTS) and type(tokens) is dict and len(tokens) <= MAX_TOKEN_FIELDS
         and all(_form(k, FACT_FIELD) is not None and integer(n, 0, MAX_TOKENS) for k, n in tokens.items())
         and (value["model"] is None or stream_text(value["model"]) is not None) and type(value["cut"]) is bool, "invalid attempt usage")


def stamp(value):
    need(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value, flags=re.ASCII), "invalid timestamp")
    # strptime accepts some non-calendar values (leap seconds)
    import datetime
    try:
        datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as e:
        raise Refuse("invalid timestamp") from e


def canonical(path, *, follow=True):
    need(isinstance(path, str) and len(os.fsencode(path)) <= 4096 and "\0" not in path
         and path.startswith("/") and not path.startswith("//")
         and os.path.normpath(path) == path and (not follow or os.path.realpath(path) == path),
         "expected a canonical absolute path without symlinks")
    return path


PRESERVE = "preserve RUN and TMP and inspect the registry"


def path_spellings(path, links):
    """Every name on the way to path, link names included: removing one breaks the registration. An early Python 3.11 lacks realpath(ALLOW_MISSING)."""
    if not isinstance(path, str) or not path.startswith("/") or re.search(r"[\x00-\x1f\x7f]", path):
        raise ValueError("invalid registered path")
    names = {os.path.normpath("/" + path.lstrip("/"))}
    parts = path.split("/")[::-1]
    resolved = "/"
    hops = 0
    while parts:
        part = parts.pop()
        if part in ("", "."):
            continue
        if part == "..":
            resolved = os.path.dirname(resolved)
            continue
        entry = "%s/%s" % ("" if resolved == "/" else resolved, part)
        try:
            link = stat.S_ISLNK(os.lstat(entry).st_mode)
        except FileNotFoundError:
            link = False
        if not link:
            resolved = entry
            continue
        hops += 1
        if hops > 40:
            raise ValueError("too many symbolic links")
        links.add(entry)
        target = os.readlink(entry)
        if target.startswith("/"):
            resolved = "/"
        parts.extend(reversed(target.split("/")))
    names.add(resolved)
    return names


def registered_paths(row):
    """(removal roots, every name another cleanup must preserve)."""
    links = set()
    paths = path_spellings(row["run"], links)
    if "tmpdir" in row:
        paths.update(path_spellings(row["tmpdir"], links))
    return paths, paths | links


def ancestors(path):
    while True:
        yield path
        parent = os.path.dirname(path)
        if parent == path:
            return
        path = parent


def removal_roots(paths):
    """Shell cleanup may name a relative path; only its parent is resolved."""
    roots = set()
    for path in paths:
        if not os.path.isabs(path):
            path = os.path.join(os.getcwd(), path)
        parent, leaf = os.path.split(path.rstrip("/"))
        need(leaf not in ("", ".", ".."), "invalid removal root")
        for name in path_spellings(parent or "/", set()):
            roots.add(os.path.join(name, leaf))
    return roots


_rows = (None, None)  # the last registry _registered read and its rows


def _registered(data):
    """Every row, for a reader that changes none. One that cannot be read refuses. The caller reads the file each time; the same bytes are parsed once."""
    global _rows
    if _rows[0] != data:
        rows = []
        for line in data.splitlines():
            need(len(line) <= MAX_RECORD, "oversized registry line")
            row = decode(line.decode("utf-8"))
            need(type(row) is dict and isinstance(row.get("run"), str), "missing registered run")
            rows.append(row)
        _rows = (data, rows)
    return _rows[1]


def check_removal(fd, roots, owner=None, *, publication=False):
    """Under the registry lock. Never collapse duplicate rows or filter by project."""
    try:
        try:
            data = read_at(fd, "local-runs.jsonl", MAX_REGISTRY)
        except FileNotFoundError:
            if owner is None:
                return
            raise
        need(len(data) == os.stat("local-runs.jsonl", dir_fd=fd).st_size, "short registry read")
        found = False
        held = False
        owner_held = False
        below = tuple(r + "/" for r in roots if r not in ("", "/"))
        for row in _registered(data):
            own = owner is not None and os.path.basename(row["run"]) == os.path.basename(owner)
            if own:
                need(row["run"] == owner and not found, "ambiguous cleanup owner")
                found = True
                # only cleanup can remove its own work; publication must still protect both registered paths
                if not publication:
                    continue
            cleaned = row.get("cleaned")
            need(cleaned is None or (type(cleaned) is str and not re.search(r"[\x00-\x1f\x7f]", cleaned)),
                 "invalid cleaned marker")
            if cleaned and not own:
                continue
            _, paths = registered_paths(row)
            for path in paths:
                if path in roots or path.startswith(below) or "/" in roots:
                    if own:
                        owner_held = True
                    else:
                        held = True
        need(owner is None or found, "missing cleanup owner")
    except (Refuse, OSError, ValueError, RecursionError):
        raise Refuse("cannot inspect registered RUN and TMP paths; " + PRESERVE) from None
    need(not owner_held, "legacy save overlaps its own RUN or TMP; " + PRESERVE)
    need(not held, "nested run hold; " + PRESERVE)


def private(st, mode):
    need(st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == mode,
         "lifecycle state must be lead-owned with private permissions")


def subvolume(fd):
    """None on another file system or a kernel that does not say. A snapshot has a uuid and creation time of its own."""
    try:
        info = fcntl.ioctl(fd, 0x81F8943C, bytes(504))
    except OSError:
        return None
    seconds, ns = struct.unpack_from("=QI", info, 392)
    return info[296:312].hex(), seconds * 10**9 + ns


def fs_identity(fd):
    """[file system, subvolume, birth] of an open directory: btrfs gives a new device number at each mount, so device and inode are not enough.
Only with a btrfs subvolume uuid is the identity stable across mounts and apart from every snapshot, so only then may a changed device number pass."""
    fsid, sub, born = os.statvfs(fd).f_fsid, subvolume(fd), None
    with contextlib.suppress(AttributeError):            # a C library without statx
        buf = ctypes.create_string_buffer(256)
        if ctypes.CDLL(None).statx(fd, b"", 0x1000, 0x800, buf) == 0 and struct.unpack_from("=I", buf)[0] & 0x800:   # AT_EMPTY_PATH, STATX_BTIME
            seconds, ns = struct.unpack_from("=qI", buf, 80)
            born = seconds * 10**9 + ns
    return ["%016x" % fsid if fsid else None, sub and sub[0], born]


def fs_record(value):
    """None is allowed: a record without it, or nothing could be read."""
    need(value is None or (type(value) is list and len(value) == 3
         and all(v is None or (type(v) is str and re.fullmatch(p, v)) for v, p in zip(value, (r"[0-9a-f]{16}", r"[0-9a-f]{32}")))
         and (value[2] is None or type(value[2]) is int)), "invalid file system identity")
    return value


def boot_time():
    """0 when unreadable, so that no record counts as older than the boot."""
    try:
        with open("/proc/stat", "rb") as stream:
            return next((int(line.split()[1]) for line in stream if line.startswith(b"btime ")), 0)
    except (OSError, ValueError, IndexError):
        return 0


def open_dirs(parent, name):
    """Give their owner back the right to write in the directories of a tree that goes: rm cannot empty a read-only one. By descriptor, so that no link is
    followed, and not into another filesystem, as rm --one-file-system. What cannot be changed is left for rm to report."""
    def enter(at, entry, device):
        try:
            held = os.open(entry, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=at)
        except OSError:
            return
        try:
            st = os.fstat(held)
            if st.st_uid != os.getuid() or (device is not None and st.st_dev != device):
                return
            if st.st_mode & 0o700 != 0o700:
                os.chmod("/proc/self/fd/%d" % held, stat.S_IMODE(st.st_mode) | 0o700)
            fd = os.open(".", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC, dir_fd=held)
            try:
                with os.scandir(fd) as entries:
                    below = [e.name for e in entries if e.is_dir(follow_symlinks=False)]
                for n in below:
                    enter(fd, n, st.st_dev)
            finally:
                os.close(fd)
        except (OSError, RecursionError):
            pass
        finally:
            os.close(held)
    enter(parent, name, None)


def sync_dir(fd, effect):
    try:
        os.fsync(fd)
    except OSError as e:
        try:
            print("qargi: lifecycle: warning: %s committed; directory fsync failed: %s" % (effect, e), file=sys.stderr)
        except OSError:
            pass  # the effect is committed, even if stderr is broken


def directory(path, create=False, tighten=False, private_leaf=True):
    """Every component is opened with O_NOFOLLOW; never mkdir through a symlink."""
    path = canonical(path)
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
    try:
        for part in path.strip("/").split("/"):
            if not part:
                continue
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        if tighten:
            need(os.fstat(fd).st_uid == os.geteuid(), "directory is not lead-owned")
            os.fchmod(fd, 0o700)
        if private_leaf:
            private(os.fstat(fd), 0o700)
        return fd
    except BaseException:
        os.close(fd)
        raise


def read_at(fd, name, limit, mode=None):
    f = os.open(name, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW, dir_fd=fd)
    try:
        st = os.fstat(f)
        need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= limit,
             "not a bounded plain lifecycle file: " + name)
        if mode is not None:
            private(st, mode)
        data = os.read(f, limit + 1)
        need(len(data) <= limit, "oversized lifecycle file: " + name)
        return data
    finally:
        os.close(f)


def atomic(fd, name, data, tmp=None):
    """tmp names the temporary file when its owner can recognise and remove what a dead writer left."""
    tmp = tmp or ".write." + uuid.uuid4().hex
    f = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(f, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        sync_dir(fd, "replacement")
    finally:
        try:
            os.unlink(tmp, dir_fd=fd)
        except FileNotFoundError:
            pass


def process(pid, _again=True):
    """None only for a proven absent pid. A process that exits while its stat is read gives a short read, so a bad one is read once more."""
    need(integer(pid, 1, 2**31 - 1) and sys.platform.startswith("linux"), "unknown process liveness")
    try:
        with open("/proc/%d/stat" % pid, "rb") as stream:
            data = stream.read(8193)
    except (FileNotFoundError, ProcessLookupError):
        need(os.path.isfile("/proc/self/stat"), "unknown process liveness: /proc unavailable")
        return None
    except OSError as e:
        raise Refuse("unknown process liveness") from e
    try:
        need(len(data) <= 8192, "invalid process stat")
        fields = data[data.rindex(b")") + 2:].split()
        need(len(fields) >= 20 and fields[19].isdigit() and len(fields[19]) <= 24
             and fields[1].isdigit() and fields[2].isdigit()
             and 0 <= int(fields[1]) < 2**31 and 0 <= int(fields[2]) < 2**31,
             "unknown process liveness: invalid stat")
        return {"token": str(int(fields[19])), "ppid": int(fields[1]), "pgid": int(fields[2]),
                "state": fields[0].decode("ascii")}
    except (ValueError, IndexError, Refuse) as e:
        if _again:
            return process(pid, False)
        if isinstance(e, Refuse):
            raise
        raise Refuse("unknown process liveness: invalid stat") from e


def group_alive(pgid):
    need(integer(pgid, 1, 2**31 - 1) and sys.platform.startswith("linux")
         and os.path.isfile("/proc/self/stat"), "unknown process group liveness")
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError as e:
        raise Refuse("unknown process group liveness") from e
    try:
        for name in os.listdir("/proc"):
            if name.isdigit():
                p = process(int(name))
                if p is not None and p["pgid"] == pgid and p["state"] not in ("Z", "X"):
                    return True
    except OSError as e:
        raise Refuse("unknown process group liveness") from e
    # a listed member may fork and exit before its stat is read: even a zombie-only sample does not prove the group empty
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except OSError as e:
        raise Refuse("unknown process group liveness") from e
    raise Refuse("process group remains addressable; quiescence unknown")


def owner(pid=None):
    pid = os.getpid() if pid is None else pid
    need(integer(pid, 1, 2**31 - 1), "invalid pending owner")
    ancestor = os.getpid()
    for _ in range(8):
        if ancestor == pid:
            break
        p = process(ancestor)
        need(p is not None, "unknown pending owner ancestry")
        ancestor = p["ppid"]
    need(ancestor == pid, "pending owner must be this process or a nearby ancestor")
    p = process(pid)
    need(p is not None, "cannot identify dispatch owner")
    return {"pid": pid, "token": p["token"]}


def identity(value):
    shape(value, "pid token")
    need(integer(value["pid"], 1, 2**31 - 1) and isinstance(value["token"], str)
         and re.fullmatch(r"[0-9]{1,24}", value["token"]), "invalid process identity")


def check_allocation(scratch, parent):
    """New allocations only: recovery and cleanup use the recorded evidence."""
    import member_sandbox as sandbox
    canonical(scratch)
    if parent is not None:
        canonical(parent)
    try:
        return sandbox.allocation_exclusions(scratch, parent)
    except sandbox.Refused as e:
        raise Refuse(str(e)) from e


_row_line = ()  # (data, run_id, run, line of the row or None) of the last search: every caller reads the file again, and the same bytes have the same answer


def registry_row(data, run_id, run):
    """The row, or None. Refuses an oversized line, an unparseable line that holds the id, a second line with it, and the id under another path."""
    global _row_line
    if _row_line[:3] == (data, run_id, run):
        return None if _row_line[3] is None else decode(_row_line[3])
    found = held = None
    name = run_id.encode()
    for line in data.splitlines():
        need(len(line) <= MAX_RECORD, "oversized registry line")
        # without the id as bytes, an escape or a NUL (UTF-16) that could spell it, no outcome below concerns this run
        if name not in line and b"\\" not in line and b"\0" not in line:
            continue
        try:
            row = decode(line)
        except Refuse:
            need(name not in line, "ambiguous malformed registry line")
            continue
        if type(row) is not dict or not isinstance(row.get("run"), str):
            need(name not in line, "ambiguous malformed registry line")
            continue
        if os.path.basename(row["run"]) == run_id:
            need(row["run"] == run and found is None, "ambiguous lifecycle run id in registry")
            found, held = row, line
    _row_line = (data, run_id, run, held)
    return found


class Store:
    def __init__(self, run, *, cleanup=False):
        # cleanup selects authority by the recorded name, even if that name now holds a replacement symlink
        self.run = canonical(os.fspath(run), follow=not cleanup)
        self.id = os.path.basename(self.run)
        need(re.fullmatch(r"qargi\.[A-Za-z0-9]{6}", self.id), "invalid lifecycle run id")
        self.root = canonical(os.path.abspath(paths.state()))
        self.area = self.root + "/attempts"
        self.path = self.area + "/" + self.id
        self.lock_path = self.area + "/.locks/" + self.id + ".lock"
        self.clean_name = self.id + ".clean.json"
        self.receipts = self.area + "/.receipts"
        self._unfound = []   # RUN and TMP counted as removed only because they are not found after a reboot

    def open_lock(self):
        """The lock file is permanent and never truncated."""
        root = directory(self.root, True)
        os.close(root)
        area = directory(self.area, True)
        os.close(area)
        locks = directory(self.area + "/.locks", True)
        try:
            f = os.open(self.id + ".lock", os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o600, dir_fd=locks)
            try:
                st = os.fstat(f)
                need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "not a plain lifecycle lock")
                private(st, 0o600)
                return f
            except BaseException:
                os.close(f)
                raise
        finally:
            os.close(locks)

    def lock_match(self):
        f = self.open_lock()
        try:
            try:
                held = os.fstat(7)
            except OSError as e:
                raise Refuse("lifecycle lock requires fd 7") from e
            st = os.fstat(f)
            need((held.st_dev, held.st_ino) == (st.st_dev, st.st_ino), "fd 7 is for the wrong lifecycle run")
        finally:
            os.close(f)

    def require_lock(self):
        self.lock_match()
        probe = self.open_lock()
        try:
            # another open file must not get even a shared lock, then our own fd must accept EX|NB: another holder cannot pass both
            try:
                fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise Refuse("fd 7 does not hold the exclusive lifecycle lock")
            try:
                fcntl.flock(7, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as e:
                raise Refuse("lifecycle lock busy or unsupported") from e
        finally:
            os.close(probe)

    @contextlib.contextmanager
    def _registry_lock(self, mode):
        fd = directory(self.root)
        try:
            lock = os.open("local-runs.jsonl.lock", os.O_RDWR | os.O_CREAT | NOFOLLOW, 0o600, dir_fd=fd)
            try:
                st = os.fstat(lock)
                need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.geteuid(),
                     "not an owner-owned plain registry lock")
                if stat.S_IMODE(st.st_mode) != 0o600:
                    os.fchmod(lock, 0o600)
                fcntl.flock(lock, mode)
                yield fd, lock
            finally:
                os.close(lock)
        finally:
            os.close(fd)

    def registry(self, require_file=False):
        with self._registry_lock(fcntl.LOCK_SH) as (fd, _):
            try:
                data = read_at(fd, "local-runs.jsonl", MAX_REGISTRY, 0o600)
            except FileNotFoundError:
                need(not require_file, "registry file is missing")
                return None
        return registry_row(data, self.id, self.run)

    def authority(self, active=False, *, cleanup=False):
        try:
            row = self.registry()
            need(row is not None, "run is absent from the lead registry")
        except (Refuse, OSError) as e:
            if not cleanup:
                raise
            raise Refuse(f"{e}; {PRESERVE}") from e
        if "lifecycle" not in row:
            raise Legacy("legacy run: re-prepare, or clean --discard; no lifecycle adoption")
        need(type(row["lifecycle"]) is int and row["lifecycle"] == 1, "unsupported registry lifecycle marker")
        if active:
            need("closed" not in row and "cleaned" not in row, "lifecycle run is closed or cleaned")
        return row

    def _validate(self, record, fd):
        shape(record, "schema run prepared current attempts")
        need(type(record["schema"]) is int and record["schema"] == 1 and record["run"] == self.run,
             "unsupported or mismatched lifecycle record")
        p = record["prepared"]
        shape(p, "epoch at base base_sha refs refs_sha256 identity" + (" request" if type(p) is dict and "request" in p else "")
              + (" skills" if type(p) is dict and "skills" in p else "")
              + (" checkout_skills" if type(p) is dict and "checkout_skills" in p else ""))
        if "checkout_skills" in p:
            checkout_names(p["checkout_skills"])
        if 'skills' in p:
            import member_skills as MS
            need('request' in p, 'member skills require prepared.request')
            try:
                MS.manifest(self, p['skills'])
            except MS.Invalid as e:
                raise Refuse(str(e)) from e
        if "request" in p:
            import prepared_request
            try:
                prepared_request.validate(p["request"])
            except prepared_request.Invalid as e:
                raise Refuse(str(e)) from e
        need(isinstance(p["identity"], str) and re.fullmatch(r"[0-9a-f]{32}", p["identity"]), "invalid prepared identity")
        need(integer(p["epoch"], 0, MAX_EPOCH), "invalid prepared epoch")
        stamp(p["at"])
        try:
            base_bytes = p["base"].encode("utf-8") if isinstance(p["base"], str) else b""
        except UnicodeError as e:
            raise Refuse("invalid prepared base") from e
        need(1 <= len(base_bytes) <= 1024
             and all(ord(c) >= 32 and ord(c) != 127 for c in p["base"]), "invalid prepared base")
        need(isinstance(p["base_sha"], str) and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", p["base_sha"]), "invalid base SHA")
        self._snapshot(fd, p["refs"], p["refs_sha256"], "prepared.refs")
        attempts = record["attempts"]
        need(type(attempts) is list and 1 <= len(attempts) <= MAX_ATTEMPTS
             and integer(record["current"]) and record["current"] == len(attempts), "invalid current attempt")
        previous_epoch = p["epoch"]
        for n, a in enumerate(attempts, 1):
            shape(a, "n epoch baseline baseline_sha256 gate dispatch verified history saved superseded_at save_nonce")
            need(a["save_nonce"] is None or (isinstance(a["save_nonce"], str) and re.fullmatch(r"[0-9a-f]{32}", a["save_nonce"])), "invalid save nonce")
            need(type(a["n"]) is int and a["n"] == n and integer(a["epoch"], previous_epoch, MAX_EPOCH), "invalid attempt epoch/number")
            previous_epoch = a["epoch"]
            expected = "prepared.refs" if n == 1 else "a%d.base.%s.refs" % (n, a["baseline_sha256"])
            self._snapshot(fd, a["baseline"], a["baseline_sha256"], expected)
            if n == 1:
                need(a["epoch"] == p["epoch"] and a["baseline_sha256"] == p["refs_sha256"], "prepared baseline changed")
            need(a["gate"] == "strict", "invalid attempt phase")
            if a["superseded_at"] is not None:
                stamp(a["superseded_at"])
            need((a["superseded_at"] is None) == (n == len(attempts)), "invalid superseded state")
            need(type(a["saved"]) is list and len(a["saved"]) <= MAX_SAVED, "invalid saved-copy list")
            for k, name in enumerate(a["saved"], 1):
                need(name == "a%d.saved.%d" % (n, k), "invalid saved-copy path")
                saved = directory(self.path + "/" + name)
                try:
                    self._parse_marker(read_at(saved, "attempt", 96, 0o600), record, n)
                finally:
                    os.close(saved)
            d = a["dispatch"]
            if d is not None:
                optional = ("report_scan", "report_scan_required", "launched", "seconds", "usage")
                shape(d, "started runner member ended outcome" + "".join(
                    " " + k for k in optional if type(d) is dict and k in d))
                if "report_scan_required" in d:
                    need(type(d["report_scan_required"]) is bool and
                         (d["report_scan_required"] or "report_scan" not in d), "invalid report scan requirement")
                if "report_scan" in d:
                    import report_scan
                    scan = d["report_scan"]
                    shape(scan, "secret_scan report_sha256 manifest_sha256")
                    need(d["outcome"] == "ok" and isinstance(scan["secret_scan"], str)
                         and report_scan.PASS.fullmatch(scan["secret_scan"]) and len(scan["secret_scan"]) <= 128
                         and all(isinstance(scan[k], str) and re.fullmatch(r"[0-9a-f]{64}", scan[k])
                                 for k in ("report_sha256", "manifest_sha256")), "invalid report scan")
                stamp(d["started"])
                identity(d["runner"])
                if d["member"] is not None:
                    identity(d["member"])
                if d["ended"] is not None:
                    stamp(d["ended"])
                    need(d["outcome"] in ("ok", "failed", "cancelled", "lost", "not-started"), "invalid dispatch outcome")
                    need((d["member"] is None) == (d["outcome"] == "not-started"),
                         "ended dispatch has no member evidence")
                else:
                    need(d["outcome"] is None, "unfinished dispatch has outcome")
                # seconds, usage and the client's version come only from end, with a member
                ended = d["ended"] is not None and d["member"] is not None and d["outcome"] in ("ok", "failed", "cancelled")
                launched = d.get("launched")
                if launched is not None or "launched" in d:
                    check_launched(launched)
                    need(launched["client"] is None or launched["client"]["version"] is None or ended, "launched client version before end")
                if "seconds" in d:
                    need(ended and integer(d["seconds"], 0, MAX_SECONDS), "invalid attempt seconds")
                if "usage" in d:
                    need(ended and launched is not None and launched["usage_rule"], "attempt usage without a usage rule or an ended member")
                    check_usage(d["usage"])
            need(type(a["history"]) is list and len(a["history"]) <= MAX_VERIFICATIONS, "invalid verification history")
            for v in a["history"] + ([a["verified"]] if a["verified"] is not None else []):
                shape(v, "at snapshot sha256 nonce")
                need(isinstance(v["nonce"], str) and re.fullmatch(r"[0-9a-f]{32}", v["nonce"]), "invalid verification nonce")
                stamp(v["at"])
                need(d is None or d["ended"] is not None, "unfinished dispatch is verified")
                self._snapshot(fd, v["snapshot"], v["sha256"], "a%d.verified.%s.refs" % (n, v["sha256"]))
            if n < len(attempts):
                need((d is None or d["ended"] is not None) and (d is not None or a["verified"] is not None or a["history"]),
                     "invalid superseded attempt")

    def _snapshot(self, fd, name, sha, expected):
        need(isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)
             and name == expected and "/" not in name, "invalid snapshot binding")
        need(digest(read_at(fd, name, MAX_REFS, 0o600)) == sha, "lifecycle snapshot hash mismatch")

    def show(self):
        return self.show_registered(self.authority())

    def show_registered(self, row):
        need(row.get("run") == self.run and type(row.get("lifecycle")) is int and row["lifecycle"] == 1,
             "unsupported registry lifecycle marker")
        need(not os.path.lexists(self.area + "/" + self.clean_name), "cleanup in progress; rerun local clean")
        fd = directory(self.path)
        try:
            record = decode(read_at(fd, "state.json", MAX_RECORD, 0o600))
            self._validate(record, fd)
            if "command_request" in row:
                need(type(row["command_request"]) is int and row["command_request"] == 1
                     and "request" in record["prepared"], "prepared command request is missing or unsupported; re-prepare")
            if "request" in record["prepared"]:
                request = record["prepared"]["request"]
                # a line without the runtime key is not compared; model and model_confirmed are display fields
                need(all(row.get(k) == request[v] for k, v in (
                    ("project", "project"), ("ability", "role"), ("class", "class"), ("profile", "profile")) + ((("runtime", "runtime"),) if "runtime" in row else ())),
                     "prepared command request disagrees with lead registry; re-prepare")
            return record
        finally:
            os.close(fd)

    def _commit(self, record):
        fd = directory(self.path)
        try:
            self._validate(record, fd)
            data = encode(record)
            need(len(data) <= MAX_RECORD, "lifecycle record limit reached")
            atomic(fd, "state.json", data)
        finally:
            os.close(fd)

    def _refs(self, name, refs):
        need(type(refs) is bytes and len(refs) <= MAX_REFS, "expected bounded snapshot bytes")
        fd = directory(self.path)
        try:
            try:
                existing = read_at(fd, name, MAX_REFS, 0o600)
            except FileNotFoundError:
                atomic(fd, name, refs)
            else:
                need(existing == refs, "immutable lifecycle snapshot already exists")
        finally:
            os.close(fd)
        return digest(refs)

    @staticmethod
    def _attempt(n, epoch, baseline, sha):
        return dict(n=n, epoch=epoch, baseline=baseline, baseline_sha256=sha,
                    gate="strict", dispatch=None, verified=None, history=[], saved=[], superseded_at=None, save_nonce=None)

    def _tmp_place(self, tmpdir, follow=True):
        """follow=False leaves a link at the path for the identity check to name."""
        canonical(tmpdir, follow=follow)
        parent, name = os.path.split(tmpdir)
        allowed = [os.path.realpath(p) for p in ('/dev/shm', os.environ.get('QARGI_RUN_TMP')) if p]
        need(tmpdir == self.run + '/tmp' or
             (re.fullmatch(r'qargi-run\.[A-Za-z0-9]{6}', name) and parent in allowed),
             'TMP is outside prepare locations')

    def make_tmp(self, parent=None):
        """Make the run's TMP and return its evidence, read from the descriptors that made it; init refuses another directory put in its place.
fs is not in the evidence: jq may round an integer above 2^53, and a creation time in ns does not survive that."""
        excluded, historical = check_allocation(os.path.dirname(self.run), parent)
        need(not any(paths_doc.below(p, self.run) for p in historical),
             "new RUN contains a historical scratch parent")
        need(not any(paths_doc.below(self.run, p) or paths_doc.below(p, self.run) for p in excluded),
             "new RUN overlaps a member RUN, TMP or tool bind")
        if parent is None:
            parent, names = self.run, iter(('tmp',))
        else:
            need(not paths_doc.below(parent, self.run), "QARGI_RUN_TMP inside the new RUN")
            alphabet = string.ascii_letters + string.digits
            names = ('qargi-run.' + ''.join(secrets.choice(alphabet) for _ in range(6)) for _ in range(100))
        reserved = excluded | historical
        pfd = directory(parent, private_leaf=False)
        try:
            pst = os.fstat(pfd)
            for name in names:
                candidate = parent + '/' + name
                self._tmp_place(candidate)
                if name != 'tmp' and any(paths_doc.below(p, candidate) for p in reserved):
                    continue  # even an absent registered path is reserved until cleanup
                try:
                    os.mkdir(name, 0o700, dir_fd=pfd)
                    break
                except FileExistsError:
                    if name == 'tmp':
                        raise
            else:
                raise Refuse('no free qargi-run.XXXXXX name in %s' % parent)
            fd = None
            try:
                fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=pfd)
                st = os.fstat(fd)
                need(stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid(), 'TMP is not lead-owned')
                os.fchmod(fd, 0o700)                     # whatever the umask
                need(not os.listdir(fd), 'TMP was not empty when it was made')
                token = self._stamp_generation(fd)
                return dict(path=parent + '/' + name, inode=[st.st_dev, st.st_ino], parent=[pst.st_dev, pst.st_ino], generation=token)
            except BaseException:
                if fd is not None:
                    with contextlib.suppress(OSError):
                        os.unlink(TMP_TOKEN, dir_fd=fd)
                with contextlib.suppress(OSError):
                    os.rmdir(name, dir_fd=pfd)       # only an empty directory: never what another hand put there
                raise
            finally:
                if fd is not None:
                    os.close(fd)
        finally:
            os.close(pfd)

    def _tmp_evidence(self, tmp):
        shape(tmp, 'path inode parent generation')
        self._tmp_place(tmp['path'], follow=False)
        canonical(os.path.dirname(tmp['path']))
        for field in ('inode', 'parent'):
            need(type(tmp[field]) is list and len(tmp[field]) == 2 and all(type(n) is int and n >= 0 for n in tmp[field]),
                 'invalid TMP evidence')
        need(type(tmp['generation']) is str and re.fullmatch(r'[0-9a-f]{32}', tmp['generation']), 'invalid TMP generation')

    def _tmp_unchanged(self, tmp):
        """Refuse (TmpReplaced) unless TMP is still the directory make_tmp made. Returns its fs_identity, read from the descriptor the checks used."""
        path = tmp['path']
        try:
            fd, now_ = self.open_work(path)
        except FileNotFoundError as e:
            raise TmpReplaced('TMP %s is gone since prepare made it' % path) from e
        except (Refuse, OSError) as e:
            raise TmpReplaced('TMP %s is not the directory prepare made (%s)' % (path, str(e)[:200])) from e
        try:
            if now_ != {k: tmp[k] for k in ('path', 'inode', 'parent')}:
                raise TmpReplaced('TMP %s was replaced by another directory since prepare made it (device and inode or parent differ)' % path)
            try:
                got = self.tmp_generation(fd)
            except (Refuse, OSError) as e:
                raise TmpReplaced('TMP %s holds no usable generation token of prepare (%s)' % (
                    path, 'missing' if isinstance(e, FileNotFoundError) else str(e)[:120])) from e
            if not secrets.compare_digest(got.encode(), tmp['generation'].encode()):
                raise TmpReplaced('TMP %s holds another generation token than the one prepare wrote' % path)
            return fs_identity(fd)
        finally:
            os.close(fd)

    def drop_tmp(self, tmp):
        """Only while it is still make_tmp's directory. False when it is left."""
        self._tmp_evidence(tmp)
        try:
            self._tmp_unchanged(tmp)
        except TmpReplaced:
            return False
        parent, name = os.path.split(tmp['path'])
        pfd = directory(parent, private_leaf=False)
        try:
            pst = os.fstat(pfd)
            if [pst.st_dev, pst.st_ino] != tmp['parent']:
                return False
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=pfd)
            try:
                st = os.fstat(fd)
                if [st.st_dev, st.st_ino] != tmp['inode']:
                    return False
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(TMP_TOKEN, dir_fd=fd)
            finally:
                os.close(fd)
            try:
                os.rmdir(name, dir_fd=pfd)
            except OSError:
                return False
            return True
        finally:
            os.close(pfd)

    def init(self, refs, *, epoch, base, base_sha, tmp=None, request=None, skills_digest=None, checkout_skills=None):
        """skills_digest: the selection prepare wrote the task block from, None for none; the freeze refuses another."""
        self.require_lock()
        need(skills_digest is None or (request is not None and isinstance(skills_digest, str) and re.fullmatch(r"[0-9a-f]{64}", skills_digest)),
             "invalid member skill selection digest")
        if checkout_skills:
            checkout_names(checkout_skills)
        need(self.registry() is None, "run already registered; refusing lifecycle adoption")
        need(not os.path.lexists(self.root + "/runs/" + self.id), "leftover saved copy exists")
        need(not os.path.lexists(self.area + "/" + self.clean_name)
             and not os.path.lexists(self.path + ".clean"), "leftover cleanup ownership exists")
        area = directory(self.area)
        try:
            os.mkdir(self.id, 0o700, dir_fd=area)  # exclusive: never take over an orphan
            try:
                sha = self._refs("prepared.refs", refs)
                record = dict(schema=1, run=self.run, prepared=dict(epoch=epoch, at=now(), base=base,
                              base_sha=base_sha, refs="prepared.refs", refs_sha256=sha, identity=uuid.uuid4().hex), current=1,
                              attempts=[self._attempt(1, epoch, "prepared.refs", sha)])
                if request is not None:
                    import prepared_request
                    prepared_request.validate(request)
                    record["prepared"]["request"] = request
                    import member_skills as MS
                    skills = MS.freeze(self, request, skills_digest)
                    if skills is not None:
                        record['prepared']['skills'] = skills
                if checkout_skills:
                    record['prepared']['checkout_skills'] = list(checkout_skills)
                self._commit(record)
                work = dict(run=self._work_identity(self.run), tmp=None)
                work['run']['fs'] = self._dir_fs(self.run)
                if tmp is not None:
                    # never adopt the directory as found
                    self._tmp_evidence(tmp)
                    fs = self._tmp_unchanged(tmp)
                    work['tmp'] = dict({k: tmp[k] for k in ('path', 'inode', 'parent', 'generation')}, fs=fs)
                fd = directory(self.path)
                try:
                    atomic(fd, 'work.json', encode(work))
                finally:
                    os.close(fd)
                sync_dir(area, "initialization")
                return record
            except BaseException:
                shutil.rmtree(self.id, dir_fd=area)
                raise
        finally:
            os.close(area)

    def gate_pending(self, refs, *, epoch, owner_pid=None):
        """Read-only; the caller must first accept refs with its git gate."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        need(type(refs) is bytes and len(refs) <= MAX_REFS and integer(epoch, record["attempts"][-1]["epoch"], MAX_EPOCH), "invalid gate input")
        a = record["attempts"][-1]
        self._quiescent(a)
        return dict(state_sha256=digest(encode(record)), owner=owner(owner_pid), epoch=epoch,
                    refs_sha256=digest(refs), current=record["current"])

    def gate(self, *, closed=False):
        """Read-only, under the lock. Compare after-verify against the verified snapshot, strict against the attempt baseline; no git comparison is made here."""
        self.require_lock()
        self.authority(not closed)
        record = self.show()
        a = record["attempts"][-1]
        self._quiescent(a)
        v = a["verified"]
        return dict(baseline=v["snapshot"] if v else a["baseline"],
                    sha256=v["sha256"] if v else a["baseline_sha256"], epoch=a["epoch"],
                    phase="after-verify" if v else "strict",
                    member_ended=a["dispatch"] is not None and a["dispatch"]["ended"] is not None,   # also False when no dispatch was recorded
                    opens_new=v is not None or a["dispatch"] is not None)

    def begin(self, pending, refs, *, report_scan_required=None, launched=None):
        """Commits the dispatch: call it before any accepted output is changed, report rotation included. launched: from the in-process runner only."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        shape(pending, "state_sha256 owner epoch refs_sha256 current")
        identity(pending["owner"])
        need(integer(pending["current"]), "invalid pending attempt")
        need(type(refs) is bytes and len(refs) <= MAX_REFS, "invalid begin snapshot")
        if launched is not None:
            check_launched(launched)
            need(launched["client"] is None or launched["client"]["version"] is None, "launched client version before end")
            launched = json.loads(json.dumps(launched))
        need(pending == self.gate_pending(refs, epoch=pending["epoch"]), "stale or wrong-owner lifecycle pending plan")
        self._recover_retained(record)
        self._retain(record, force=True)
        a = record["attempts"][-1]
        if a["verified"] is not None or a["dispatch"] is not None:
            n = record["current"] + 1
            need(n <= MAX_ATTEMPTS, "attempt limit reached; re-prepare")
            sha = digest(refs)
            name = "a%d.base.%s.refs" % (n, sha)
            self._refs(name, refs)
            a["superseded_at"] = now()
            a = self._attempt(n, pending["epoch"], name, sha)
            record["attempts"].append(a)
            record["current"] = n
        a["dispatch"] = dict(started=now(), runner=owner(), member=None, ended=None, outcome=None)
        if report_scan_required is not None:
            a["dispatch"]["report_scan_required"] = report_scan_required
        if launched is not None:
            a["dispatch"]["launched"] = launched
        a["save_nonce"] = None
        need(len(encode(record)) + DISPATCH_HEADROOM <= MAX_RECORD, "lifecycle record has insufficient dispatch headroom")
        self._commit(record)
        return record

    def _owned_dispatch(self, record):
        d = record["attempts"][-1]["dispatch"]
        need(d is not None and d["ended"] is None and d["runner"] == owner(), "dispatch is not owned by this process")
        return d

    def member(self, pid):
        self.require_lock()
        self.authority(True)
        record = self.show()
        d = self._owned_dispatch(record)
        need(d["member"] is None, "member already recorded")
        p = process(pid)
        need(p is not None and p["ppid"] == os.getpid() and p["pgid"] == pid, "member must be this runner's child and process-group leader")
        d["member"] = dict(pid=pid, token=p["token"])
        self._commit(record)
        return record

    def end(self, outcome, scan=None, facts=None):
        """facts: from the in-process runner only; they never make end refuse (it commits without them instead)."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        d = self._owned_dispatch(record)
        need(outcome in ("ok", "failed", "cancelled", "not-started"), "invalid end outcome")
        if d["member"] is None:
            need(outcome == "not-started", "member liveness unknown; only not-started can end without a member")
        else:
            need(outcome != "not-started" and not group_alive(d["member"]["pid"]), "member process group is busy")
        if scan is not None:
            d["report_scan"] = scan
        d.update(ended=now(), outcome=outcome)
        added = d["member"] is not None and self._add_facts(d, facts)
        try:
            self._commit(record)
        except Refuse:
            if not added:
                raise
            self._drop_facts(d)
            self._commit(record)
        return record

    @staticmethod
    def _add_facts(d, facts):
        """True when anything was added. Never raises."""
        if type(facts) is not dict:
            return False
        try:
            launched, added = d.get("launched"), False
            seconds = seconds_fact(facts.get("seconds"))
            if seconds is not None:
                d["seconds"], added = seconds, True
            if launched is not None and launched["usage_rule"] and "usage" in facts:
                d["usage"], added = usage_fact(facts["usage"], facts.get("forged")), True
            if launched is not None and launched["client"] is not None:
                launched["client"]["version"] = stream_text(facts.get("client_version"))
                added = added or launched["client"]["version"] is not None
            return added
        except Exception:  # a fact never makes end refuse
            Store._drop_facts(d)
            return False

    @staticmethod
    def _drop_facts(d):
        d.pop("seconds", None)
        d.pop("usage", None)
        if d.get("launched") is not None and d["launched"]["client"] is not None:
            d["launched"]["client"]["version"] = None

    @staticmethod
    def _quiescent(attempt):
        d = attempt["dispatch"]
        need(d is None or d["ended"] is not None, "unfinished dispatch; reconcile before continuing")

    @staticmethod
    def _marker(record, n, nonce):
        return (record["prepared"]["identity"] + " " + str(n) + " " + nonce + "\n").encode()

    @staticmethod
    def _parse_marker(raw, record, expected=None):
        match = re.fullmatch(rb"([0-9a-f]{32}) ([1-9][0-9]{0,2}) ([0-9a-f]{32})\n", raw)
        need(match is not None and match[1].decode() == record["prepared"]["identity"], "invalid saved attempt marker")
        n = int(match[2])
        need(integer(n) and (expected is None or n == expected), "invalid saved attempt marker")
        return n, match[3].decode()

    def _saved_marker(self, record):
        fd = directory(self.root + "/runs/" + self.id)
        try:
            return self._parse_marker(read_at(fd, "attempt", 96, 0o600), record)
        finally:
            os.close(fd)

    def _recover_retained(self, record):
        for a in record["attempts"]:
            k = len(a["saved"]) + 1
            target = "a%d.saved.%d" % (a["n"], k)
            if os.path.lexists(self.path + "/" + target):
                need(k <= MAX_SAVED, "saved-copy limit reached")
                fd = directory(self.path + "/" + target)
                try:
                    self._parse_marker(read_at(fd, "attempt", 96, 0o600), record, a["n"])
                finally:
                    os.close(fd)
                a["saved"].append(target)
                self._commit(record)

    def _retain(self, record, force=False):
        try:
            marker = self._saved_marker(record)
        except FileNotFoundError:
            need(not os.path.lexists(self.root + "/runs/" + self.id), "saved copy lacks an attempt marker")
            return
        current = record["attempts"][-1]
        if not force and current["verified"] is not None and marker == (current["n"], current["verified"]["nonce"]):
            return
        n, _ = marker
        need(n <= current["n"], "saved marker is ahead of lifecycle state")
        a = record["attempts"][n - 1]
        k = len(a["saved"]) + 1
        need(k <= MAX_SAVED, "saved-copy limit reached; clean or re-prepare")
        target = "a%d.saved.%d" % (n, k)
        a["saved"].append(target)
        try:
            need(len(encode(record)) <= MAX_RECORD, "lifecycle record limit reached")
        finally:
            a["saved"].pop()
        fd = directory(self.path)
        try:
            need(not os.path.lexists(self.path + "/" + target), "retained saved copy already exists")
            runs = directory(self.root + "/runs")
            try:
                os.rename(self.id, target, src_dir_fd=runs, dst_dir_fd=fd)
                sync_dir(runs, "retention rename")
                sync_dir(fd, "retention rename")
            finally:
                os.close(runs)
        finally:
            os.close(fd)
        a["saved"].append(target)
        self._commit(record)

    def reconcile(self, stage=True):
        """stage=False leaves an interrupted save's staging for clean to inventory before clean_begin recovers it."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        d = record["attempts"][-1]["dispatch"]
        if d is not None and d["ended"] is None:
            runner = process(d["runner"]["pid"])
            need(runner is None or runner["token"] != d["runner"]["token"], "dispatch runner is busy")
            need(d["member"] is not None, "member group was never recorded; liveness unknown")
            need(not group_alive(d["member"]["pid"]), "member process group is busy")
            d.update(ended=now(), outcome="lost")
            self._commit(record)
        if stage:
            self.recover_stage()
        self._recover_retained(record)
        self._retain(record)
        return record

    def recover_stage(self, *, cleanup=None):
        """Staging has no other writer than the locked Python owner."""
        self.require_lock()
        record = self.show()
        with self._removal_guard(*cleanup) if cleanup else contextlib.nullcontext():
            self._recover_stage(record)

    def _recover_stage(self, record):
        fd = directory(self.path)
        try:
            try:
                stage = decode(read_at(fd, "save-stage.json", 4096, 0o600))
            except FileNotFoundError:
                need(not os.path.lexists(self.path + "/save.stage"),
                     "unowned save staging; preserve it for investigation")
                return
            shape(stage, "identity device inode" + (" fs" if type(stage) is dict and "fs" in stage else ""))
            need(stage["identity"] == record["prepared"]["identity"]
                 and type(stage["device"]) is int and type(stage["inode"]) is int,
                 "invalid save staging ownership")
            self._stage_remounted(fd, stage)
            try:
                child = directory(self.path + "/save.stage")
            except FileNotFoundError:
                child = None  # already published, or a completed interrupted deletion
            if child is not None:
                try:
                    st = os.fstat(child)
                    need((st.st_dev, st.st_ino) == (stage["device"], stage["inode"]),
                         "save staging ownership mismatch; preserve it")
                finally:
                    os.close(child)
                need(shutil.rmtree.avoids_symlink_attacks, "safe cleanup unavailable")
                shutil.rmtree("save.stage", dir_fd=fd)
                sync_dir(fd, "save staging cleanup")
            os.unlink("save-stage.json", dir_fd=fd)
            sync_dir(fd, "save staging record removal")
        finally:
            os.close(fd)

    def stage_product(self):
        self.recover_stage()
        record = self.show()
        fd = directory(self.path)
        try:
            os.mkdir("save.stage", 0o700, dir_fd=fd)
            st = os.stat("save.stage", dir_fd=fd, follow_symlinks=False)
            atomic(fd, "save-stage.json", encode(dict(identity=record["prepared"]["identity"],
                                                      device=st.st_dev, inode=st.st_ino,
                                                      fs=self._dir_fs(self.path + "/save.stage"))))
        finally:
            os.close(fd)
        return self.path + "/save.stage"

    def prepare_save(self):
        """Retain any installed copy and return the content of a fresh marker file. Call after reconcile and before creating the replacement."""
        self.require_lock()
        self.authority(True)
        record = self.show()
        a = record["attempts"][-1]
        self._quiescent(a)
        self._recover_retained(record)
        self._retain(record, force=True)
        a["save_nonce"] = uuid.uuid4().hex
        self._commit(record)
        return self._marker(record, a["n"], a["save_nonce"]).decode("ascii")

    def verified(self, refs):
        self.require_lock()
        self.authority(True)
        record = self.show()
        a = record["attempts"][-1]
        self._quiescent(a)
        need(a["save_nonce"] is not None and self._saved_marker(record) == (a["n"], a["save_nonce"]), "saved copy does not match prepared save")
        need(type(refs) is bytes and len(refs) <= MAX_REFS, "invalid verification snapshot")
        sha = digest(refs)
        if a["verified"] is not None and a["verified"]["sha256"] == sha and a["verified"]["nonce"] == a["save_nonce"]:
            return record
        if a["verified"] is not None:
            need(len(a["history"]) < MAX_VERIFICATIONS, "verification history limit reached")
        name = "a%d.verified.%s.refs" % (a["n"], sha)
        self._refs(name, refs)
        if a["verified"] is not None and (a["verified"]["sha256"] != sha or a["verified"]["nonce"] != a["save_nonce"]):
            a["history"].append(a["verified"])
        a["verified"] = dict(at=now(), snapshot=name, sha256=sha, nonce=a["save_nonce"])
        self._commit(record)
        return record

    def saved_copy(self):
        self.require_lock()
        row = self.authority(True)
        record = self.show()
        v = record["attempts"][-1]["verified"]
        need(v is not None and self._saved_marker(record) == (record["current"], v["nonce"]), "no current verified saved copy")
        if review_attempt(record, row):
            import report_scan
            report_scan.lifecycle(record, self.root + "/runs/" + self.id)
        if 'skills' in record['prepared']:
            import member_skills as MS
            MS.manifest(self, record['prepared']['skills'], full=True)
            saved = Store(self.run)
            saved.path = self.root + '/runs/' + self.id
            MS.manifest(saved, record['prepared']['skills'], full=True)
        return self.root + "/runs/" + self.id

    @staticmethod
    def _dir_identity(path):
        fd = directory(path)
        try:
            st = os.fstat(fd)
            return [st.st_dev, st.st_ino]
        finally:
            os.close(fd)

    @staticmethod
    def _dir_fs(path):
        fd = directory(path)
        try:
            return fs_identity(fd)
        finally:
            os.close(fd)

    def _remounted(self, item, tomb, recorded, born_by, devices, proof, lost=None):
        """Bring item to the device numbers of this mount, in memory, when its directory is proven to be the recorded one after a remount; less than all of the
evidence is a refusal. recorded is in seconds, born_by in ns; proof is asked only for a record without fs; lost: why the private state proves nothing."""
        parent, name = os.path.split(item['path'])
        try:
            pfd = directory(parent, private_leaf=False)
        except (OSError, Refuse):
            return
        fd = None
        try:
            boot = boot_time()
            before = recorded < boot
            pst = os.fstat(pfd)
            staged = tomb is not None and self._work_entry(pfd, tomb) is not None
            if not staged and (item.get('phase', 'source') != 'source' or self._work_entry(pfd, name) is None):
                if before and 'phase' in item and pst.st_ino == item['parent'][1]:
                    item['phase'] = 'removed'            # a cleanup the reboot cut off, with neither name there (TMP on a tmpfs)
                    self._unfound.append(item['path'])
                return
            with contextlib.suppress(OSError):           # a link or a file is never the recorded directory
                fd = os.open(tomb if staged else name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=pfd)
            st = os.fstat(pfd if fd is None else fd)
            was, live, olds = item.get('fs'), fs_identity(pfd if fd is None else fd), [item[k] for k in ('inode', 'parent') if k in item]
            same = all(old[0] == now_.st_dev for old, now_ in zip(olds, (st, pst)))
            found = fd is not None and all(old[1] == now_.st_ino for old, now_ in zip(olds, (st, pst)))
            late = found and live[2] is not None and live[2] > born_by
            # with every number the same, a part of fs that one side lacks (another kernel, an ioctl a sandbox denies) is no difference; with a changed device
            # number every part must be there and equal
            differs = [w != v and None not in (w, v) for w, v in zip(was or (), live)]
            if same and (not found or (not any(differs) if was else not before or (live[1] is None and not late))):
                return
            if any(differs[:2]):
                why = 'it is on another file system, subvolume or snapshot than the recorded one'
            elif not found:
                why = 'what is there now is another directory or none (its inode number or that of its parent differs)'
            elif any(differs):
                why = 'it was created at another time than the recorded one, whose inode number it has'
            elif was and was != live:
                why = 'its device number changed, and a part of its identity is known only to the record or only to this host'
            elif not same and (live[1] is None or was and live[0] is None):
                why = 'its device number changed, and this file system has no identity that is stable across mounts'
            elif not was and not same and not before:
                why = 'its device number changed, and ' + ('by its time the record is not older than the start of this host' if boot
                                                           else 'the time this host started cannot be read')
            elif not was and lost:
                why = lost
            elif live[2] is None or (not was and late):
                why = 'it was not created before the record was made, or its creation time is not known'
            elif st.st_dev != pst.st_dev or any(devices.setdefault(old[0], st.st_dev) != st.st_dev for old in olds) \
                    or len(set(devices.values())) != len(devices):
                why = 'the device numbers of the recorded directories did not all change in the same way'
            elif not was and subvolume(fd)[1] >= live[2]:
                why = 'the subvolume mounted there is newer than the directory: a snapshot or a restored copy'
            else:
                why = None if was else proof(fd, not staged)
            need(why is None, 'work cleanup ownership mismatch: %s is not shown to be the recorded directory: %s. '
                 'It is left as it is: look at it, save what you need, and %s' % (parent + '/' + (tomb if staged else name), why,
                 'when it is yours to remove, move or remove it by hand and run the command again' if 'parent' in item
                 else 'preserve it and the lifecycle state for manual recovery'))
            for old in olds:
                old[0] = st.st_dev
            item['fs'] = live
        finally:
            if fd is not None:
                os.close(fd)
            os.close(pfd)

    @staticmethod
    def _prepared_at(prepared):
        return calendar.timegm(time.strptime(prepared['at'], '%Y-%m-%dT%H:%M:%SZ'))

    def work_remounted(self, work, prepared, recorded=None, devices=None):
        """recorded: when a cleanup record was made, if work is one."""
        made = self._prepared_at(prepared)
        recorded, devices = made if recorded is None else recorded, {} if devices is None else devices

        def run_proof(fd, in_place):
            """clone, out and tmp are a member's to write, so they are not asked."""
            if not in_place:
                return None
            applied = applied_record(self)
            own = b'local refs/heads/%s ' % ((applied or {}).get('branch') or ' ').encode()   # review apply adds its branch to refs.before

            def lines(data):
                return {line for line in data.splitlines() if not line.startswith(own)}
            state = directory(self.path if os.path.lexists(self.path) else self.path + '.clean')
            try:
                if lines(read_at(fd, 'refs.before', MAX_REFS)) == lines(read_at(state, prepared['refs'], MAX_REFS, 0o600)) \
                        and read_at(fd, 'started', 32) == b'%d\n' % prepared['epoch']:
                    return None
            except (OSError, Refuse):
                pass
            finally:
                os.close(state)
            return 'its refs.before or started is not what the private state holds'

        def tmp_proof(fd, in_place):
            try:
                if not in_place or 'generation' not in work['tmp'] or self.tmp_generation(fd) == work['tmp']['generation']:
                    return None
            except (OSError, Refuse):
                pass
            return 'its generation token is not the recorded one'

        for key, proof in (('run', run_proof), ('tmp', tmp_proof)):
            item = work[key]
            if item is not None and item.get('phase') != 'removed':
                self._remounted(item, os.path.basename(self._work_tomb(item, prepared['identity'])), recorded,
                                (made + 1) * 10**9, devices, proof, prepared.get('lost'))

    def _stage_remounted(self, fd, stage):
        fs_record(stage.get('fs'))
        made = os.stat('save-stage.json', dir_fd=fd, follow_symlinks=False).st_mtime
        item = dict(path=self.path + '/save.stage', inode=[stage['device'], stage['inode']], fs=stage.get('fs'))
        self._remounted(item, None, made, (int(made) + 1) * 10**9, {}, lambda *_: None)
        stage['device'] = item['inode'][0]

    def _row_remounted(self, row, recorded):
        devices = {}
        try:
            fd = directory(self.path if os.path.lexists(self.path) else self.path + '.clean')
            try:
                state = decode(read_at(fd, 'state.json', MAX_RECORD, 0o600))
                need(type(state) is dict and state.get('run') == self.run and type(state.get('prepared')) is dict
                     and state['prepared'].get('identity') == row['identity'], 'it is of another run')
                need('epoch' in state['prepared'], 'it does not say when the run was prepared')
                stamp(state['prepared'].get('at'))
                prepared = state['prepared']
            finally:
                os.close(fd)
        except (OSError, Refuse) as e:                   # without the state, no record without fs passes after a reboot
            prepared = dict(identity=row['identity'], at='1970-01-01T00:00:00Z', lost="the state.json of the run's private state " + (
                'is missing' if isinstance(e, FileNotFoundError) else 'proves nothing: ' + str(e)[:200]))
        self.work_remounted(row['work'], prepared, recorded, devices)

        def saved_proof(fd, in_place):
            try:
                if not in_place or read_at(fd, 'attempt', 96, 0o600).startswith(row['identity'].encode() + b' '):
                    return None
            except (OSError, Refuse):
                pass
            return 'its attempt marker is not of this run'

        proofs = dict(saved=saved_proof, state=lambda *_: prepared.get('lost'))
        for (parent, src, dst, expected), key in zip(self._clean_paths(row), ('saved', 'state')):
            if expected is not None:
                item = dict(path=parent + '/' + src, inode=expected, fs=(row.get('fs') or {}).get(key))
                self._remounted(item, dst, recorded, (int(recorded) + 1) * 10**9, devices, proofs[key])
                if item['fs'] is not None:
                    row['fs'] = dict(row.get('fs') or dict(state=None, saved=None), **{key: item['fs']})

    def clean_pending(self):
        self.require_lock()
        self.authority(cleanup=True)
        self._unfound = []
        fd = directory(self.area)
        try:
            try:
                row = decode(read_at(fd, self.clean_name, MAX_REGISTRY, 0o600))
            except FileNotFoundError:
                return None
            shape(row, "run identity state saved phase work" + (" discard kept" if type(row) is dict and "discard" in row else "")
                  + (" kept_files" if type(row) is dict and "kept_files" in row else "") + (" fs" if type(row) is dict and "fs" in row else "")
                  + (" product" if type(row) is dict and "product" in row else ""))
            if "product" in row:
                need(row.get("discard") is not True, "discard intent with ordinary cleanup evidence")
                validate_clean_product(row["product"])
            if "discard" in row:
                need(row["discard"] is None or type(row["discard"]) is bool, "invalid cleanup discard decision")
                kept_map(row["kept"])
            if "kept_files" in row:
                kept_files(row["kept_files"])
            need(row["run"] == self.run and isinstance(row["identity"], str)
                 and re.fullmatch(r"[0-9a-f]{32}", row["identity"])
                 and row["phase"] in ("intent", "staged", "deleting"), "invalid cleanup record")
            for key in ("state", "saved"):
                value = row[key]
                need((key == "saved" and value is None) or
                     (type(value) is list and len(value) == 2 and all(type(n) is int and n >= 0 for n in value)),
                     "invalid cleanup ownership")
            self._validate_work(row['work'], cleaning=True)
            if "fs" in row:
                shape(row["fs"], "state saved")
                for value in row["fs"].values():
                    fs_record(value)
            self._row_remounted(row, os.stat(self.clean_name, dir_fd=fd, follow_symlinks=False).st_mtime)
            return row
        finally:
            os.close(fd)

    def _clean_commit(self, row):
        fd = directory(self.area)
        try:
            atomic(fd, self.clean_name, encode(row))
        finally:
            os.close(fd)
        unfound, self._unfound = self._unfound, []
        for path in unfound:
            with contextlib.suppress(OSError):           # the phase is committed, even if stderr is broken
                print('qargi: lifecycle: note: %s was not found after this host started again (a tmpfs is empty then): the cleanup counts it as '
                      'removed and deletes nothing for it; if it was moved or renamed, it is still there' % path, file=sys.stderr)

    def clean_check(self, discard=False, *, product=None):
        """Read-only authorization, before shell inspection can write into RUN."""
        self.require_lock()
        need(self.clean_pending() is None, "cleanup already in progress")
        record = self.show()
        self._quiescent(record["attempts"][-1])
        applied = applied_record(self)
        need(applied is None or applied["status"] != "started",
             "unfinished apply: Git-child liveness is unknown; nothing was removed")
        need(discard or not applied or applied["status"] == "done",
             "unfinished apply; preserve the run and finish review apply")
        need(discard or self.authority().get("closed") or (applied and applied["status"] == "done")
             or not any(a["saved"] for a in record["attempts"]),
             "retained lifecycle evidence requires explicit discard")
        # read the prepare-time evidence before anything is staged or deleted: a path from RUN, or a directory found in recovery, grants no ownership
        fd = directory(self.path)
        try:
            try:
                work = decode(read_at(fd, 'work.json', 32768, 0o600))
            except FileNotFoundError as e:
                raise Refuse('prepared RUN/TMP ownership unavailable; preserve them for manual recovery') from e
        finally:
            os.close(fd)
        self._validate_work(work)
        registered = self.authority().get('tmpdir')
        need((work['tmp'] is None and not registered) or
             (work['tmp'] is not None and isinstance(registered, str) and registered.rstrip('/') == work['tmp']['path']),
             'TMP registry and prepared ownership disagree; nothing was removed')
        self.work_remounted(work, record['prepared'])
        for item in work.values():
            if item is not None:
                self._check_work(item)
                tomb = self._work_tomb(item, record['prepared']['identity'])
                need(not os.path.lexists(tomb), 'unowned work cleanup tombstone')
                item['phase'] = 'source' if os.path.lexists(item['path']) else 'removed'
                if item['phase'] == 'source' and not item.get('fs'):
                    item['fs'] = self._dir_fs(item['path'])
        if not discard:
            self.clean_product(None, product=product)
        # this preflight expires at once: recheck under the lock at every effect
        with self._removal_guard(work, record["prepared"]["identity"]):
            pass
        # after clean_product, which reads clean_pending again and so empties the list
        if self._prepared_at(record['prepared']) < boot_time():
            self._unfound.extend(item['path'] for item in work.values() if item is not None and item['phase'] == 'removed')
        return record, work

    def legacy_check(self):
        """Refuse when any private lifecycle remnant exists, even if the registry marker was stripped. The lock file grants no ownership."""
        self.require_lock()
        try:
            self.authority(cleanup=True)
        except Legacy:
            pass
        else:
            raise Refuse('run is marked for lifecycle authority')
        return self.check_no_remnants()

    def check_no_remnants(self):
        why = ('cleanup ownership unavailable: private lifecycle evidence exists for an unmarked run; '
               'preserve RUN and TMP for manual recovery')
        for parent, names in ((self.area, (self.id, self.id + '.clean', self.clean_name)),
                              (self.root + '/runs', ('.clean.' + self.id,))):
            try:
                fd = directory(parent, private_leaf=False)
            except FileNotFoundError:
                continue
            try:
                for name in names:
                    try:
                        os.stat(name, dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    raise Refuse(why)
            finally:
                os.close(fd)
        try:
            fd = directory(self.root + '/runs/' + self.id, private_leaf=False)
        except FileNotFoundError:
            return True
        try:
            need('attempt' not in os.listdir(fd), why)
            try:
                saved = decode(read_at(fd, 'record.json', MAX_RECORD))
            except FileNotFoundError:
                pass
            else:
                need(type(saved) is dict and 'lifecycle' not in saved, why)
        finally:
            os.close(fd)
        return True

    def _cleanup_run(self, row):
        """The original RUN still subject to deletion, even if it has no OUT."""
        if row is None:
            return self.run if os.path.lexists(self.run) and not os.path.islink(self.run) else None
        item = row["work"]["run"]
        if item["phase"] == "removed":
            return None
        # a crash may leave the tombstone before the phase change; never inspect a replacement at the old name or treat a read error as gone
        paths = [self._work_tomb(item, row["identity"])]
        if item["phase"] == "source":
            paths.append(self.run)  # after staging even the same inode could be a replacement
        for path in paths:
            try:
                parent = os.lstat(os.path.dirname(path))
                st = os.lstat(path)
            except FileNotFoundError:
                continue
            if (stat.S_ISDIR(st.st_mode) and [st.st_dev, st.st_ino] == item["inode"]
                    and [parent.st_dev, parent.st_ino] == item["parent"]):
                return path
        return None

    def output_generations(self, row, live):
        """[(label, OUT directory)] of every output generation that cleanup deletes and that is still there: live, staged, saved, a<n>.saved.<k>, in that order.
What is a link or not owned is not listed. A tombstone or staging that cannot be examined is an error: clean must not delete what it has not seen."""
        gens = []

        def add(label, path):
            try:
                st = os.lstat(path)
            except FileNotFoundError:
                return
            if stat.S_ISDIR(st.st_mode):
                gens.append((label, path))

        if live is not None:
            add("live", live + "/out")
        if row is None:
            self._staged_generation(add)
        if row is not None and row["phase"] == "deleting":
            # clean_finish removes them only after it committed this phase, so a clean stopped there leaves them
            saved_tomb, state_tomb = self.root + "/runs/.clean." + self.id, self.path + ".clean"
            if row["saved"] is not None and os.path.lexists(saved_tomb) and not os.path.islink(saved_tomb) \
                    and self._dir_identity(saved_tomb) == row["saved"]:
                add("saved", saved_tomb + "/out")
            if os.path.lexists(state_tomb) and not os.path.islink(state_tomb) and self._dir_identity(state_tomb) == row["state"]:
                self._retained_generations(state_tomb, add)
            return gens
        for base in (self.root + "/runs/" + self.id, self.root + "/runs/.clean." + self.id):
            if os.path.lexists(base):
                if not os.path.islink(base):
                    add("saved", base + "/out")
                break
        for base in (self.path, self.path + ".clean"):
            if os.path.lexists(base):
                if not os.path.islink(base):
                    self._retained_generations(base, add)
                break
        return gens

    @staticmethod
    def _retained_generations(base, add):
        """In numeric order of attempts and copies."""
        found = [(int(m[1]), int(m[2]), name) for name in os.listdir(base)
                 if (m := re.fullmatch(r"a([0-9]{1,3})\.saved\.([0-9]{1,3})", name))]
        for _, _, name in sorted(found):
            add(name, base + "/" + name + "/out")

    def _staged_generation(self, add):
        """Only staging that save-stage.json proves this run's own: recover_stage refuses any other."""
        try:
            fd = directory(self.path)
        except FileNotFoundError:
            return
        try:
            try:
                stage = decode(read_at(fd, "save-stage.json", 4096, 0o600))
                st = os.stat("save.stage", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return
            if type(stage) is not dict or set(stage) - {"fs"} != {"identity", "device", "inode"}:
                return
            try:
                self._stage_remounted(fd, stage)
            except Refuse:
                return
            if (stage["identity"] == self.show()["prepared"]["identity"]
                    and stat.S_ISDIR(st.st_mode) and (st.st_dev, st.st_ino) == (stage["device"], stage["inode"])):
                add("staged", self.path + "/save.stage/out")
        finally:
            os.close(fd)

    def legacy_snapshot(self, row):
        need(row.get("run") == self.run and "lifecycle" not in row, "not the registered legacy run")
        saved = self.root + "/runs/" + self.id
        fd = directory(saved)
        try:
            original = decode(read_at(fd, "record.json", MAX_RECORD))
            need(type(original) is dict and original.get("run") == self.run and "lifecycle" not in original, "legacy save belongs to another run")
            need(all(original.get(key) == row.get(key) for key in ("base", "class", "repo", "url"))
                 and not original.get("closed"), "conflicting or post-close legacy save")
            refs = read_at(fd, "verified", MAX_REFS)
        finally:
            os.close(fd)
        return refs

    def clean_history(self, *, product=False):
        """Private roots and accepted generation for the clone clean still owns. On resume either rename may have committed without its phase change, so only the
recorded directories are resolved, never a new RUN or save."""
        self.require_lock()
        row = self.registry()
        need(row is not None, "missing cleanup registry row")
        saved = self.root + "/runs/" + self.id
        if "lifecycle" not in row:
            self.legacy_check()
            refs = self.legacy_snapshot(row)
            return row, refs, None, saved

        pending = self.clean_pending()
        state = self.path
        if pending:
            def owned(parent, src, dst, expected):
                if expected is None:
                    return None
                tomb = parent + "/" + dst
                path = tomb if os.path.lexists(tomb) else parent + "/" + src
                need(self._dir_identity(path) == expected, "cleanup history ownership mismatch")
                return path
            saved, state = (owned(*item) for item in self._clean_paths(pending))
        fd = directory(state)
        try:
            if pending:
                record = decode(read_at(fd, "state.json", MAX_RECORD, 0o600))
                # validation of the private skills manifest also uses path
                owner = Store(self.run, cleanup=True)
                owner.path = state
                owner._validate(record, fd)
                need(record["prepared"]["identity"] == pending["identity"], "cleanup history identity mismatch")
            else:
                record = self.show()
            refs = read_at(fd, "prepared.refs", MAX_REFS, 0o600)
        finally:
            os.close(fd)
        attempt = record["attempts"][-1]
        verified = attempt["verified"]
        if saved and verified:
            fd = directory(saved)
            try:
                need(read_at(fd, "attempt", 96, 0o600) == self._marker(record, attempt["n"], verified["nonce"]),
                     "cleanup requires the verified generation")
            finally:
                os.close(fd)
        else:
            saved = None
        # discard can bypass the merge check; its plain resume has no authority over positive history, even with a verified generation
        if pending and pending.get("discard") is not False and not product:
            saved = None
        return row, refs, record["prepared"]["base_sha"], saved

    def clean_product(self, pending, *, product=None):
        cls = self.authority().get("class")
        if cls == "write" or (pending and "product" in pending):
            from local_run import lifecycle_product
            return lifecycle_product(self, self._cleanup_run(pending), product=product)
        if cls == "read-only":
            self.check_report_mail(pending)

    def check_report_mail(self, pending):
        """Every surviving OUT, copies without a report included."""
        from local_run import out_has_patches, patch_series
        for label, out in self.output_generations(pending, self._cleanup_run(pending)):
            try:
                os.close(directory(out, private_leaf=False))
                unexpected = out_has_patches(out, strict=True)
                if not unexpected:
                    series = patch_series(os.path.dirname(out), strict=True)
                    unexpected = bool(series and series[0])
            except (Refuse, OSError, ValueError) as e:
                raise Refuse("cannot inspect read-only patches in " + label + "; preserve the run") from e
            if unexpected:
                raise ReadOnlyPatches("unexpected read-only patches in " + label + "; preserve the run")

    def clean_outputs(self):
        """Read-only. discard and kept are null for an intent that does not record them."""
        self.require_lock()
        row = self.clean_pending()
        live = self._cleanup_run(row)
        # only a committed RUN staging phase permits partial recursive deletion; live/out can still hold files to keep when the clone is gone
        inspect = live
        # a replacement at RUN must never supply the class or the report
        report = live + "/out" if live and row and self.authority().get("class") == "read-only" else None
        if live is not None and row is not None and row["work"]["run"]["phase"] == "staged":
            try:
                os.lstat(live + "/clone")
            except FileNotFoundError:
                inspect = None
            if report:
                try:
                    os.lstat(report)
                except FileNotFoundError:
                    report = None
        return dict(live=live, inspect=inspect, report=report, pending=row is not None, discard=row.get("discard") if row is not None else None,
                    kept=row.get("kept") if row is not None else None,
                    kept_files=row.get("kept_files") if row is not None else None,
                    generations=[dict(label=label, out=out) for label, out in self.output_generations(row, live)])

    def clean_begin(self, discard=False, kept=None, files=None):
        kept = kept_map(kept)
        files = kept_files(files)
        product = {}
        record, work = self.clean_check(discard, product=product)
        self.recover_stage(cleanup=(work, record["prepared"]["identity"]))
        saved = self.root + "/runs/" + self.id
        marker = None
        if os.path.lexists(saved):
            marker = digest(self._marker(record, *self._saved_marker(record)))
            saved_id = self._dir_identity(saved)
        else:
            saved_id = None
        need(not os.path.lexists(self.path + ".clean")
             and not os.path.lexists(self.root + "/runs/.clean." + self.id),
             "unowned cleanup tombstone; preserve it for investigation")
        row = dict(run=self.run, identity=record["prepared"]["identity"],
                   state=self._dir_identity(self.path), saved=saved_id, phase="intent", work=work,
                   discard=bool(discard), kept=kept, kept_files=files,
                   fs=dict(state=self._dir_fs(self.path), saved=self._dir_fs(saved) if saved_id else None))
        if len(encode(row)) > 24576:
            row["kept_files"] = None   # too long to be read back: a resumed clean keeps again, which is safe
        if len(encode(row)) > 24576:
            row["kept"] = None
        if product:
            product["marker"] = marker
            validate_clean_product(product)
            row["product"] = product
            need(len(encode(row)) + 1024 <= MAX_REGISTRY, "cleanup patch evidence too large; preserve the run")
        # the last step before the intent: a refusal here leaves the run untouched, and a resumed clean starts after the intent
        self._receipt(record, discard)
        self._clean_commit(row)
        return row

    def _claims(self, record):
        """Member claims from the lead's verified saved copy, never RUN: only counts and enumerated values, never the member's text."""
        claims = dict(status=None, exit_code=None, skips=None, deviations=None)
        a = record["attempts"][-1]
        v = a["verified"]
        try:
            if v is None or self._saved_marker(record) != (a["n"], v["nonce"]):
                return claims
            fd = directory(self.root + "/runs/" + self.id + "/out", private_leaf=False)
            try:
                doc = decode(read_at(fd, "manifest.json", MAX_MANIFEST))
            finally:
                os.close(fd)
        except (OSError, Refuse):
            return claims
        if type(doc) is not dict:
            return claims
        if doc.get("status") in ("DONE", "BLOCKED"):
            claims["status"] = doc["status"]
        done = doc.get("done")
        if type(done) is dict and type(done.get("exit_code")) is int and 0 <= done["exit_code"] <= 255:
            claims["exit_code"] = done["exit_code"]
        if type(doc.get("gates")) is list:
            claims["skips"] = sum(1 for g in doc["gates"] if type(g) is dict and g.get("result") == "not run")
        if type(doc.get("deviations")) is list:
            claims["deviations"] = len(doc["deviations"])
        return claims

    def receipt_name(self, record):
        """A run id used again has another prepared identity."""
        return "%s.%s.json" % (self.id, record["prepared"]["identity"])

    def _receipt_put(self, name, data):
        """True when written, False when equal bytes exist. Only clean_begin comes here, through _receipt: with
        the lock held and no intent pending, a receipt here is provisional."""
        need(len(data) <= MAX_RECEIPT, "it exceeds the limit of %d bytes" % MAX_RECEIPT)
        made = not os.path.lexists(self.receipts)
        fd = directory(self.receipts, True)
        try:
            if made:
                area = directory(self.area)
                try:
                    sync_dir(area, "outcome receipt directory")
                finally:
                    os.close(area)
            # this run's lock is held, so a leftover temporary name is a dead writer's; removing it also returns a published receipt to one link
            tmp = "." + name + ".new"
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp, dir_fd=fd)
            try:
                # anything but a bounded plain private file refuses
                existing = read_at(fd, name, MAX_RECEIPT, 0o600)
            except FileNotFoundError:
                existing = None
            if existing == data:
                return False
            if existing is not None:
                # no intent was committed for this identity, so the facts may have moved on
                atomic(fd, name, data, tmp)
                return True
            f = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600, dir_fd=fd)
            try:
                with os.fdopen(f, "wb") as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(stream.fileno())
                # link(2) fails when the name exists: a rename that cannot replace
                os.link(tmp, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp, dir_fd=fd)
            sync_dir(fd, "outcome receipt")
            return True
        finally:
            os.close(fd)

    def _receipt(self, record, discard):
        """A failure refuses an ordinary clean; an explicit discard goes on."""
        name = self.receipt_name(record)
        where = self.receipts + "/" + name
        failures = (Refuse, OSError, ValueError, TypeError, LookupError, RecursionError)
        try:
            self._receipt_put(name, encode(outcome(self.id, record, self.authority(), applied_record(self),
                                                   self._claims(record), "discarded" if discard else "cleaned")))
            return
        except failures as e:
            if not discard:
                raise Refuse("outcome receipt %s cannot be written (%s); nothing was removed: correct the cause "
                             "and rerun local clean, or --discard drops the run without a receipt" % (where, e)) from e
            cause = str(e)
        try:
            self._receipt_put(name, encode(dict(version=RECEIPT_VERSION, run=self.id, disposition=NO_RECEIPT)))
            noted = 'disposition "%s" is recorded there' % NO_RECEIPT
        except failures as e:
            noted = 'disposition "%s" could not be recorded (%s)' % (NO_RECEIPT, e)
        try:
            print("qargi: lifecycle: warning: outcome receipt %s was not written (%s); discard goes on: %s"
                  % (where, cause, noted), file=sys.stderr)
        except OSError:
            pass  # the discard was asked for explicitly, even if stderr is broken

    def _clean_paths(self, row):
        return [(self.root + "/runs", self.id, ".clean." + self.id, row["saved"]),
                (self.area, self.id, self.id + ".clean", row["state"])]

    @contextlib.contextmanager
    def _removal_guard(self, work, identity):
        # a registration from before the rename can still name the source when its files live under the tombstone; follow no replacement at RUN
        roots = {self.path, self.path + ".clean", self.root + "/runs/" + self.id,
                 self.root + "/runs/.clean." + self.id}
        for item in work.values():
            if item and item["phase"] != "removed":
                roots.update((item["path"], self._work_tomb(item, identity)))
        # the caller holds the run lock; no authority query or product verification inside this leaf lock (registration takes EX)
        with self._registry_lock(fcntl.LOCK_EX) as (fd, lock):
            check_removal(fd, roots, self.run)
            yield lock

    def clean_stage(self):
        row = self.clean_pending()
        need(row is not None, "no recorded cleanup intent")
        if row["phase"] == "deleting":
            return
        with self._removal_guard(row["work"], row["identity"]):
            self._stage_owned(row)

    def _stage_owned(self, row):
        for parent, src, dst, expected in self._clean_paths(row):
            original, tomb = parent + "/" + src, parent + "/" + dst
            if expected is None:
                need(not os.path.lexists(original) and not os.path.lexists(tomb), "unexpected cleanup path")
                continue
            if os.path.lexists(original):
                need(not os.path.lexists(tomb) and self._dir_identity(original) == expected,
                     "cleanup source ownership mismatch")
                fd = directory(parent)
                try:
                    os.rename(src, dst, src_dir_fd=fd, dst_dir_fd=fd)
                    sync_dir(fd, "cleanup rename")
                finally:
                    os.close(fd)
            need(self._dir_identity(tomb) == expected, "cleanup tombstone ownership mismatch")
        row["phase"] = "staged"
        self._clean_commit(row)

    def clean_finish(self):
        self.clean_remove()
        self.clean_forget()

    def clean_remove(self):
        """The intent stays until shell bookkeeping has finished."""
        row = self.clean_pending()
        need(bool(self.authority().get("cleaned")), "registry must commit cleaned before lifecycle cleanup")
        need(row is not None and row["phase"] in ("staged", "deleting"), "cleanup was not staged")
        self.clean_work()
        row = self.clean_pending()
        with self._removal_guard(row["work"], row["identity"]):
            self._remove_owned(row)

    def _remove_owned(self, row):
        row["phase"] = "deleting"
        self._clean_commit(row)
        need(shutil.rmtree.avoids_symlink_attacks, "safe cleanup unavailable")
        for parent, src, dst, expected in self._clean_paths(row):
            need(not os.path.lexists(parent + "/" + src), "unexpected replacement during cleanup")
            tomb = parent + "/" + dst
            if os.path.lexists(tomb):
                need(expected is not None and self._dir_identity(tomb) == expected,
                     "cleanup tombstone ownership mismatch")
                fd = directory(parent)
                try:
                    shutil.rmtree(dst, dir_fd=fd)
                    sync_dir(fd, "cleanup")
                finally:
                    os.close(fd)

    def clean_forget(self):
        row = self.clean_pending()
        need(row and row["phase"] == "deleting" and self.authority().get("cleaned")
             and all(item is None or item["phase"] == "removed" for item in row["work"].values()),
             "cleanup has not completed")
        for parent, src, dst, _ in self._clean_paths(row):
            for name in (src, dst):
                try:
                    os.lstat(parent + "/" + name)
                except FileNotFoundError:
                    continue
                raise Refuse("unexpected replacement during cleanup")
        fd = directory(self.area)
        try:
            os.unlink(self.clean_name, dir_fd=fd)
            sync_dir(fd, "cleanup record removal")
        finally:
            os.close(fd)

    def drop(self):
        self.require_lock()
        row = self.registry(require_file=True)
        need(row is not None and bool(row.get("cleaned")), "registry must commit cleaned before lifecycle cleanup")
        if self.clean_pending() is None:
            if not os.path.lexists(self.path):
                return
            self.clean_begin(discard=True)
        self.clean_stage()
        self.clean_finish()

    @staticmethod
    def _work_identity(path):
        fd, identity = Store.open_work(path)
        os.close(fd)
        return identity

    @staticmethod
    def open_work(path, private_leaf=True):
        """(descriptor, identity), both read without following a link, so what is read through the descriptor is the directory the identity names."""
        parent = directory(os.path.dirname(path), private_leaf=False)
        try:
            st = os.fstat(parent)
            fd = os.open(os.path.basename(path), os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=parent)
        finally:
            os.close(parent)
        try:
            dst = os.fstat(fd)
            if private_leaf:
                private(dst, 0o700)
        except BaseException:
            os.close(fd)
            raise
        return fd, dict(path=path, inode=[dst.st_dev, dst.st_ino], parent=[st.st_dev, st.st_ino])

    @staticmethod
    def _stamp_generation(fd):
        """Write and return a random token: device and inode can be met again by another directory once the first is removed, the token cannot."""
        token = uuid.uuid4().hex
        f = os.open(TMP_TOKEN, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(f, 'wb') as stream:
            stream.write(token.encode() + b'\n')
            stream.flush()
            os.fsync(stream.fileno())
        return token

    @staticmethod
    def tmp_generation(fd):
        """The directory is a member's to write, so only a plain, private file of the lead's with no second name passes."""
        data = read_at(fd, TMP_TOKEN, 64, 0o600)
        need(re.fullmatch(rb'[0-9a-f]{32}\n', data), 'the generation token of TMP is malformed')
        return data[:-1].decode()

    def _validate_work(self, work, cleaning=False):
        shape(work, 'run tmp')
        need(work['run'] is not None, 'missing RUN ownership')
        for key, item in work.items():
            if key == 'tmp' and item is None:
                continue
            # cleanup needs no token, so a record without one is cleaned as well
            shape(item, ('path inode parent phase' if cleaning else 'path inode parent') + (' fs' if type(item) is dict and 'fs' in item else '')
                  + (' generation' if key == 'tmp' and type(item) is dict and 'generation' in item else ''))
            need(key != 'tmp' or 'generation' not in item
                 or (type(item['generation']) is str and re.fullmatch(r'[0-9a-f]{32}', item['generation'])), 'invalid TMP generation')
            fs_record(item.get('fs'))
            # a cleanup record names the original object, not today's target of the path
            canonical(item['path'], follow=not cleaning)
            need(item['path'] == self.run if key == 'run' else
                 item['path'] == self.run + '/tmp' or
                 bool(re.fullmatch(r'qargi-run\.[A-Za-z0-9]{6}', os.path.basename(item['path']))),
                 'invalid prepared work path')
            for field in ('inode', 'parent'):
                value = item[field]
                need(type(value) is list and len(value) == 2 and
                     all(type(n) is int and n >= 0 for n in value), 'invalid work ownership')
            if cleaning:
                need(item['phase'] in ('source', 'staged', 'removed'), 'invalid work cleanup phase')

    @staticmethod
    def _work_tomb(item, identity):
        parent, name = os.path.split(item['path'])
        return parent + '/.clean.' + name + '.' + identity

    @staticmethod
    def _check_work(item):
        if os.path.lexists(item['path']):
            need(Store._work_identity(item['path']) == {k: item[k] for k in ('path', 'inode', 'parent')},
                 'work cleanup ownership mismatch; nothing was removed')

    @staticmethod
    def _work_entry(parent, name):
        try:
            return os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return None

    def _work_probe(self, item, parent, tomb):
        """Only entries of the anchored original parent, never replacements."""
        st = os.fstat(parent)
        need([st.st_dev, st.st_ino] == item['parent'], 'work cleanup parent ownership mismatch')
        staged = self._work_entry(parent, tomb)
        if staged is not None:
            need(item['phase'] != 'removed', 'unexpected work cleanup tombstone')
            need(stat.S_ISDIR(staged.st_mode) and [staged.st_dev, staged.st_ino] == item['inode'],
                 'work cleanup tombstone ownership mismatch')
            private(staged, 0o700)
        source = self._work_entry(parent, os.path.basename(item['path']))
        if item['phase'] == 'source' and staged is None and source is not None:
            need(stat.S_ISDIR(source.st_mode) and [source.st_dev, source.st_ino] == item['inode'],
                 'work cleanup ownership mismatch; nothing was removed')
            private(source, 0o700)
        return source is not None, staged is not None

    def clean_work(self):
        """Delete the owned tombstones, never recreated source entries. rm inherits the registry lock and the parent, so an interrupted caller bars registration
until its rm has stopped."""
        row = self.clean_pending()
        need(row is not None and row['phase'] in ('staged', 'deleting'), 'cleanup was not staged')
        for parent, src, dst, expected in self._clean_paths(row):
            need(not os.path.lexists(parent + '/' + src), 'unexpected replacement during cleanup')
            tomb = parent + '/' + dst
            if os.path.lexists(tomb):
                need(expected is not None and self._dir_identity(tomb) == expected,
                     'cleanup tombstone ownership mismatch')
        if "product" in row or row.get("discard") is False:
            self.clean_product(row)
        with contextlib.ExitStack() as stack:
            parents, tombs, present = {}, {}, {}
            run = row['work']['run']
            # RUN first, so that internal TMP never resolves through a new RUN
            for key in ('run', 'tmp'):
                item = row['work'][key]
                if item is None:
                    continue
                tombs[key] = os.path.basename(self._work_tomb(item, row['identity']))
                internal = key == 'tmp' and item['path'] == self.run + '/tmp'
                if item['phase'] == 'removed':
                    present[key] = (False, False)
                    # a removed internal TMP must never open a replacement RUN
                    if not internal:
                        try:
                            parent = directory(os.path.dirname(item['path']), private_leaf=False)
                            stack.callback(os.close, parent)
                            st = os.fstat(parent)
                            if [st.st_dev, st.st_ino] == item['parent']:
                                parents[key] = parent
                        except (OSError, Refuse):
                            pass
                    continue
                if internal:
                    source, staged = present['run']
                    if run['phase'] != 'source' or staged:
                        need(item['phase'] == 'removed', 'internal TMP completion missing before RUN staging')
                        continue
                    if not source:
                        # the original RUN is absent, so its internal TMP is too
                        continue
                    parent = os.open(os.path.basename(self.run), os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW,
                                     dir_fd=parents['run'])
                else:
                    try:
                        parent = directory(os.path.dirname(item['path']), private_leaf=False)
                    except FileNotFoundError:
                        need(item['phase'] == 'removed', 'work cleanup parent missing before completion')
                        present[key] = (False, False)
                        continue
                stack.callback(os.close, parent)
                if internal:
                    private(os.fstat(parent), 0o700)
                parents[key] = parent
                present[key] = self._work_probe(item, parent, tombs[key])

            # everything passed before any deletion
            lock = stack.enter_context(self._removal_guard(row["work"], row["identity"]))
            for key in ('tmp', 'run'):
                item = row['work'][key]
                if item is None:
                    continue
                parent = parents.get(key)
                if item['phase'] == 'removed':
                    try:
                        seen = parent is not None and self._work_entry(parent, os.path.basename(item['path'])) is not None
                    except OSError:
                        seen = False
                    if seen:
                        print('qargi: lifecycle: replacement preserved at %s; original cleanup completed' %
                              item['path'], file=sys.stderr)
                    continue
                if parent is None:
                    if item['phase'] != 'removed':
                        item['phase'] = 'removed'
                        self._clean_commit(row)
                    continue
                tomb = tombs[key]
                source, staged = self._work_probe(item, parent, tomb)
                if item['phase'] == 'source' and source and not staged:
                    os.rename(os.path.basename(item['path']), tomb, src_dir_fd=parent, dst_dir_fd=parent)
                    sync_dir(parent, 'work cleanup rename')
                    self._work_probe(item, parent, tomb)
                    staged = True
                if item['phase'] != 'removed':
                    item['phase'] = 'staged'
                    self._clean_commit(row)
                    if staged:
                        open_dirs(parent, tomb)
                        subprocess.run(['rm', '-rf', '--one-file-system', '--',
                                        '/proc/self/fd/%d/%s' % (parent, tomb)],
                                       env={'PATH': clean_path()}, close_fds=True, pass_fds=(parent, lock), check=True)
                        need(self._work_entry(parent, tomb) is None,
                             'work cleanup incomplete; retained mounted filesystem')
                        sync_dir(parent, 'work cleanup deletion')
                    item['phase'] = 'removed'
                    self._clean_commit(row)
                if self._work_entry(parent, os.path.basename(item['path'])) is not None:
                    print('qargi: lifecycle: replacement preserved at %s; original cleanup completed' %
                          item['path'], file=sys.stderr)


def ready(store, *, closed=False):
    """False for a legacy run, which is inspected and never adopted."""
    store.require_lock()
    try:
        row = store.authority(cleanup=closed)
    except Legacy:
        print("qargi: warning: legacy run: writable snapshots provide limited inspection/recovery only; re-prepare before runtime dispatch", file=sys.stderr)
        return False
    if closed and store.clean_pending() is not None:
        return True
    if closed and row.get("cleaned") and not os.path.lexists(store.path):
        return True
    if closed and (row.get("closed") or row.get("cleaned")):
        store._quiescent(store.show()["attempts"][-1])
    else:
        # clean inventories an interrupted save's staging before clean_begin recovers it
        store.reconcile(stage=not closed)
    return True


RECEIPT_PROJECT = re.compile(r"[a-z][a-z0-9]{0,23}")
RECEIPT_PROFILE = re.compile(r"[a-z][a-z0-9-]{0,63}")
RECEIPT_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@/-]{0,79}")
PROFILE_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\.md")
PROFILE_WHY = re.compile(r"[a-z][a-z0-9-]{0,39}")
MEDIUM_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")       # lib/medium.py SLUG
MEDIUM_CONTENT = re.compile(r"[0-9a-f]{16}")              # lib/packs_check.py content_hash
SHA256 = re.compile(r"[0-9a-f]{64}")


def _admitted(check, value):
    """Never raises."""
    try:
        check(value)
    except Refuse:
        return None
    return json.loads(json.dumps(value))


def receipt_time(value):
    """Never raises."""
    try:
        stamp(value)
    except Refuse:
        return None
    return value


def receipt_repo_profile(value):
    """file null with a sha256 means a profile whose name is not kept. Never raises."""
    if type(value) is not dict or "file" not in value or not set(value) <= {"file", "sha256", "why"}:
        return None
    name = value["file"]
    if name is not None and type(name) is not str:
        return None
    out = {"file": _form(name, PROFILE_FILE)}
    for key, pattern in (("sha256", SHA256), ("why", PROFILE_WHY)):
        item = value.get(key)
        if item is not None and _form(item, pattern) is None:
            return None
        out[key] = item
    return out


def receipt_medium(row):
    """Never raises."""
    name, content = _form(row.get("medium"), MEDIUM_NAME), _form(row.get("medium_content"), MEDIUM_CONTENT)
    return {"name": name, "content": content} if name is not None and content is not None else None


def receipt_mode(row):
    """None when the row has neither key: a runtime without command dispatch, whose mode is not recorded."""
    if "in_session_runtime" in row:
        return "in-session" if _form(row["in_session_runtime"], FACT_RUNTIME) else None
    request = row.get("command_request")
    return "command" if type(request) is int and request == 1 and _form(row.get("runtime"), FACT_RUNTIME) else None


def outcome(run_id, record, row, applied, claims, disposition):
    """The receipt's facts. A fact out of its form is null, never guessed; the row's lead, actor and feature are never copied. A new key needs a new version."""
    def text(value, pattern):
        return value if isinstance(value, str) and re.fullmatch(pattern, value, flags=re.ASCII) else None
    prepared = record["prepared"]
    request = prepared.get("request")
    verified = record["attempts"][-1]["verified"]
    status = applied["status"] if applied is not None and applied["status"] in ("built", "done") else None
    attempts = []
    for a in record["attempts"][-MAX_RECEIPT_ATTEMPTS:]:
        d = a["dispatch"] or {}
        attempts.append(dict(n=a["n"], outcome=d.get("outcome"), started=d.get("started"), ended=d.get("ended"),
                             seconds=d["seconds"] if integer(d.get("seconds"), 0, MAX_SECONDS) else None,
                             launched=_admitted(check_launched, d["launched"]) if "launched" in d else None,
                             usage=_admitted(check_usage, d["usage"]) if "usage" in d else None))
    usage = attempts[-1]["usage"] if attempts else None
    return {
        "version": RECEIPT_VERSION,
        "run": run_id,
        "slug": text(row.get("slug"), r"[a-z0-9][a-z0-9-]{0,40}"),
        "role": text(row.get("ability"), r"[a-z][a-z0-9-]{0,63}"),
        "class": row.get("class") if row.get("class") in ("write", "read-only") else None,
        "project": _form(row.get("project"), RECEIPT_PROJECT),
        "profile": _form(row.get("profile"), RECEIPT_PROFILE),
        "runtime": _form(row.get("runtime"), FACT_RUNTIME),
        "mode": receipt_mode(row),
        "asked_model": _form(row.get("model"), RECEIPT_MODEL),
        "asked_effort": _form(row.get("effort"), FACT_EFFORT),
        "prepared": receipt_time(row.get("started")),
        "repo_profile": receipt_repo_profile(row.get("repo_profile")),
        "medium": receipt_medium(row),
        "base": dict(branch=prepared["base"], commit=prepared["base_sha"]),
        "final_commit": applied["tip"] if status else None,
        "requested": dict(model=request["model_id"] if request else None,
                          effort=request["effort"] if request else None),
        "observed": dict(model=usage.get("model") if usage else None, effort=None),
        "attempts": attempts,
        "attempt_count": len(record["attempts"]),
        "verification": dict(state="verified" if verified else "unverified",
                             at=verified["at"] if verified else None),
        "apply": status or ("closed" if row.get("closed") else "none"),
        "done": dict(status=claims["status"], exit_code=claims["exit_code"]),
        "skips": claims["skips"],
        "deviations": claims["deviations"],
        "disposition": disposition,
    }


def applied_record(store):
    """The private apply record, never RUN/applied. An invalid one refuses."""
    path = store.root + "/apply"
    if not os.path.lexists(path):
        return None
    root = directory(store.root)
    try:
        fd = os.open("apply", os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=root)
        need(os.fstat(fd).st_uid == os.geteuid(), "apply directory is not lead-owned")
    finally:
        os.close(root)
    try:
        try:
            row = decode(read_at(fd, store.id + ".json", MAX_RECORD, 0o600))
        except FileNotFoundError:
            return None
        need(type(row) is dict and row.get("run") == store.run
             and row.get("status") in ("started", "built", "done"), "invalid apply authority")
        if row["status"] in ("built", "done"):
            need(isinstance(row.get("tip"), str) and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", row["tip"])
                 and isinstance(row.get("branch"), str) and bool(row["branch"]), "invalid applied branch/tip")
        return row
    finally:
        os.close(fd)


def observe_apply(state, row, *, listing=False):
    """Never infer a private tip from a branch."""
    if "lifecycle" not in row and not re.fullmatch(r"qargi\.[A-Za-z0-9]{6}", os.path.basename(row["run"])):
        return None, None
    store = Store(row["run"])
    need(store.root == os.path.realpath(state), "state root mismatch")
    if "lifecycle" in row:
        if listing:
            store.show_registered(row)
        else:
            store.show()
    else:
        store.check_no_remnants()
    applied = applied_record(store)
    if applied:
        need(type(applied.get("schema", 1)) is int and applied.get("schema", 1) == 1,
             "unsupported private apply record")
    return store, applied


def current_verified(store):
    """A failed save is not a current verified product."""
    record = store.show()
    a = record["attempts"][-1]
    store._quiescent(a)
    v = a["verified"]
    return v is not None and store._saved_marker(record) == (a["n"], v["nonce"])


def product_tree(path):
    """Never follow links or open special files."""
    result = {}
    def visit(fd, prefix):
        for name in sorted(os.listdir(fd)):
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            key = prefix + name
            if stat.S_ISLNK(st.st_mode):
                result[key] = ("link", os.readlink(name, dir_fd=fd))
            elif stat.S_ISDIR(st.st_mode):
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=fd)
                try:
                    result[key] = ("dir",)
                    visit(child, key + "/")
                finally:
                    os.close(child)
            else:
                need(stat.S_ISREG(st.st_mode), "OUT contains a special file")
                child = os.open(name, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW, dir_fd=fd)
                try:
                    need(stat.S_ISREG(os.fstat(child).st_mode), "OUT file changed kind")
                    h = hashlib.sha256()
                    while block := os.read(child, 1024 * 1024):
                        h.update(block)
                    result[key] = ("file", h.hexdigest())
                finally:
                    os.close(child)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
    try:
        visit(fd, "")
    finally:
        os.close(fd)
    return result


def product_matches(store):
    store.require_lock()
    store.show()
    try:
        accepted = current_verified(store)
    except FileNotFoundError:
        accepted = False
    if store.authority().get("class") == "write":
        from local_run import check_apply_mirrors, lifecycle_product
        applied = applied_record(store)
        need(accepted or not applied,
             "apply evidence without its accepted generation; preserve the run")
        live = store.run if os.path.lexists(store.run) else None
        if applied:
            lifecycle_product(store, live, removing=False)
        else:
            check_apply_mirrors(None, live, store.root + "/runs/" + store.id)
    if accepted and os.path.lexists(store.run):
        need(product_tree(store.run + "/out") == product_tree(store.saved_copy() + "/out"),
             "OUT changed since acceptance; retained product was not replaced; re-prepare")
    return accepted


def copy_product(src, dst):
    """In this process, so that no child survives it."""
    source = os.open(src, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
    try:
        os.mkdir(dst, 0o700)
        target = os.open(dst, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW)
        try:
            def copy_tree(sfd, tfd):
                for name in os.listdir(sfd):
                    st = os.stat(name, dir_fd=sfd, follow_symlinks=False)
                    if stat.S_ISLNK(st.st_mode):
                        os.symlink(os.readlink(name, dir_fd=sfd), name, dir_fd=tfd)
                        continue
                    child = os.open(name, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW, dir_fd=sfd)
                    try:
                        st = os.fstat(child)
                        if stat.S_ISDIR(st.st_mode):
                            os.mkdir(name, 0o700, dir_fd=tfd)
                            dest = os.open(name, os.O_RDONLY | os.O_DIRECTORY | NOFOLLOW, dir_fd=tfd)
                            try:
                                copy_tree(child, dest)
                            finally:
                                os.close(dest)
                        else:
                            need(stat.S_ISREG(st.st_mode), "OUT contains a special file")
                            dest = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | NOFOLLOW,
                                           stat.S_IMODE(st.st_mode) & 0o777, dir_fd=tfd)
                            with os.fdopen(dest, "wb") as stream:
                                while block := os.read(child, 1024 * 1024):
                                    stream.write(block)
                                stream.flush()
                                os.fsync(stream.fileno())
                    finally:
                        os.close(child)
                sync_dir(tfd, "product copy")
            copy_tree(source, target)
        finally:
            os.close(target)
    finally:
        os.close(source)


def save_product(store, refs, source_head=None):
    """Publish a generation, then commit acceptance with no reconcile between. A different OUT requires a new dispatch."""
    store.require_lock()
    record = store.show()
    prepared = record["prepared"]
    if 'skills' in prepared:
        import member_skills as MS
        MS.manifest(store, prepared['skills'], full=True)
    d = record["attempts"][-1]["dispatch"]
    need(d is None or d["outcome"] == "ok",
         "dispatch did not succeed; output cannot be attributed to this attempt; re-prepare")
    review = review_attempt(record, store.authority())
    if os.path.lexists(store.run) and review:
        import report_scan
        report_scan.lifecycle(record, store.run)
    if product_matches(store):
        saved = store.saved_copy()
        store.verified(refs)
        return saved
    marker = store.prepare_save()  # keep its newline: no shell decoding
    runs = store.root + "/runs"
    os.close(directory(runs, True, tighten=True))
    tmp = store.stage_product()
    try:
        copy_product(store.run + "/out", tmp + "/out")
        for name in ("run.bundle", "ability", "class", "profile", "task.md"):
            src = store.run + "/" + name
            if os.path.isfile(src) and not os.path.islink(src):
                child = os.open(src, os.O_RDONLY | os.O_NONBLOCK | NOFOLLOW)
                with os.fdopen(child, "rb") as source, open(tmp + "/" + name, "xb") as target:
                    need(stat.S_ISREG(os.fstat(child).st_mode), "run metadata changed kind")
                    shutil.copyfileobj(source, target)
                    target.flush()
                    os.fsync(target.fileno())
        record = store.show()
        fd = directory(tmp)
        source = directory(store.path)
        try:
            atomic(fd, "attempt", marker.encode("ascii"))
            if not review and source_head is not None:
                need(isinstance(source_head, str) and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", source_head),
                     "invalid verified source commit")
                atomic(fd, "source-head", source_head.encode("ascii"))
            atomic(fd, "refs.before", read_at(source, "prepared.refs", MAX_REFS, 0o600))
            atomic(fd, "verified", refs)
            atomic(fd, "started", str(record["prepared"]["epoch"]).encode() + b"\n")
            atomic(fd, "record.json", encode(store.authority()))
            if "request" in record["prepared"]:
                # a mirror only: recovery and dispatch require the private state, never this file
                atomic(fd, "request.json", encode(record["prepared"]["request"]))
            if 'skills' in record['prepared']:
                import member_skills as MS
                doc = MS.manifest(store, record['prepared']['skills'], full=True)
                atomic(fd, 'skills.json', MS.encode(doc))
                os.mkdir(tmp + '/skills', 0o700)
                files, dirs = MS.collect(store.path + '/skills')
                MS.put_tree(tmp + '/skills', files, dirs)
        finally:
            os.close(fd)
            os.close(source)
        if review:
            import report_scan
            report_scan.lifecycle(record, tmp, stage=True)
        target = runs + "/" + store.id
        need(not os.path.lexists(target), "saved target unexpectedly exists")
        os.rename(tmp, target)
        fd = directory(runs)
        try:
            sync_dir(fd, "saved generation publish")
        finally:
            os.close(fd)
        store.verified(refs)
        return target
    finally:
        store.recover_stage()


# the commands that change nothing of a run: every other one is refused in a member's run and by its guard (lib/guard.py ATTEMPTS_READ, the same names).
# ready and ready-clean end a dead dispatch and lock-open holds the lock, so they are not here
READ_COMMANDS = ("check-tmp", "lock-match", "lock-check", "base-sha", "applied", "current", "clean-legacy-report", "clean-product", "product-matches", "verify-product",
                 "clean-check", "clean-check-discard", "clean-pending", "clean-outputs", "legacy-check", "saved-copy", "compare-input", "show", "gate")


def member_call(script):
    """True in a member's run. script: also by current directory, since a member of the lead's own session has no mark; an unreadable directory counts as one."""
    if os.environ.get("QARGI_MEMBER_RUN"):
        return True
    if not script:
        return False
    import marshal_refs
    try:
        return marshal_refs.in_member_run()
    except OSError:
        return True


def main(argv=None, script=False):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) > 1 and argv[0] not in READ_COMMANDS and member_call(script):
        print("qargi: lifecycle: %s is not available in a member run: it changes the lead's record of a run; report in your task output what you need"
              % "".join(c if c.isprintable() else "?" for c in argv[0][:40]), file=sys.stderr)
        return 2
    try:
        # clean-begin and clean-discard read stdin only with --kept-stdin: without it they never wait on a terminal
        need(len(argv) == 2 or (len(argv) == 3 and argv[0] in ("clean-begin", "clean-discard") and argv[2] == "--kept-stdin"),
             "attempts requires COMMAND RUN")
        cmd, run = argv[:2]
        if cmd == "check-tmp":
            data = sys.stdin.buffer.read(MAX_RECORD + 1)
            need(len(data) <= MAX_RECORD, "oversized TMP parent")
            check_allocation(run, decode(data))
            return 0
        store = Store(run, cleanup=cmd in ('lock-open', 'lock-match', 'lock-check', 'ready-clean')
                      or cmd.startswith('clean-'))
        if cmd == "lock-open":
            fd = store.open_lock()
            try:
                print("/proc/%d/fd/%d" % (os.getpid(), fd), flush=True)
                sys.stdin.buffer.read(1)
            finally:
                os.close(fd)
            return 0
        if cmd in ("lock-match", "lock-check"):
            (store.lock_match if cmd == "lock-match" else store.require_lock)()
            return 0
        if cmd in ("ready", "ready-clean"):
            result = ready(store, closed=cmd == "ready-clean")
        elif cmd == "base-sha":
            result = store.show()["prepared"]["base_sha"]
        elif cmd == "applied":
            store.require_lock()
            store.show()
            result = applied_record(store)
        elif cmd == "current":
            store.require_lock()
            need(current_verified(store), "re-verification required: no current verified saved generation")
            result = True
        elif cmd == "clean-legacy-report":
            store.legacy_check()
            row = store.registry()
            need(row and "lifecycle" not in row and row.get("class") == "read-only", "not a registered read-only run")
            result = store.check_report_mail(None)
        elif cmd == "clean-product":
            pending = store.clean_pending()
            row = store.authority()
            need(pending is not None, "no recorded cleanup intent")
            need(row.get("class") in ("write", "read-only"), "invalid cleanup run class")
            result = store.clean_product(pending)
            if result:
                # a replacement symlink at RUN must not select another registry row for the merge check
                result = dict(branch=result["branch"], tip=result["tip"],
                              repo=row.get("repo"), answers=row.get("answers"))
        elif cmd in ("product-matches", "verify-product"):
            product_matches(store)
            if cmd == "verify-product" and os.path.lexists(store.run):
                record = store.show()
                if review_attempt(record, store.authority()):
                    import report_scan
                    report_scan.lifecycle(record, store.run)
            d = store.show()["attempts"][-1]["dispatch"]
            if d is not None and d["outcome"] != "ok":
                print("NOTE structural validation of unsuccessful-attempt output is not acceptance", file=sys.stderr)
            result = True
        elif cmd in ("clean-check", "clean-check-discard"):
            result = store.clean_check(discard=cmd == "clean-check-discard")
        elif cmd in ("clean-begin", "clean-discard"):
            kept = files = None
            if len(argv) == 3:
                data = sys.stdin.buffer.read(MAX_RECORD + 1)
                need(len(data) <= MAX_RECORD, "oversized record of what was kept")
                if data.strip():
                    doc = decode(data)
                    need(type(doc) is dict and set(doc) == {"kept", "files"}, "invalid record of what was kept")
                    kept, files = doc["kept"], doc["files"]
            result = store.clean_begin(discard=cmd == "clean-discard", kept=kept, files=files)
        elif cmd in ("clean-pending", "clean-stage", "clean-work", "clean-finish", "clean-remove", "clean-forget", "clean-outputs", "legacy-check"):
            result = getattr(store, cmd.replace("-", "_"))()
        elif cmd == "saved-copy":
            try:
                result = store.saved_copy()
            except (FileNotFoundError, Refuse) as e:
                raise Refuse("re-verification required: no current verified saved generation (%s)" % e) from e
        elif cmd == "compare-input":
            row = store.authority()
            result = store.gate(closed=bool(row.get("closed")))
            result["baseline"] = store.path + "/" + result["baseline"]
        elif cmd in ("show", "gate", "reconcile", "prepare-save", "drop"):
            result = getattr(store, cmd.replace("-", "_"))()
        else:
            data = sys.stdin.buffer.read(2 * MAX_REFS + MAX_RECORD + 1)
            need(len(data) <= 2 * MAX_REFS + MAX_RECORD, "oversized lifecycle request")
            args = decode(data)
            need(type(args) is dict, "expected lifecycle request object")
            if "refs" in args:
                need(isinstance(args["refs"], str), "refs must be a string")
                args["refs"] = args["refs"].encode()
            need(cmd in ("init", "gate-pending", "begin", "member", "end", "verified", "save-product", "make-tmp", "tmp-drop"), "unknown lifecycle command")
            if cmd == "end":
                shape(args, "outcome")
            if cmd == "begin":                       # the launch fact is the in-process runner's alone
                need({"pending", "refs"} <= set(args) <= {"pending", "refs", "report_scan_required"}
                     and (args.get("report_scan_required") is None or type(args["report_scan_required"]) is bool),
                     "begin takes {pending, refs, report_scan_required}")
            if cmd == "gate-pending":
                args.setdefault("owner_pid", os.getppid())
            if cmd == "make-tmp":
                need(set(args) == {"parent"} and (args["parent"] is None or isinstance(args["parent"], str)), "make-tmp takes {parent}")
                result = store.make_tmp(args["parent"])
            elif cmd == "tmp-drop":
                result = store.drop_tmp(args)
            else:
                result = save_product(store, **args) if cmd == "save-product" else getattr(store, cmd.replace("-", "_"))(**args)
        print(json.dumps(result, sort_keys=True))
        return 0
    except ReadOnlyPatches as e:
        print("qargi: lifecycle: %s" % e, file=sys.stderr)
        return 4
    except TmpReplaced as e:
        print("qargi: lifecycle: %s" % str(e)[:1000], file=sys.stderr)
        return 3
    except (Refuse, OSError, TypeError, ValueError, RecursionError, subprocess.CalledProcessError,
            packs_mcp.McpError, provider.ProviderError) as e:
        print("qargi: lifecycle: %s" % str(e)[:1000], file=sys.stderr)
        return 1


if __name__ == "__main__":
    # modules that import attempts must share this module's Refuse
    sys.modules["attempts"] = sys.modules[__name__]
    sys.exit(main(script=True))

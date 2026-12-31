#!/usr/bin/env python3
"""The program a runtime's command starts: which file runs as argv[0], found by a ladder the lead reads and never executes.

The project's answer models.runtime_exec.local.RUNTIME wins and never falls back to PATH; else PATH in order, through at most two plain launchers.
A refusal is a RuntimeExecError: runtime-program-drift (exit 1) or runtime-program-unresolved (exit 3); the caller prints it."""
import hashlib
import json
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from procenv import clean_path, program_named

LAUNCHER = re.compile(rb'\A#!/bin/(ba)?sh\n((#[^\n]*)?\n)*exec (/[A-Za-z0-9_./+-]+)(( [A-Za-z0-9_.,:=/+@%-]+)*) "\$@"\n*\Z')
LAUNCHER_MAX = 4096
MAX_LAUNCHERS = 2
MAX_FLAGS = 4
FLAG = re.compile(r"-[A-Za-z]\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
POLICY = os.path.join(HERE, "member-sandbox.json")

UNRESOLVED = "runtime-program-unresolved"
DRIFT = "runtime-program-drift"


class RuntimeExecError(Exception):
    """code, exit and the fields of its message"""

    def __init__(self, code, exit_status, **fields):
        self.code, self.exit, self.fields = code, exit_status, fields
        super().__init__(self.message())

    def message(self):
        f = self.fields
        if self.code == UNRESOLVED:
            passed = "; ".join("%s (%s)" % (p, why) for p, why in f.get("passed", ())) or "nothing named %s on PATH" % f["exe"]
            return "no native program for %s of runtime %s; passed over: %s" % (f["exe"], f["runtime"], passed)
        text = "%s is not the file approved for %s (sha256 %s; approved %s by %s at %s)" % (
            f["path"], f["runtime"], f["have"], f["want"], f["by"], f["at"])
        return text + ": " + f["why"] if f.get("why") else text


def native_magic(platform=None):
    """[] when lib/member-sandbox.json names none for the platform."""
    with open(POLICY) as f:
        table = json.load(f).get("native", {})
    return [bytes.fromhex(h) for h in table.get(platform or sys.platform, [])]


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _read_regular(path, limit):
    """None when it is not a regular file. Opened without blocking, so a fifo never stalls the lead."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOCTTY)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        return os.read(fd, limit)
    finally:
        os.close(fd)


def is_native(path, magic):
    if not magic:
        return False
    head = _read_regular(path, max(len(m) for m in magic))
    return head is not None and any(head.startswith(m) for m in magic)


def launcher(path):
    """(target, chain entry), read and never run; None when it is not a plain launcher."""
    data = _read_regular(path, LAUNCHER_MAX + 1)
    if data is None or len(data) > LAUNCHER_MAX:
        return None
    m = LAUNCHER.match(data)
    if not m:
        return None
    # Each extra word starts with exactly one space; its contents may be sensitive, so only the count is kept.
    return m.group(4).decode("ascii"), {"path": path, "sha256": hashlib.sha256(data).hexdigest(),
                                       "discarded_arg_count": m.group(5).count(b" ")}


def argv(record, args):
    return [record["program"], *record["prefix"], *args]


def _pinned_path(p):
    return isinstance(p, str) and os.path.isabs(p) and os.path.normpath(p) == p


def answer_problems(answer):
    """Its shape only: the files are not read."""
    if not isinstance(answer, dict):
        return ["the answer is not an object"]
    problems = []
    if not _pinned_path(answer.get("program")):
        problems.append("program is not an absolute, normal path")
    if not isinstance(answer.get("sha256"), str) or not SHA256.match(answer["sha256"]):
        problems.append("sha256 is not 64 lowercase hex digits")
    for key in ("by", "at"):
        if not isinstance(answer.get(key), str) or not answer[key]:
            problems.append("%s is not a nonempty string" % key)
    if "script" in answer:
        script = answer["script"]
        if not isinstance(script, dict):
            problems.append("script is not an object")
        else:
            if not _pinned_path(script.get("path")):
                problems.append("script.path is not an absolute, normal path")
            if not isinstance(script.get("sha256"), str) or not SHA256.match(script["sha256"]):
                problems.append("script.sha256 is not 64 lowercase hex digits")
            flags = script.get("flags", [])
            if not isinstance(flags, list) or len(flags) > MAX_FLAGS or not all(isinstance(w, str) and FLAG.match(w) for w in flags):
                problems.append("script.flags is not a list of at most %d words of the form -X" % MAX_FLAGS)
    unknown = sorted(set(answer) - {"program", "sha256", "script", "by", "at"})
    if unknown:
        problems.append("unknown keys: %s" % ", ".join(unknown))
    return problems


def _pinned_file(path, want, native, magic):
    """(sha256, "(none)" or "(not read)", why it is not the approved file or "")"""
    try:
        if os.path.realpath(path) != path:
            return "(not read)", "it is not its own real path (%s)" % os.path.realpath(path)
        if _read_regular(path, 0) is None:
            return "(none)", "not a regular file"
        have = sha256_file(path)
    except OSError as e:
        return "(none)", "it cannot be read (%s)" % (e.strerror or e)
    if native and not is_native(path, magic):
        return have, "not a native program"
    if native and not os.access(path, os.X_OK):
        return have, "not executable"
    return have, "" if have == want else "its sha256 differs"


def _from_answer(exe, answer, runtime, magic):
    def drift(path, have, want, why):
        a = answer if isinstance(answer, dict) else {}
        return RuntimeExecError(DRIFT, 1, exe=exe, runtime=runtime, path=path, have=have, want=want,
                                by=a.get("by", "(nobody)"), at=a.get("at", "(never)"), why=why)

    problems = answer_problems(answer)
    if problems:
        program = answer.get("program") if isinstance(answer, dict) else None
        raise drift(program if isinstance(program, str) else "(no program)", "(not read)",
                    answer.get("sha256", "(none)") if isinstance(answer, dict) else "(none)", "; ".join(problems))
    have, why = _pinned_file(answer["program"], answer["sha256"], True, magic)
    if why:
        raise drift(answer["program"], have, answer["sha256"], why)
    prefix = []
    script = answer.get("script")
    if script:
        shave, why = _pinned_file(script["path"], script["sha256"], False, magic)
        if why:
            raise drift(script["path"], shave, script["sha256"], "the script: " + why)
        prefix = list(script.get("flags", [])) + [script["path"]]
    return {"program": answer["program"], "sha256": have, "prefix": prefix, "chain": [], "passed": [], "source": "answer", "notes": []}


def _executable_file(path):
    """Why the lead could not start it, or ""."""
    if not os.path.exists(path):
        return "a link to nothing"
    if not os.path.isfile(path):
        return "not a regular file"
    if not os.access(path, os.X_OK):
        return "not executable"
    return ""


def _follow(real, exe, magic, platform):
    """(program, chain), or (None, why it is passed over)"""
    chain = []
    cur = real
    while True:
        if is_native(cur, magic):
            if not program_named(cur, exe):
                return None, ("it resolves to %s, a program named %s, not %s: a wrapper or a shim, which under the run's home would look for "
                              "the tool there" % (cur, os.path.basename(cur), exe))
            return cur, chain
        hit = launcher(cur)
        if hit is None:
            what = "not a native program" if magic else \
                "not a native program (lib/member-sandbox.json names no native magic for %s)" % (platform or sys.platform)
            if chain:
                return None, "the launcher %s starts %s, %s nor a plain launcher" % (chain[-1]["path"], cur, what)
            return None, "a script that is not a plain launcher, %s: it is not followed" % what
        target, entry = hit
        chain.append(entry)
        if len(chain) > MAX_LAUNCHERS:
            return None, "launchers more than %d deep: %s" % (MAX_LAUNCHERS, " -> ".join(c["path"] for c in chain))
        nxt = os.path.realpath(target)
        if any(c["path"] == nxt for c in chain):
            return None, "a launcher loop: %s -> %s" % (" -> ".join(c["path"] for c in chain), nxt)
        why = _executable_file(nxt)
        if why:
            return None, "the launcher %s starts %s: %s" % (cur, target, why)
        cur = nxt


def resolve(exe, answer=None, *, runtime=None, platform=None):
    """{program, sha256, prefix, chain, passed, source, notes}; raises RuntimeExecError. source is answer, path or launcher."""
    runtime = runtime or exe
    magic = native_magic(platform)
    if answer is not None:
        return _from_answer(exe, answer, runtime, magic)
    passed, seen = [], set()
    for d in clean_path().split(os.pathsep):
        if d in seen:
            continue
        seen.add(d)
        cand = os.path.join(d, exe)
        if not os.path.lexists(cand):
            continue
        real = os.path.realpath(cand)
        why = _executable_file(real)
        if not why and not program_named(real, exe):
            why = ("it resolves to %s, a program named %s, not %s: a wrapper or a shim, which under the run's home would look for "
                   "the tool there" % (real, os.path.basename(real), exe))
        if why:
            passed.append((cand, why))
            continue
        try:
            program, chain = _follow(real, exe, magic, platform)
        except OSError as e:
            program, chain = None, "it cannot be read (%s)" % (e.strerror or e)
        if program is None:
            passed.append((cand, chain))
            continue
        notes = ["launcher %s: arguments not carried: %d" % (c["path"], c["discarded_arg_count"])
                 for c in chain if c["discarded_arg_count"]]
        return {"program": program, "sha256": sha256_file(program), "prefix": [], "chain": chain, "passed": passed,
                "source": "launcher" if chain else "path", "notes": notes}
    raise RuntimeExecError(UNRESOLVED, 3, exe=exe, runtime=runtime, passed=passed)

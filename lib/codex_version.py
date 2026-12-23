"""The offline client version reading shared with the live qualification harness.

The client is the first program PATH names (procenv.resolve_on_path), as before; when that entry is a native program or a plain launcher of
one, the PATH ladder of lib/runtime_exec.py (no project answer is plumbed here) gives its launch record, so the probe hashes and runs the
native program the launcher starts, not the launcher. The ladder never reaches past that entry: a client that is a script (a stub first on
PATH, as the test fixtures are) is probed itself, and a client further down PATH is never started in its place. A failed or unavailable
probe supplies no evidence of a mismatch, and this warning is never a gate."""
import subprocess

from procenv import query_version as query, resolve_on_path
import runtime_exec


def launch(command):
    """The launch record of the client: the ladder's when the entry it starts from is the first program PATH names, else one of that
    program itself; None when PATH names none."""
    real, passed = resolve_on_path(command)
    if not real:
        return None
    try:
        rec = runtime_exec.resolve(command)
    except (runtime_exec.RuntimeExecError, OSError):
        rec = None
    if rec and (rec["chain"][0]["path"] if rec["chain"] else rec["program"]) == real:
        return rec
    try:
        digest = runtime_exec.sha256_file(real)
    except OSError:
        return None
    return {"program": real, "sha256": digest, "prefix": [], "chain": [], "passed": passed, "source": "path", "notes": []}


def resolve(command):
    rec = launch(command)
    return rec["program"] if rec else None


def version(line):
    words = line.split()
    return words[1] if len(words) >= 2 else line


def installed(command, args):
    """A failed or unavailable probe supplies no evidence of a mismatch."""
    rec = launch(command)
    if not rec:
        return None
    try:
        code, line = query(rec["program"], [*rec["prefix"], *args], timeout=5)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    return (rec["program"], version(line)) if code == 0 else None

"""The offline client version reading shared with the live qualification harness. A failed probe is no evidence of a mismatch, and never a gate."""
import subprocess

from procenv import query_version as query, resolve_on_path
import runtime_exec


def launch(command):
    """The native program behind a launcher, but never past the first entry PATH names: a client further down PATH must not be started in its place."""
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
    rec = launch(command)
    if not rec:
        return None
    try:
        code, line = query(rec["program"], [*rec["prefix"], *args], timeout=5)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    return (rec["program"], version(line)) if code == 0 else None

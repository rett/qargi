"""The offline client version reading shared with the live qualification harness."""
import subprocess

from procenv import query_version as query, resolve_on_path


def resolve(command):
    return resolve_on_path(command)[0]


def version(line):
    words = line.split()
    return words[1] if len(words) >= 2 else line


def installed(command, args):
    """A failed or unavailable probe supplies no evidence of a mismatch."""
    exe = resolve(command)
    if not exe:
        return None
    try:
        code, line = query(exe, args, timeout=5)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    return (exe, version(line)) if code == 0 else None

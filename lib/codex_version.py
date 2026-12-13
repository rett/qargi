"""The offline client version reading shared with the live qualification harness."""
import os
import shutil
import subprocess


def resolve(command):
    found = shutil.which(command)
    return os.path.realpath(found) if found else None


def query(exe, args, timeout=60):
    """Return the exit status and the first nonblank line, as recorded in client.json."""
    p = subprocess.run([exe, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    return p.returncode, next((line.strip() for line in p.stdout.splitlines() if line.strip()), "")


def version(line):
    words = line.split()
    return words[1] if len(words) == 2 else line


def installed(command, args):
    """A failed or unavailable probe supplies no evidence of a mismatch."""
    exe = resolve(command)
    if not exe:
        return None
    try:
        code, line = query(exe, args, timeout=5)
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return None
    return version(line) if code == 0 else None

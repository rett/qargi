"""Imported by every Python test before any code of qargi: makes it independent of the caller's environment, as tests/hermetic.sh does."""
import atexit
import glob
import json
import os
import platform
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

# A local run passes over a script on PATH (a plain launcher it follows) and goes on down PATH, so the stop of a client must be a native program.
STOP_CLIENTS = ("ant", "claude", "codex", "gemini", "grok")
STOP_MESSAGE = "hermetic test: the real %s is not available; put a fake first on PATH (a native stop of tests/hermetic.py)\n"
STOP_EXIT = 127
_RUNTIME_WORD = re.compile(r"[a-z][a-z0-9-]{0,40}\Z")


def stop_names(src=None):
    """The names that get a native stop: STOP_CLIENTS, and the runtime name (provider) and plain command word (dispatch.argv[0]) of each
    runtime of lib/providers/*.json of the checkout src (this file's)."""
    src = src or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    names = set(STOP_CLIENTS)
    for path in glob.glob(os.path.join(src, "lib", "providers", "*.json")):
        try:
            with open(path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        argv = (d.get("dispatch") or {}).get("argv") if isinstance(d, dict) else None
        for w in (d.get("provider") if isinstance(d, dict) else None, argv[0] if isinstance(argv, list) and argv else None):
            if isinstance(w, str) and _RUNTIME_WORD.match(w):
                names.add(w)
    return sorted(names)


def _stop_x86_64(name):
    """A static x86_64 Linux program: write(2, message), exit(STOP_EXIT)."""
    base, head = 0x400000, 64 + 56
    msg = (STOP_MESSAGE % name).encode()
    code_len = 34
    code = (b"\xb8\x01\x00\x00\x00" + b"\xbf\x02\x00\x00\x00"                        # mov eax, 1 (write); mov edi, 2
            + b"\xbe" + struct.pack("<I", base + head + code_len)                     # mov esi, the message
            + b"\xba" + struct.pack("<I", len(msg)) + b"\x0f\x05"                     # mov edx, its length; syscall
            + b"\xb8\x3c\x00\x00\x00" + b"\xbf" + struct.pack("<I", STOP_EXIT)        # mov eax, 60 (exit); mov edi, STOP_EXIT
            + b"\x0f\x05")                                                             # syscall
    assert len(code) == code_len
    size = head + code_len + len(msg)
    ehdr = struct.pack("<16sHHIQQQIHHHHHH", b"\x7fELF\x02\x01\x01", 2, 62, 1, base + head, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    phdr = struct.pack("<IIQQQQQQ", 1, 5, 0, base, base, size, size, 0x1000)
    return ehdr + phdr + code + msg


def native_stop(directory, names=None):
    os.makedirs(directory, exist_ok=True)
    false = None
    for name in names or stop_names():
        dest = os.path.join(directory, name)
        if sys.platform.startswith("linux") and platform.machine() == "x86_64":
            with open(dest, "wb") as f:
                f.write(_stop_x86_64(name))
        else:
            false = false or os.path.realpath(shutil.which("false") or "/bin/false")
            shutil.copyfile(false, dest)
        os.chmod(dest, 0o755)
    return directory


def hide_tool(directory, path, names=("qargi",)):
    """PATH without the programs NAMES: an absolute directory holding one is replaced by one below DIRECTORY that lacks them.
    No failing decoy instead: a lookup would still find it."""
    out = []
    for i, d in enumerate(path.split(os.pathsep)):
        if os.path.isabs(d) and any(os.path.lexists(os.path.join(d, n)) for n in names):
            links = os.path.join(directory, str(i))
            os.makedirs(links)
            for name in os.listdir(d):
                if name not in names:
                    os.symlink(os.path.join(d, name), os.path.join(links, name))
            d = links
        out.append(d)
    return os.pathsep.join(out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["hide"] and len(sys.argv) > 3:
        print(hide_tool(sys.argv[2], os.environ.get("PATH", ""), tuple(sys.argv[3:])))
        raise SystemExit(0)
    if sys.argv[1:2] != ["stop"] or len(sys.argv) != 4:
        raise SystemExit("usage: hermetic.py stop DIR LINKS")
    native_stop(sys.argv[2])
    print(hide_tool(sys.argv[3], os.environ.get("PATH", "")))
    raise SystemExit(0)

_pyc = os.environ.get("QARGI_TEST_PYC", "")
for _k in [k for k in os.environ if k.startswith(("ANTHROPIC_", "QARGI_", "PR_TEST_"))]:
    del os.environ[_k]
# with the session's own configuration directory the guard would read its real settings
for _k in ("CLAUDECODE", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_MANAGED_SETTINGS_PATH", "CLAUDE_CODE_SAFE_MODE", "CLAUDE_CODE_SIMPLE", "CLAUDE_CODE_SHELL", "CLAUDE_ENV_FILE", "CLAUDE_CODE_SHELL_PREFIX",
           "DIE_BEFORE", "DIE_AFTER", "DIE_ARM", "DIE_FLAG", "LOSE_PUSH", "TIP_OUTAGE", "XDG_CACHE_HOME"):
    os.environ.pop(_k, None)
# out of the environment, so that nothing the test starts writes to the step's skip report
_skips = os.environ.pop("SUITE_SKIPS", "")
if _skips:
    import unittest

    def _reported(add_skip, path):
        def addSkip(self, test, reason):
            with open(path, "a", encoding="utf-8", errors="backslashreplace") as f:
                f.write("%s\t%s\n" % (" ".join(test.id().split()), " ".join(str(reason).split())))
            return add_skip(self, test, reason)
        return addSkip
    unittest.TestResult.addSkip = _reported(unittest.TestResult.addSkip, _skips)
# tempfile would fall back to /tmp when TMPDIR is gone, so the test does not run
if os.environ.get("TMPDIR") and not (os.path.isdir(os.environ["TMPDIR"]) and os.access(os.environ["TMPDIR"], os.W_OK)):
    raise SystemExit("hermetic test: TMPDIR=%s is not a writable directory: the test does not run" % os.environ["TMPDIR"])
ROOT =tempfile.mkdtemp(prefix="hermetic.")
atexit.register(shutil.rmtree, ROOT, True)
for _d in ("home", "bin", "tmp"):
    os.makedirs(os.path.join(ROOT, _d))
native_stop(os.path.join(ROOT, "stop"))
PYC = _pyc if _pyc and os.path.isfile(os.path.join(_pyc, "roots")) and os.stat(_pyc).st_uid == os.geteuid() and not any(os.access(d, os.W_OK) for d in (_pyc, os.path.join(_pyc, "lib"))) else ""


def link_bytecode(tool):
    if not PYC:
        return
    at = ROOT + "/pyc" + os.path.realpath(tool)
    for d in ("bin", "tests"):  # for a path spelled bin/../lib
        os.makedirs(os.path.join(at, d), exist_ok=True)
    if not os.path.lexists(os.path.join(at, "lib")):
        os.symlink(os.path.join(PYC, "lib"), os.path.join(at, "lib"))


if PYC:
    with open(os.path.join(PYC, "roots")) as _f:
        for _d in _f.read().splitlines():
            os.makedirs(os.path.dirname(ROOT + "/pyc" + _d), exist_ok=True)
            os.symlink(PYC + "/std" + _d, ROOT + "/pyc" + _d)
    os.symlink(PYC + "/py", ROOT + "/py")
    link_bytecode(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# -B because `python3 -I` ignores PYTHONDONTWRITEBYTECODE
_py = shutil.which("python3")
if _py:
    with open(os.path.join(ROOT, "bin", "python3"), "w") as _f:
        if PYC:
            _f.write("#!/bin/sh\ncase \"$*\" in *compileall*) exec '%s' -B \"$@\";; */lib/prepared_request.py*|*/lib/local_run.py*) exec '%s/py/bin/python3' -B \"$@\";; esac\nexec '%s' -B -X pycache_prefix='%s/pyc' \"$@\"\n" % (_py, ROOT, _py, ROOT))
        else:
            _f.write("#!/bin/sh\nexec '%s' -B \"$@\"\n" % _py)
    os.chmod(os.path.join(ROOT, "bin", "python3"), 0o755)
os.environ.update(HOME=os.path.join(ROOT, "home"), QARGI_CONF=os.path.join(ROOT, "conf"), QARGI_STATE=os.path.join(ROOT, "state"),
                  XDG_CONFIG_HOME=os.path.join(ROOT, "home", ".config"), XDG_STATE_HOME=os.path.join(ROOT, "home", ".local", "state"),
                  PATH=os.pathsep.join((os.path.join(ROOT, "bin"), os.path.join(ROOT, "stop"), hide_tool(os.path.join(ROOT, "path"), os.environ.get("PATH", "")))))
# tempfile has cached the caller's directory by now
os.environ["TMPDIR"] = tempfile.tempdir = os.path.join(ROOT, "tmp")
for _k in ("LC_ALL", "LANGUAGE", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "SSH_AUTH_SOCK", "SSH_ASKPASS", "PYTHONPATH", "PYTHONSTARTUP"):
    os.environ.pop(_k, None)
os.environ.update(LANG="C.UTF-8" if any(l.lower().replace("-", "") == "c.utf8" for l in subprocess.run(
                      ["locale", "-a"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True).stdout.split()) else "C",
                  TZ="UTC", NO_COLOR="1", COLUMNS="80", TERM="dumb", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
                  GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                  GIT_CONFIG_COUNT="2", GIT_CONFIG_KEY_0="init.defaultBranch", GIT_CONFIG_VALUE_0="master",
                  GIT_CONFIG_KEY_1="maintenance.auto", GIT_CONFIG_VALUE_1="false")
os.umask(0o022)
sys.dont_write_bytecode = True

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hermetic.sh")) as _f:
    TOOL_DIRS = tuple(re.search(r'^TOOL_DIRS="([^"]*)"', _f.read(), re.M).group(1).split())


def copy_tool(dest):
    src = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(dest, exist_ok=True)
    link_bytecode(dest)
    for name in TOOL_DIRS:
        at = os.path.join(src, name)
        if os.path.isdir(at):
            shutil.copytree(at, os.path.join(dest, name), symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        elif os.path.exists(at):
            shutil.copy2(at, os.path.join(dest, name))
    return dest


def managed_settings_below(tool, base):
    path = os.path.join(tool, "lib", "providers", "claude-code.json")
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    for source in doc["barrier"]["hook_settings"]["sources"]["managed"]:
        for key in ("path", "dir"):
            if source.get(key, "").startswith("/"):
                source[key] = base + source[key]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f)


# Wait for a blocked writer by /proc/locks, not a fixed sleep: a blocked process is a line "N: ->" with the lock file's device and inode.
def lock_table_waiters(lines, st_dev, st_ino):
    """The inode alone counts only when no line has the exact device and one side is anonymous (major 0): btrfs and overlays report
    one device to stat and another to /proc/locks. A process counts once, since a table read in parts can repeat it."""
    exact, exact_n, loose_n, seen = False, 0, 0, set()
    for line in lines:
        parts = line.split()
        for i, part in enumerate(parts[2:], 2):
            q = part.split(":")
            if len(q) != 3 or not q[2].isdigit() or int(q[2]) != st_ino:
                continue
            try:
                dev = os.makedev(int(q[0], 16), int(q[1], 16))
            except ValueError:
                continue
            kind = "exact" if dev == st_dev else "loose" if os.major(dev) == 0 or os.major(st_dev) == 0 else None
            exact = exact or kind == "exact"
            if kind and parts[1] == "->" and (kind, parts[i - 1]) not in seen:
                if parts[i - 1] not in ("0", "-1"):
                    seen.add((kind, parts[i - 1]))
                exact_n += kind == "exact"
                loose_n += kind == "loose"
            break
    return exact_n if exact else loose_n


def lock_waiters(path):
    st = os.stat(path)
    with open("/proc/locks") as f:
        return lock_table_waiters(f, st.st_dev, st.st_ino)


def wait_lock_waiters(path, n, procs=(), timeout=60):
    """True when at least n processes are blocked on the lock; False at once when one of procs ends, or after timeout."""
    end = time.monotonic() + timeout
    while True:
        if lock_waiters(path) >= n:
            return True
        if any(p.poll() is not None for p in procs) or time.monotonic() >= end:
            return False
        time.sleep(0.05)


def other_group():
    try:
        with open("/proc/sys/kernel/overflowgid") as f:
            none = int(f.read())
    except (OSError, ValueError):
        none = 65534
    return next((g for g in os.getgroups() if g not in (os.getgid(), none)), None)

#!/usr/bin/env python3
"""Where qargi keeps its per-user data: the one place the Python scripts ask. lib/lib.sh does the same for the shell scripts; keep the two in step.

QARGI_CONF and QARGI_STATE win, then QARGI_HOME, else ~/.qargi. With none of them set, a checkout other than the installed tool root (install.json) is a dev run and keeps
its data in <tool root>/.qargi. Importing this module never creates anything."""
import json, os, pwd


def tool_root():
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def explicit():
    return any(os.environ.get(k) for k in ("QARGI_CONF", "QARGI_STATE", "QARGI_HOME"))


def live_root():
    return os.environ.get("QARGI_HOME") or os.path.join(os.path.expanduser("~"), ".qargi")


def live_conf():
    return os.environ.get("QARGI_CONF") or os.path.join(live_root(), "config")


def elsewhere(root):
    """One text for each variable that moves the data. The owner's rules, runs and audit log of the live place are not read then, so a verb that would go
    without the owner's words asks."""
    out = []
    for name, sub in (("QARGI_CONF", "config"), ("QARGI_STATE", "state")):
        live, given = os.path.join(live_root(), sub), os.environ.get(name)
        if given and os.path.realpath(given) != os.path.realpath(live):
            out.append("%s is %s, and the installed tool keeps it in %s" % (name, given, live))
    return out + _own_home(root)


def _own_home(root):
    """QARGI_HOME and HOME move the live place itself, away from the record in the home of the passwd entry."""
    try:
        own = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".qargi")
    except KeyError:
        return []
    if os.path.realpath(own) == os.path.realpath(live_root()):
        return []
    try:
        with open(os.path.join(own, "config", "install.json"), encoding="utf-8") as f:
            tool = json.load(f)["tool_root"]
        if os.path.realpath(tool) != os.path.realpath(root):
            return []
    except (FileNotFoundError, NotADirectoryError):
        return []
    except (OSError, ValueError, KeyError, TypeError):
        return ["%s has a record of an installed tool that cannot be read, and QARGI_HOME or HOME names %s" % (own, live_root())]
    return ["QARGI_HOME or HOME names %s, and this tool is installed for %s too" % (live_root(), own)]


_RECORDED = {}                # install.json path -> (what stat says of it, the tool_root it holds)


def installed_tool_root():
    """None without a readable record. The guard asks dozens of times in one call: the file is read again only when its stat changed."""
    path = os.path.join(live_conf(), "install.json")
    try:
        st = os.stat(path)
        sig = (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        hit = _RECORDED.get(path)
        if hit is None or hit[0] != sig:
            with open(path) as f:
                t = json.load(f).get("tool_root")
            hit = _RECORDED[path] = (sig, t)
        t = hit[1]
    except (OSError, ValueError, AttributeError):
        return None
    return os.path.realpath(t) if isinstance(t, str) and t else None


def dev_run():
    if explicit():
        return False
    rec = installed_tool_root()
    return rec is not None and rec != tool_root()


def root():
    if os.environ.get("QARGI_HOME"):
        return os.environ["QARGI_HOME"]
    return os.path.join(tool_root(), ".qargi") if dev_run() else live_root()


def conf():
    return os.environ.get("QARGI_CONF") or os.path.join(root(), "config")


def state():
    return os.environ.get("QARGI_STATE") or os.path.join(root(), "state")


def banner():
    if not dev_run():
        return ""
    return "dev run from %s; data in %s (QARGI_HOME=~/.qargi uses live data)" % (tool_root(), os.path.join(tool_root(), ".qargi"))

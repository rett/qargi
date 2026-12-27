#!/usr/bin/env python3
"""Where qargi keeps its per-user data: the one place the Python scripts ask. lib/lib.sh does the same for the shell
scripts (DA_CONF, DA_STATE); keep the two in step.

  configuration   QARGI_CONF, else <root>/config      (instances, projects, packs, credentials)
  state           QARGI_STATE, else <root>/state      (sessions, audit.log, runs, backups)
  root            QARGI_HOME, else <tool root>/.qargi in a dev run (below), else ~/.qargi

QARGI_CONF and QARGI_STATE win (tests use them); QARGI_HOME replaces the root. XDG_CONFIG_HOME and XDG_STATE_HOME are
not used for qargi's own data (the ant CLI keeps its login under the former).

Installed and dev runs: `install.sh --user` records the tool root it installed in <live config>/install.json. A checkout
whose real path differs from that record, run without QARGI_HOME, QARGI_CONF or QARGI_STATE, is a dev run: it keeps its
data in <tool root>/.qargi (git-ignored), so a branch checkout never touches live data. With no record, or the same
tool root, the run is the installed one and uses ~/.qargi. The "live" locations (live_root, live_conf) are the ones an
installed run uses; the record is read from there.
Importing this module never creates anything. In a dev run banner() is the line the dispatcher's preamble (lib/help.py
preamble) prints to stderr before every command except help, version, __complete, __guard and the run-event hooks."""
import json, os, pwd


def tool_root():
    return os.path.dirname(os.path.dirname(os.path.realpath(__file__)))


def explicit():
    """True when the person named a location, so there is no default to choose between."""
    return any(os.environ.get(k) for k in ("QARGI_CONF", "QARGI_STATE", "QARGI_HOME"))


def live_root():
    return os.environ.get("QARGI_HOME") or os.path.join(os.path.expanduser("~"), ".qargi")


def live_conf():
    return os.environ.get("QARGI_CONF") or os.path.join(live_root(), "config")


def elsewhere(root):
    """What makes this call keep its data away from the live place of the tool at ROOT, one text each: QARGI_CONF, QARGI_STATE, QARGI_HOME or HOME. The owner's
    rules, the runs and the audit log of the live place are not read then, so a verb that would go without the owner's words asks (upgrade_auto.py, finish_auto.py)."""
    out = []
    for name, sub in (("QARGI_CONF", "config"), ("QARGI_STATE", "state")):
        live, given = os.path.join(live_root(), sub), os.environ.get(name)
        if given and os.path.realpath(given) != os.path.realpath(live):
            out.append("%s is %s, and the installed tool keeps it in %s" % (name, given, live))
    return out + _own_home(root)


def _own_home(root):
    """QARGI_HOME and HOME move the live place itself. The home of the user's passwd entry has a record of this tool too: its suites, runs, rules and audit log are not read."""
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


_RECORDED = {}                # install.json path -> (what stat says of it, the tool_root it holds): the record is read once while it is unchanged


def installed_tool_root():
    """The tool root install.sh recorded, or None (no record, or one that cannot be read). The guard asks dozens of times in one call (every
    path it classifies asks for the protected roots): the file is read again only when it changed (its inode, size and times), so a record
    that is rewritten, replaced or removed is seen at once, and a configuration directory that moves (QARGI_CONF, QARGI_HOME, HOME) is another file."""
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

#!/usr/bin/env python3
"""Whether `qargi upgrade` needs the owner's words (lib/upgrade.sh; docs/install-and-upgrade/README.md). Reads only, and runs nothing of the target.

  upgrade_auto.py ROOT FROM TO BRANCH branch|tag TARGET    ROOT: the installed checkout, on BRANCH ('' on none) at the commit FROM; TO: the fetched commit of TARGET

It prints `signed<TAB>any|required` (the owner's rule upgrade_signed), `why` and `repair` (when the rules are not understood: what, and the way out), `new` (the
verbs that only the target has and that run without words), one line `ID<TAB>REASON` for each condition that fails (CHECKS) and `end`. A condition that cannot be told
fails. An output without `end` is a check that did not run: the caller then takes the strict side of both. The condition `tool`, that the installed checkout is the
one that judges, is the caller's own (lib/upgrade.sh): a changed copy of this file could not be asked for it.

The runs, the suites and the rules are read where the installed tool keeps its data (paths.live_root), whatever QARGI_STATE and QARGI_CONF say. A member that works
inside the lead's own session leaves no process and no attempt there, so it is not seen."""
import json
import os
import pwd
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import approvals  # noqa: E402
import paths  # noqa: E402

CHECKS = ("data", "forward", "followed", "suite", "member", "table", "rule")
SHOWN = 5       # the most runs, and differences of the table, that one reason names


def some(items):
    return "; ".join(items[:SHOWN]) + ("; and %d more" % (len(items) - SHOWN) if len(items) > SHOWN else "")


class Call:
    def __init__(self, root, old, new, branch, kind, target):
        self.root, self.old, self.new, self.branch, self.kind, self.target = root, old, new, branch, kind, target
        self.elsewhere = []
        for name, sub in (("QARGI_CONF", "config"), ("QARGI_STATE", "state")):
            live, given = os.path.join(paths.live_root(), sub), os.environ.get(name)
            if given and os.path.realpath(given) != os.path.realpath(live):
                self.elsewhere.append("%s is %s, and the installed tool keeps it in %s" % (name, given, live))
            os.environ[name] = os.path.realpath(live)
        self.elsewhere += self.own_home()
        self.state = os.environ["QARGI_STATE"]
        r = subprocess.run(["git", "rev-parse", "--local-env-vars"], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True)
        for name in r.stdout.split():                                # GIT_DIR and the like win over -C
            os.environ.pop(name, None)

    def git(self, *args):
        r = subprocess.run(["git", "--no-replace-objects", "-c", "safe.directory=" + self.root, "-C", self.root, *args], stdin=subprocess.DEVNULL, capture_output=True)
        return r.returncode, r.stdout

    def own_home(self):
        """QARGI_HOME and HOME move the live place itself. The home of the user's passwd entry has a record of this tool too: its suites, runs, rules and audit log are not read."""
        try:
            own = os.path.join(pwd.getpwuid(os.getuid()).pw_dir, ".qargi")
        except KeyError:
            return []
        if os.path.realpath(own) == os.path.realpath(paths.live_root()):
            return []
        try:
            with open(os.path.join(own, "config", "install.json"), encoding="utf-8") as f:
                tool = json.load(f)["tool_root"]
            if os.path.realpath(tool) != os.path.realpath(self.root):
                return []
        except (FileNotFoundError, NotADirectoryError):
            return []
        except (OSError, ValueError, KeyError, TypeError):
            return ["%s has a record of an installed tool that cannot be read, and QARGI_HOME or HOME names %s" % (own, paths.live_root())]
        return ["QARGI_HOME or HOME names %s, and this tool is installed for %s too" % (paths.live_root(), own)]

    def data(self):
        return some(self.elsewhere) or None

    def forward(self):
        rc, _ = self.git("merge-base", "--is-ancestor", self.old, self.new)
        return None if rc == 0 else "the target does not contain the installed commit" if rc == 1 else "whether the target contains the installed commit cannot be told"

    def followed(self):
        """The install record names no branch, so what the install follows is the branch that is checked out, when it tracks the branch of its name on origin."""
        if self.kind == "tag":
            version = self.git("cat-file", "blob", self.new + ":VERSION")[1].decode("utf-8", "replace").strip()
            if not re.match(r"\d+\.\d+\.\d+", version) or self.target not in (version, "v" + version):
                return "the tag is no release tag: its name is not the version of its commit"
            now = self.git("rev-parse", "refs/tags/" + self.target)[1].decode("utf-8", "replace").strip()
            seen = os.path.join(self.state, "upgrade-replaced-tags")   # TAG ID, what a tag was here before a fetch (lib/upgrade.sh)
            try:
                with open(seen, encoding="utf-8", errors="replace") as f:
                    was = [w[1:] for w in map(str.split, f) if w and w[0] == self.target and w[1:] != [now]]
            except FileNotFoundError:
                return None
            except OSError as e:
                return "whether origin replaced this tag cannot be told: %s cannot be read (%s)" % (seen, type(e).__name__)
            if any(len(w) != 1 or not re.fullmatch(r"[0-9a-f]{40,64}", w[0]) for w in was):
                return "whether origin replaced this tag cannot be told: %s has a line for it that is not understood" % seen
            return "origin replaced this tag after it was fetched here: it was %s (%s)" % (was[-1][0][:12], seen) if was else None
        if not self.branch:
            return "the installed checkout is on no branch, so which one it follows cannot be told"
        if self.branch != self.target:
            return "the install follows another branch (%s)" % self.branch
        up = self.git("for-each-ref", "--format=%(upstream)", "refs/heads/" + self.branch)[1].decode("utf-8", "replace").split()
        return None if up == ["refs/remotes/origin/" + self.branch] else "the installed branch tracks no branch of its name on origin, so what the install follows cannot be told"

    def suite(self):
        import suite_queue
        doc = suite_queue.status_data(self.state)
        if doc["state"] == "free" and not doc["waiting"]:
            return None
        if doc["state"] == "unknown":
            return "whether a whole-suite run is in flight on this machine cannot be told"
        who = [" ".join(str(r[k]) for k in ("project", "verb", "name") if r[k]) for r in [doc["holder"]] + doc["waiting"] if r]
        return "a whole-suite run is in flight on this machine (%s)" % (some(who) or "its holder is not recorded")

    def member(self):
        import lead_usage
        import legacy_runs
        rows = {r["run"]: r for r in lead_usage.registry(self.state)}
        marks, found = legacy_runs.member_marks(), []
        for run, row in rows.items():
            if row.get("cleaned"):
                continue
            try:
                why = "a process of it is alive" if {run, os.path.realpath(run)} & marks else self.attempt(run, row)
            except Exception:  # noqa: BLE001  a run that cannot be read could be running
                why = "whether it runs cannot be told"
            if why:
                found.append("%s: %s" % (run, why))
        known = {p for run in rows for p in (run, os.path.realpath(run))}
        found += ["%s: a process names it, and it is no run of this registry" % m for m in sorted(legacy_runs.member_marks(os.path.expanduser("~")) - known)]      # started with another QARGI_STATE, under this home
        return "a member runs on this machine (%s)" % some(found) if found else None

    def attempt(self, run, row):
        """Why the last attempt of RUN counts as running, or None: none was started (prepared only), it ended, or its runner and its member are proven gone."""
        import attempts as A
        if "lifecycle" not in row:                                   # prepared before the lead kept a record of its own: the run's
            import local_list
            word = local_list.state_of(run)[0]
            return None if word in ("prepared", "ended") else "its runner is alive" if word != "unknown" else "whether it runs cannot be told"
        fd = None
        try:
            fd = A.directory(os.path.join(self.state, "attempts", os.path.basename(run)))
            d = A.decode(A.read_at(fd, "state.json", A.MAX_RECORD, 0o600))["attempts"][-1]["dispatch"]
        except FileNotFoundError:
            return None
        finally:
            if fd is not None:
                os.close(fd)
        if d is None or d["ended"] is not None:
            return None
        now = A.process(d["runner"]["pid"])
        if now and now["token"] == d["runner"]["token"]:
            return "its runner is alive"
        if d["member"] is None:
            return "its attempt has started and has no end"
        now = A.process(d["member"]["pid"])
        return "its member is alive" if (now is None or now["token"] == d["member"]["token"]) and A.group_alive(d["member"]["pid"]) else None

    def table(self):
        old, new = (approvals.parse(self.git("cat-file", "blob", c + ":lib/approvals.json")[1]) for c in (self.old, self.new))
        if old is None or new is None:
            return "the class table (lib/approvals.json) of the %s is missing, cannot be read or has a form this version does not know" % ("installed commit" if old is None else "target")
        import prefs
        less = approvals.looser(old, new) + prefs.built_in_looser(*(self.git("cat-file", "blob", c + ":lib/preferences.json")[1] for c in (self.old, self.new)))
        return "the target asks less, or it cannot be told: %s" % some(less) if less else None

    def added(self):
        old, new = (approvals.parse(self.git("cat-file", "blob", c + ":lib/approvals.json")[1]) for c in (self.old, self.new))
        return some(approvals.added(old, new)) if old and new else ""

    def rule(self):
        import prefs
        values = prefs.effective()["values"]            # the person's: the tool is one for every project, so the rules of a project do not count
        why = "; ".join("the owner's rule %s is %s (%s)" % ((k,) + values[k][:2]) for k, free in (("upgrade", "auto"), ("autonomy", "act")) if values[k][0] != free)
        broken = prefs.repair() if why else None
        return why + ("; not understood: %s; the way out: %s" % broken if broken else "") or None


def signed():
    """The rule upgrade_signed, and why it reads so with the way out when the rules are not understood."""
    try:
        import prefs
        if prefs.effective()["values"]["upgrade_signed"][0] == "any":
            return "any", "", ""
        own = (prefs.load(prefs.file_of())[0] or prefs.empty())["values"].get("upgrade_signed", {}).get("value")
        return ("required",) + (("", "") if own == "required" else prefs.repair() or ("", ""))
    except Exception as e:  # noqa: BLE001  a rule that cannot be read is the strict one
        return "required", "the rules cannot be read (%s)" % type(e).__name__, "qargi prefs show"


def line(name, text):
    print("%s\t%s" % (name, "".join(c if " " <= c <= "~" else "?" for c in text)))


def main(argv):
    if len(argv) != 6 or argv[4] not in ("branch", "tag"):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    call = Call(*argv)
    for name, text in zip(("signed", "why", "repair"), signed()):
        line(name, text)
    try:
        line("new", call.added())
    except Exception as e:  # noqa: BLE001  a reminder only
        line("new", "they cannot be told (%s)" % type(e).__name__)
    for check in CHECKS:
        try:
            why = getattr(call, check)()
        except Exception as e:  # noqa: BLE001  what cannot be told asks
            why = "this condition cannot be checked (%s)" % type(e).__name__
        if why:
            line(check, why)
    print("end")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

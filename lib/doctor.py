#!/usr/bin/env python3
"""qargi doctor: a read-only check of the host (qargi help doctor has every row). A check that cannot be made is `unknown`, never an error or a
warning; `expected` is an accepted limit of the host; `fail` is a host on which a check qargi requires cannot pass, exit 1 whatever the options.
--managed runs only the forbidden list of a managed lead (lib/paths_doc.py forbidden()): an id whose places cannot be resolved fails, since a
check of nothing shows nothing; it never opens a credential file and never prints a value of git's configuration, and it makes no setup file."""
import contextlib, errno, fnmatch, glob, io, json, os, pwd, re, shutil, socket, stat, struct, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paths as PA

LOW_FREE_PCT = 10  # a /dev/shm with less free than this warns (QARGI_DOCTOR_MIN_FREE, in percent, moves it)
ORPHAN_DAYS = 2  # the default of `qargi local clean --orphans`
PROBE_SECS = 20
LIST_SECS = 120  # for a verb of qargi that reads the stored projects: one agent list renders every member
STORED_JOBS = 4  # the most of those verbs that run at once
PROBLEMS_SHOWN = 10
PROJECT_NAME = re.compile(r"[a-z][a-z0-9]{0,23}")   # lib/lib.sh valid_project
MEMBER_NAME = re.compile(r"(?=.{1,40}\Z)[a-z0-9]+(-[a-z0-9]+)*")            # lib/agent.sh valid_name
INSTANCE_NAME = re.compile(r"[a-z][a-z0-9]{0,23}-[a-z][a-z0-9-]{0,40}")     # PROJECT-ROLE
USAGE = "usage: qargi doctor [PROJECT | --project PROJECT] [--json] [--strict] [--managed] | qargi doctor --stored [--json] [--strict]"


def clean(v, n=300):
    """Control characters become ?, the length is cut."""
    s = "".join(c if c.isprintable() else "?" for c in str(v).strip())
    return s if len(s) <= n else s[:n - 1] + "…"


def plain(v, n=300):
    """For a stored answer, a member or an instance: anything but printable ASCII becomes ?, the length is cut."""
    s = "".join(c if " " <= c <= "~" else "?" for c in str(v).strip())
    return s if len(s) <= n else s[:n - 3] + "..."


def check(name, status, detail, fix=()):
    return {"name": name, "status": status, "detail": detail, "fix": list(fix)}


def run(argv, stdin=None, cwd=None, env=None, secs=PROBE_SECS, drop=None):
    """(None, '', reason) when the program is not there or does not answer. A byte that is no UTF-8 stays as a lone surrogate, never a traceback;
    clean() shows it as ?."""
    try:
        kept = {k: v for k, v in os.environ.items() if not (drop and k.startswith(drop))}
        r = subprocess.run(argv, input=stdin, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape", timeout=secs, cwd=cwd,
                           env=dict(kept, **(env or {})), stdin=None if stdin is not None else subprocess.DEVNULL)
    except FileNotFoundError:
        return None, "", "%s not found" % argv[0]
    except PermissionError:
        return None, "", "%s cannot be run" % argv[0]
    except subprocess.TimeoutExpired:
        return None, "", "%s did not answer within %d seconds" % (os.path.basename(argv[0]), secs)
    except OSError as e:
        return None, "", "%s: %s" % (argv[0], e.strerror or e.__class__.__name__)
    return r.returncode, r.stdout, r.stderr


def first_line(text):
    for line in str(text).splitlines():
        if line.strip():
            return clean(line)
    return ""


def user_name():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return os.environ.get("USER") or str(os.getuid())


def check_remove_ipc():
    name = "remove-ipc"
    busctl = os.environ.get("QARGI_BUSCTL") or "busctl"
    loginctl = os.environ.get("QARGI_LOGINCTL") or "loginctl"
    rc, out, err = run([busctl, "get-property", "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "RemoveIPC"])
    if rc is None:
        return check(name, "unknown", "cannot ask logind: %s (no systemd, or QARGI_BUSCTL names a program that is not there)" % clean(err))
    if rc != 0:
        return check(name, "unknown", "logind did not answer: %s" % (first_line(err) or "busctl exit status %d" % rc))
    words = out.split()
    if len(words) != 2 or words[0] != "b" or words[1] not in ("true", "false"):
        return check(name, "unknown", "logind answered something else than a boolean: %s" % clean(out))
    if words[1] == "false":
        return check(name, "ok", "logind RemoveIPC is no: the user's IPC objects are kept when the last session ends")
    user = user_name()
    rc, out, err = run([loginctl, "show-user", user, "-p", "Linger"])
    if rc is None:
        return check(name, "unknown", "logind RemoveIPC is yes, and the linger of %s cannot be read: %s" % (user, clean(err)))
    if rc != 0:
        return check(name, "unknown", "logind RemoveIPC is yes, and the linger of %s cannot be read: %s" % (user, first_line(err) or "loginctl exit status %d" % rc))
    linger = ""
    for line in out.splitlines():
        if line.startswith("Linger="):
            linger = line[len("Linger="):].strip()
    if linger == "yes":
        return check(name, "ok", "logind RemoveIPC is yes, but %s lingers: the user never fully logs out, so the IPC objects stay" % user)
    if linger != "no":
        return check(name, "unknown", "logind RemoveIPC is yes, and loginctl did not say whether %s lingers: %s" % (user, clean(out)))
    return check(name, "warn",
                 "logind RemoveIPC is yes and %s has no linger: when the last session of %s ends, logind removes the user's IPC objects, "
                 "among them what lives in /dev/shm, and the temporary directories of the runs that are still going with it" % (user, user),
                 ["fix, either (nothing is run for you):",
                  "  a drop-in /etc/systemd/logind.conf.d/remove-ipc.conf with the two lines",
                  "      [Login]",
                  "      RemoveIPC=no",
                  "    then: sudo systemctl reload systemd-logind",
                  "  or keep the user logged in in the background: loginctl enable-linger %s" % user])


PROBES = (("a harmless call", "true", 0), ("git push", "git push origin HEAD", 2))


def members_recorded():
    """A link that leads nowhere is a file that cannot be read."""
    return os.path.lexists(os.path.join(PA.conf(), "agents.json"))


def check_guard():
    name = "guard"
    qargi = shutil.which("qargi")
    if not qargi:
        return check(name, "warn", "qargi is not on PATH, so the hook command of a member, qargi __guard, cannot run and a member is not held back",
                     ["fix: install the tool (install.sh --user) or put the bin directory of a checkout first on PATH; the hook calls qargi from PATH"])
    seen = []
    for what, command, want in PROBES:
        call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/"})
        rc, _, err = run([qargi, "__guard"], stdin=call)
        if rc is None:
            return check(name, "warn", "%s does not answer as a guard: %s" % (qargi, clean(err)),
                         ["fix: reinstall the tool (install.sh --user); a hook that does not answer leaves the member unguarded or blocked"])
        if rc != want:
            seen.append("%s: exit status %d, wanted %d" % (what, rc, want))
    if seen:
        return check(name, "warn", "%s __guard does not behave as the guard (%s)" % (qargi, "; ".join(seen)),
                     ["fix: reinstall the tool (install.sh --user), or put the bin directory of the checkout you mean first on PATH"])
    detail = "%s __guard allows a harmless call and refuses git push" % qargi
    return check(name, "ok", detail)


def qargi_verb(*words):
    """DA_NOSETUP: it makes no directory and no file."""
    return run([os.path.join(os.path.dirname(HERE), "bin", "qargi"), *words], env={"DA_NOSETUP": "1"}, secs=LIST_SECS)


def why_not(rc, err):
    last = plain(([line for line in err.splitlines() if line.strip()] or [""])[-1])  # notes and warnings come first, the reason last
    return last if rc is None else "exit %d%s" % (rc, ": " + last if last else "")


def not_a_project(name, project):
    """A name that is no project name is never put in a command."""
    if not project:
        return check(name, "unknown", "not checked (no project)")
    if not PROJECT_NAME.fullmatch(project):
        return check(name, "unknown", "'%s': not checked, not a valid project name" % plain(project, 80))
    return None


def read_error(e):
    return plain(e.strerror or e.__class__.__name__) if isinstance(e, OSError) else "it is not valid JSON"


def check_answers(project):
    """The stored file is named, so a file of that name in the current directory is never read instead. A problem is a warning: fail is for what
    qargi requires of the host."""
    name = "answers"
    row = not_a_project(name, project)
    if row:
        return row
    path = os.path.join(PA.conf(), "projects", project + ".json")
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as f:
            f.read(1)
    except OSError as e:
        return check(name, "unknown", "%s: not checked, the stored answers cannot be read (%s)" % (project, read_error(e)))
    rc, out, err = qargi_verb("project", "validate", path)
    said = [plain(line) for line in out.splitlines() if line.strip()]
    if rc == 0 and "ok" in said:
        notes = sum(1 for line in said if line.startswith(("finding:", "WARN:")))
        return check(name, "ok", "%s: valid%s" % (project, "; %d note%s (qargi project validate %s)" % (notes, "" if notes == 1 else "s", project) if notes else ""))
    if rc != 1 or not said:
        return check(name, "unknown", "%s: not checked, qargi project validate gave no answer (%s)" % (project, why_not(rc, err)))
    more = len(said) - PROBLEMS_SHOWN
    return check(name, "warn", "%s: not valid (%d problem%s)" % (project, len(said), "" if len(said) == 1 else "s"),
                 ["problem: " + line for line in said[:PROBLEMS_SHOWN]] + (["problem: and %d more" % more] if more > 0 else [])
                 + ["fix: qargi project validate %s; change an answer with qargi project set %s PATH VALUE" % (project, project)])


def recorded_members():
    """(None, why) when it cannot be read. No file: no member was ever added."""
    if not members_recorded():
        return {}, None
    try:
        with open(os.path.join(PA.conf(), "agents.json"), encoding="utf-8") as f:
            return {p: list(ms.keys()) for p, ms in (json.load(f).get("projects") or {}).items()}, None
    except (AttributeError, RecursionError):
        return None, "agents.json cannot be read (it is not in the current shape)"
    except (OSError, ValueError) as e:
        return None, "agents.json cannot be read (%s)" % read_error(e)


def recorded_instances():
    """(None, why) when it cannot be read. No file: no instance."""
    path = os.path.join(PA.conf(), "instances.json")
    if not os.path.lexists(path):
        return {}, None
    try:
        with open(path, encoding="utf-8") as f:
            reg = json.load(f)
    except (OSError, ValueError, RecursionError) as e:
        return None, "instances.json cannot be read (%s)" % read_error(e)
    if not isinstance(reg, dict) or not all(isinstance(r, dict) for r in reg.values()):
        return None, "instances.json cannot be read (it is not an object of instances)"
    return reg, None


def columns(line):
    """column -t puts two spaces or more between them."""
    return re.split(r" {2,}", line.strip())


def member_listing(project=None):
    """From qargi agent list, the one place that knows. ({project: {name: state}}, None) or (None, why). A state is "current", the marks of the
    list ("STALE+DRIFT"), or why nothing is known: "invalid", "unlisted" (not exactly one line) or "unrecorded"."""
    recorded, why = recorded_members()
    if recorded is None or not members_recorded():
        return recorded, why
    rc, out, err = qargi_verb("agent", "list", *(["--project", project] if project else []))
    if rc != 0 or not out.strip():
        return None, "qargi agent list could not read the members (%s)" % (why_not(rc, err) if rc != 0 else "its output is empty")
    rows = {}
    for cells in map(columns, out.splitlines()):
        if len(cells) >= 5:
            rows.setdefault((cells[0], cells[1]), []).append("  ".join(cells[4:]))
    if not rows and not out.startswith("no members"):
        return None, "qargi agent list could not read the members (its output is not a list)"
    states = {}
    for p, names in recorded.items():
        for n in names if project in (None, p) else ():
            said = rows.pop((p, n), [])
            m = re.search(r"\(((?:MISSING|STALE|DRIFT)(?:, (?:MISSING|STALE|DRIFT))*): qargi agent refresh ", said[0]) if said else None
            states.setdefault(p, {})[n] = ("invalid" if not MEMBER_NAME.fullmatch(n) else "unlisted" if len(said) != 1 else m.group(1).replace(", ", "+") if m else "current")
    for p, n in rows:
        if MEMBER_NAME.fullmatch(n):
            states.setdefault(p, {})[n] = "unrecorded"
    return states, None


BLIND = {"invalid": "not checked (not a valid name)", "unlisted": "not checked (qargi agent list does not give it one line)", "unrecorded": "not checked (listed, but not recorded in agents.json)",
         "unhashed": "not checked (no prompt hash is recorded)", "unplaced": "not checked (its location is not recorded)",
         "uncompared": "not checked (prompt not compared: it cannot be rendered now, or the role is gone)"}


def blind_names(states):
    """A name that is no valid one is quoted, and never put in a command."""
    return [("'%s' %s" if st == "invalid" else "%s %s") % (plain(n, 80), BLIND[st]) for n, st in states.items() if st in BLIND]


def check_members(project, listing=None):
    name = "members"
    row = not_a_project(name, project)
    if row:
        return row
    if not members_recorded():
        return check(name, "ok", "%s: no member is recorded on this host" % project)
    states, why = listing or member_listing(project)
    if states is None:
        return check(name, "unknown", "%s: not checked, %s" % (project, why))
    mine = states.get(project) or {}
    if not mine:
        return check(name, "ok", "%s: no member" % project)
    found = [(n, st) for n, st in mine.items() if st != "current" and st not in BLIND]
    said = ["%s %s" % f for f in found] + blind_names(mine)
    if said:
        return check(name, "warn" if found else "unknown", "%s: %s" % (project, ", ".join(said)), ["fix: qargi agent refresh %s --project %s" % (n, project) for n, _ in found])
    return check(name, "ok", "%s: %d current" % (project, len(mine)))


def instance_listing():
    """Never asks the cloud. ({name: state}, None) or (None, why). A state is "stale", "current", or why nothing is known: "invalid", "unplaced",
    "unhashed" or "uncompared"."""
    reg, why = recorded_instances()
    if reg is None:
        return None, why
    states = {n: "invalid" if not INSTANCE_NAME.fullmatch(n) else "unplaced" if r.get("location") != "cloud" else "" for n, r in reg.items() if r.get("location") != "local"}
    cloud = [n for n, st in states.items() if not st]
    if not cloud:
        return states, None
    rc, out, err = qargi_verb("instances", "list")
    table, end, _ = out.partition("-- active sessions --")
    listed = {}
    for cells in map(columns, table.splitlines()):
        listed.setdefault(tuple(cells[:2]), []).append(cells[-1])
    if rc != 0 or not end or any(len(listed.get((n, "cloud"), ())) != 1 for n in cloud):  # the heading comes after the last instance: with it the list is whole
        return None, "qargi instances list could not be read (%s)" % (why_not(rc, err) if rc != 0 else "its output is not whole")
    for n in cloud:
        mark, prompt = listed[(n, "cloud")][0], reg[n].get("prompt")
        states[n] = ("stale" if mark == "prompt STALE" else "current" if mark != "prompt not compared"
                     else "uncompared" if isinstance(prompt, dict) and prompt.get("sha") else "unhashed")
    return states, None


def check_instances(project, listing=None):
    name = "instances"
    row = not_a_project(name, project)
    if row:
        return row
    states, why = listing or instance_listing()
    if states is None:
        return check(name, "unknown", "%s: not checked, %s" % (project, why))
    mine = {n: st for n, st in sorted(states.items()) if n.split("-", 1)[0] == project}
    if not mine:
        return check(name, "ok", "%s: no cloud instance" % project)
    stale = [n for n, st in mine.items() if st == "stale"]
    said = ["%s prompt STALE" % n for n in stale] + blind_names(mine)
    if said:
        return check(name, "warn" if stale else "unknown", "%s: %s" % (project, ", ".join(said)),
                     ['fix: qargi instances refresh-prompt %s --asked "..." (plan, then --plan TOKEN --approved "...")' % n for n in stale])
    return check(name, "ok", "%s: %d current" % (project, len(mine)))


def unstored(names):
    """What cannot be read is said."""
    (members, why_m), (instances, why_i) = recorded_members(), recorded_instances()
    count = {}
    for i, found in enumerate(([p for p, ms in (members or {}).items() for _ in ms], [n.split("-", 1)[0] for n in instances or {}])):
        for p in found:
            if p not in names:
                count.setdefault(p, [0, 0])[i] += 1
    said = ["%s (%s)" % (p if PROJECT_NAME.fullmatch(p) else "'%s'" % plain(p, 80),
                         ", ".join("%d %s%s" % (k, what, "" if k == 1 else "s") for k, what in zip(count[p], ("member", "instance")) if k)) for p in sorted(count)]
    more = len(said) - PROBLEMS_SHOWN
    out = ["no stored answers, so not checked: " + ", ".join(said[:PROBLEMS_SHOWN]) + (" and %d more" % more if more > 0 else "")] if said else []
    out += ["whether other projects are recorded is not known, " + why for why in (why_m, why_i) if why]
    return [dict(check("answers", "unknown", "; ".join(out)), project=None)] if out else []


def stored_checks():
    try:
        names = sorted(n[:-5] for n in os.listdir(os.path.join(PA.conf(), "projects")) if n.endswith(".json") and PROJECT_NAME.fullmatch(n[:-5]))
    except FileNotFoundError:
        names = []
    except OSError as e:
        return [dict(check("answers", "unknown", "not checked, the stored projects cannot be listed: %s" % plain(e.strerror or e.__class__.__name__)), project=None)]
    if not names:
        return [dict(check("answers", "unknown", "no project is stored on this host"), project=None)] + unstored(names)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(STORED_JOBS) as pool:
        members, instances = pool.submit(member_listing), pool.submit(instance_listing)
        answers = list(pool.map(check_answers, names))
        members, instances = members.result(), instances.result()
    return [dict(c, project=p) for p, a in zip(names, answers) for c in (a, check_members(p, members), check_instances(p, instances))] + unstored(names)


def stored(as_json, strict):
    """Refused in a member's run before anything is read."""
    import packs_origin
    import refusal
    try:
        packs_origin.require_lead()
    except packs_origin.Refused as e:
        return refusal.refuse("member-lead-verb", e.pairs, verb="doctor --stored")
    return report(stored_checks(), as_json, strict, {"project": None, "stored": True})


def check_user_agents():
    """Every project's members are looked at, the file being the host's."""
    name = "user-agents"
    if not members_recorded():
        return dict(check(name, "ok", "no member is recorded on this host, so no user-level agent file can bear a member's name"), files=[])
    import agent_copies as AC
    conf = PA.conf()
    members = AC.members_of(os.path.join(conf, "agents.json"))
    try:
        found = AC.copies(members, conf, os.path.expanduser("~"))
    except Exception as e:  # a check that cannot be made is unknown
        return dict(check(name, "unknown", "the user-level agent files could not be checked: %s" % clean(e.__class__.__name__)), files=[])
    if not found:
        return dict(check(name, "ok", "no user-level agent file bears the name of a registered member"), files=[])
    said = []
    fix = []
    for c in found:
        differs = [e for e in c["entries"] if e["state"] == "differs"]
        said.append("%s (%s)" % (clean(tilde(c["path"]), 160), "differs from the member file of project %s" % ", ".join(clean(e["project"], 80) for e in differs) if differs
                                 else "equal to the member file now" if all(e["state"] == "equal" for e in c["entries"]) else "cannot be compared with the member file"))
        refresh, aside = AC.how_to(c)
        fix.append("fix: %s (nothing is run for you):" % clean(tilde(c["path"]), 160))
        fix += ["  back it up and refresh it from the member file: " + refresh] if refresh else []
        fix.append("  or move it aside: " + aside)
    detail = ("%d user-level agent file%s bear%s the name of a registered member, so a session of the runtime with no project agents (a git worktree of the project) "
              "can load %s and it drifts unseen: %s") % (len(found), "" if len(found) == 1 else "s", "s" if len(found) == 1 else "",
                                                          "it" if len(found) == 1 else "them", "; ".join(said))
    return dict(check(name, "warn", detail, fix), files=[{"path": c["path"], "member": c["name"], "runtime": c["runtime"],
                                                          "against": [{"project": e["project"], "file": e["file"], "state": e["state"]} for e in c["entries"]]} for c in found])


# what a minimal host may lack: name, what qargi uses it for
TOOLS = (("flock", "the locks of the finishing verbs and the writers of the ref journal and the records"),
         ("timeout", "the bound on a question put to a remote"), ("cmp", "review apply's comparison of a patch with its copy"))


def check_tools():
    name = "tools"
    missing = [(t, why) for t, why in TOOLS if shutil.which(t) is None]
    if not missing:
        return check(name, "ok", "%s found on PATH" % ", ".join(t for t, _ in TOOLS))
    detail = "; ".join("%s is not on PATH (%s)" % (t, why) for t, why in missing)
    fix = ["fix: install %s (util-linux has flock, coreutils has timeout, diffutils has cmp) with your package manager, or put the directory that has it on PATH" % " and ".join(t for t, _ in missing)]
    return check(name, "warn", detail, fix)


NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)+")


def check_git():
    """A missing or older git fails, never `expected`: every scan of commits would fail with it."""
    import secret_scan as SS
    name, want = "git", "%d.%d" % SS.GIT_MIN
    why = ("the secret scan (qargi secret-scan) reads a merge commit as its remerge diff (git log --diff-merges=remerge, git %s or later), so with "
           "an older git every scan of commits fails, and a scan that cannot run counts as a failed check" % want)
    fix = ["fix: install git %s or newer with your package manager (where it has only an older one, take a newer package from "
           "its backports or the git project), or put the directory that has it first on PATH" % want]
    path = shutil.which("git")
    if not path:
        return check(name, "fail", "git is not on PATH: " + why, fix)
    rc, out, _ = run([path, "version"])
    m = SS.GIT_VERSION_RE.match(out.strip()) if rc == 0 else None
    if not m:
        return check(name, "fail", "the version of %s cannot be read (%s): %s" % (clean(path, 160), clean(out, 60) or "no answer", why), fix)
    full = clean(NUMBER.search(out).group(0), 40)
    if (int(m.group(1)), int(m.group(2))) < SS.GIT_MIN:
        return check(name, "fail", "git %s (%s) is older than %s: %s" % (full, clean(path, 160), want, why), fix)
    return check(name, "ok", "%s (%s), at least the %s the secret scan needs" % (full, clean(path, 160), want))


def check_gitleaks():
    """A missing or too old one fails, never `expected`: a scan that cannot run is a failed check."""
    import gitleaks as GL
    name = "gitleaks"
    path = shutil.which("gitleaks")
    why = GL.problem(path) if path else "gitleaks is not on PATH"
    if not why:
        return check(name, "ok", "%s (%s)" % (clean(GL.shown_version(path) or "present, version unknown", 40), clean(path, 160)))
    return check(name, "fail", "%s: the secret scan (qargi secret-scan) cannot run, and a scan that cannot run counts as a failed check, never a "
                 "pass or a skip" % clean(why, 300),
                 ["fix: install it with your package manager where that has %s or newer; elsewhere these lines fetch a release, with no root:" % GL.MINIMUM]
                 + ["  " + line for line in GL.lines()])


def check_owner_sk():
    """A tool that does not verify sk signatures is `expected`: the owner's security keys are refused there."""
    import owner_sig as OS
    name = "owner-sk"
    fix = ["fix: install OpenSSH 8.2 or newer with your package manager, as /usr/bin/ssh-keygen or /bin/ssh-keygen, owned by root: "
           "qargi takes the key tool from that fixed list, never from PATH"]
    try:
        keygen = OS.system_keygen()
    except OS.OwnerSigError as e:
        return check(name, "unknown" if e.code == "keygen-missing" else "warn",
                     "no usable ssh-keygen for the owner's signatures, so no owner key, security key or not, is verified: %s" % clean(e, 240), fix)
    version = clean(OS.keygen_version(keygen) or "of an unknown version", 40)
    try:
        probes = OS.sk_probe(keygen)
    except Exception as e:  # a check that cannot be made is unknown
        return check(name, "unknown", "ssh-keygen %s (%s): the probe failed: %s" % (version, clean(keygen, 160), clean(e.__class__.__name__)))
    bad = [(t, why) for t, why in probes if why]
    if not bad:
        return check(name, "ok", "ssh-keygen %s (%s) verifies an sk-ssh-ed25519 and an sk-ecdsa-sha2-nistp256 signature (the fixed vectors of tests/fixtures/owner-sig)"
                     % (version, clean(keygen, 160)))
    types = " or ".join(t for t, _ in bad)
    return check(name, "expected", "ssh-keygen %s (%s) does not verify the fixed %s signature%s, so an owner key of %s is refused here: %s"
                 % (version, clean(keygen, 160), types, "s" if len(bad) > 1 else "", types, clean(bad[0][1], 240)), fix)


def check_sandbox():
    import gate_sandbox as GS
    import sandbox_help as SH
    try:
        rep = GS.host_report()
    except Exception as e:  # a check that cannot be made is unknown
        why = "the probe failed: %s" % clean(e.__class__.__name__)
        return [check("bwrap", "unknown", why), check("sandbox", "unknown", why), check("sandbox-overlay", "unknown", why)]
    if not rep["bwrap"]:
        elsewhere = shutil.which("bwrap")
        return [check("bwrap", "warn", "bwrap (bubblewrap) is not installed in /usr/bin or /bin (nor named by QARGI_BWRAP): the step sandbox of qargi gate "
                      "cannot be set up, so the gate refuses every sandbox profile but none (exit 2)",
                      ["fix: install the package bubblewrap with your package manager"]
                      + (["  or name the one on PATH: QARGI_BWRAP=%s" % clean(elsewhere, 160)] if elsewhere else [])),
                check("sandbox", "unknown", "no bwrap, so nothing was probed"),
                check("sandbox-overlay", "unknown", "no bwrap, so nothing was probed")]
    out = [check("bwrap", "ok", "%s (%s)" % (clean(rep["version"] or "version unknown", 40), clean(rep["bwrap"], 160)))]
    ok, why = rep["namespaces"]
    if not ok:
        hint = "; " + "; ".join(rep["hints"]) if rep["hints"] else ""
        out.append(check("sandbox", "expected", "bwrap cannot set up the step sandbox here (probe: %s)%s: qargi gate refuses every profile but none (exit 2)"
                         % (clean(why, 1024), hint), ["  " + x[2:] if x.startswith("$ ") else "fix: " + x for x in SH.explain(why, rep["bwrap"])[2]] + ["fix: more: " + SH.page(SH.PAGE)]))
        out.append(check("sandbox-overlay", "unknown", "not probed: the sandbox cannot be set up"))
        return out
    out.append(check("sandbox", "ok", "bwrap sets up the step sandbox (user, mount, pid, net and ipc namespaces; no capability, no_new_privs, only "
                     "the caller's own ids, loopback only), as the probe's helper checked from inside"))
    ok, why = rep["overlay"]
    if ok:
        out.append(check("sandbox-overlay", "ok", "bwrap overlays here (a real overlay bind: the write landed in the upper directory, the lower was unchanged)"))
    else:
        out.append(check("sandbox-overlay", "expected", "bwrap cannot overlay here (probe: %s): qargi gate refuses a profile with an overlay bind (exit 2), "
                         "and no other bind is used in its place" % clean(why)))
    return out


def check_task_check(project):
    if not project:
        return []
    import gate_sandbox as GS
    import gated_answers as A
    import provider as P
    import task_check as T
    d = None
    try:
        box = T.Box(A.sandbox_spec(P.project_answers(project).get("task_check")))
        GS.check_binds_exist(box.profile)
        GS.refuse_root(box.profile)
        d = tempfile.mkdtemp(prefix="task-check-doctor.")
        GS.check_available(box.profile, d, home=os.environ.get("HOME"), xdg_runtime_dir=os.environ.get("XDG_RUNTIME_DIR"))
    except (T.NoVerdict, GS.Refused) as e:
        return [check("task-check", "fail", "no task check of %s can run here, so none of its task branches can be merged: %s" % (project, clean(e, 1024)),
                      ["fix: %s" % os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), T.PAGE)])]
    except Exception as e:  # a check that cannot be made is unknown
        return [check("task-check", "unknown", "not checked: %s" % clean(e.__class__.__name__))]
    finally:
        if d:
            GS.remove_tree(d)
    return [check("task-check", "ok", "the sandbox profile %s of the task checks can be set up" % clean(box.name, 64))]


def member_probe():
    """Keep the kernel hints after bwrap's diagnostic."""
    import member_sandbox as MS
    ok, why = MS.probe("per_call")
    return ok, "the helper reports the per-call view contained" if ok else clean(why, 1024)


def make_member_doctor():
    ok, detail = member_probe()
    print("%s: member-sandbox: %s" % ("ok" if ok else "expected", detail))


class Unusable(ValueError):
    """Valid JSON that still does not say what is asked."""


def hook_settings(spec, project):
    """([places looked at], [(place, key of the spec, whether it is on)], [what could not be read], [repositories that are not there])"""
    import guard

    looked, values, problems, absent = [], [], [], []

    def switched(entry, doc):
        """None when the document does not have it."""
        value = guard.pointer(doc, entry["key"])
        if value is None or isinstance(value, bool):
            return value
        if "item" not in entry:
            raise Unusable("%s is neither true nor false" % clean(entry["key"].strip("/"), 80))
        return entry["item"] in value if isinstance(value, list) else True

    def read(path, keys, undocumented=False):
        try:
            with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), encoding="utf-8") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    raise Unusable("it is no regular file")
                doc = json.load(f)
            if not isinstance(doc, dict):
                raise Unusable("it is not a JSON object")
            found = [(path, entry, switched(entry, doc)) for entry in keys]
        except (OSError, ValueError, TypeError, RecursionError) as e:
            if isinstance(e, FileNotFoundError) and not os.path.islink(path):
                return
            problems.append("%s cannot be used (%s)" % (clean(path, 160), e) if isinstance(e, Unusable) else "%s cannot be read (%s)" % (clean(path, 160), read_error(e)))
            return
        if undocumented and not any(on for _, _, on in found):
            problems.append("the layout of %s is not documented" % clean(path, 160))
        values.extend(found)

    repos = None
    for name, sources in spec["sources"].items():
        keys = [entry for entry in spec["keys"] if entry["in"] == name]
        for source in sources:
            if source.get("os") not in (None, sys.platform):
                continue
            if "unseen" in source:
                problems.append("%s is not looked at" % clean(source["unseen"], 160))
                continue
            if "project" in source:
                if repos is None:
                    repos = project_repos(project, problems, absent)
                    trees = {name: worktrees(name, repo, problems) for name, repo in repos.items()}
                for name, repo in repos.items():
                    for top in (repo, *trees[name]):
                        read(os.path.join(top, source["project"]), keys)
                if repos:
                    looked.append("%s in the repository of %s" % (source["project"], ", ".join(
                        name + (" and its worktrees (directories: %d)" % len(trees[name]) if trees[name] else "") for name in sorted(repos))))
                continue
            path = os.path.expanduser(source.get("path") or source["dir"])
            moved = os.environ.get(source.get("home_env") or "")
            if moved:
                path = os.path.join(moved, os.path.basename(path))
            looked.append(clean(path, 160))
            if "path" in source:
                read(path, keys, source.get("layout") == "undocumented")
                continue
            try:
                entries = sorted(e for e in os.listdir(path) if e.endswith(".json") and not e.startswith("."))
            except FileNotFoundError:
                continue
            except OSError as e:
                problems.append("%s cannot be read (%s)" % (clean(path, 160), read_error(e)))
                continue
            for entry in entries:
                read(os.path.join(path, entry), keys)
    problems.extend("%s is set" % clean(n) for n in spec.get("env", ()) if os.environ.get(n))
    return looked, values, problems, absent


def worktrees(project, repo, problems):
    """A session started in another work tree reads the project settings there, in the same directory below its top."""
    rc, out, err = run(["git", "-C", repo, "worktree", "list", "--porcelain", "-z"], env={"LC_ALL": "C"}, drop="GIT_")
    here = os.path.realpath(repo)
    if rc != 0:
        above = [here]
        while os.path.dirname(above[-1]) != above[-1]:
            above.append(os.path.dirname(above[-1]))
        if "not a git repository (or any" not in err or any(os.path.lexists(os.path.join(d, ".git")) for d in above) or os.path.lexists(os.path.join(here, "HEAD")):
            problems.append("the worktrees of project %s cannot be listed" % clean(project))
        return []
    main, common = main_tree(repo) if out.startswith("worktree ") and "\0bare\0" not in out.split("\0\0")[0] + "\0" else ([], None)
    if main is None:
        problems.append("the main work tree of project %s cannot be found, git does not say where it is; set repo.path to it" % clean(project))
    tops = [os.path.realpath(t) for t in main or ()]
    for entry in out.split("\0\0"):
        lines = entry.split("\0")
        if not lines[0].startswith("worktree ") or "bare" in lines:
            continue
        top = lines[0][len("worktree "):]
        if main and top == common:                                       # listed in place of the main tree
            continue
        if os.path.isdir(top):
            tops += [t for t in [os.path.realpath(top)] if t not in tops]
        else:
            problems.append("the worktree %s of project %s cannot be looked at (git worktree prune when it was deleted, git worktree repair PATH when it was moved)"
                            % (clean(top, 160), clean(project)))
    below = None if here in tops else min((os.path.relpath(here, t) for t in tops if here.startswith(t.rstrip("/") + "/")), key=len, default=None)
    return [d for t in tops for d in ([t] if below is None else [t, os.path.join(t, below)]) if d != here]


def main_tree(repo):
    """(the main work tree where git does not list it: [] when it does, None when nothing says where it is; the git directory)"""
    def ask(*args):
        rc, out, _ = run(["git", *args], env={"LC_ALL": "C"}, drop="GIT_")
        return rc, out[:-1]

    rc, out = ask("-C", repo, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    own, _, common = out.partition("\n")
    if rc != 0:
        return None, None
    rc, moved = ask("--git-dir=" + common, "config", "--get", "core.worktree")
    if rc == 0:
        top = os.path.join(common, moved)
        return [top] if os.path.isdir(top) else None, common
    if rc != 1:
        return None, common
    rc, top = ask("-C", repo, "rev-parse", "--show-toplevel") if own == common else (1, "")
    if rc == 0:                                                          # before the name: a separate git directory can be named .git too
        return [top], common
    return [] if os.path.basename(common) == ".git" else None, common


def not_there(path):
    """A directory above it that cannot be entered leaves it open."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def project_repos(project, problems, absent):
    """One that cannot be looked at goes to problems. One whose repository is not there goes to absent: no session starts in it."""
    import paths
    import provider as P
    try:
        names = [project] if project else sorted(f[:-5] for f in os.listdir(os.path.join(paths.conf(), "projects")) if f.endswith(".json") and not f.startswith("."))
    except FileNotFoundError:
        return {}
    except OSError as e:
        problems.append("the answers of the projects cannot be read (%s)" % read_error(e))
        return {}
    out = {}
    for name in names:
        repo = (P.project_answers(name) or {}).get("repo")
        path = repo.get("path") if isinstance(repo, dict) else None
        path = os.path.expanduser(path) if isinstance(path, str) else ""
        if os.path.isabs(path) and os.path.isdir(path):
            out[name] = path
        elif not project and os.path.isabs(path) and not_there(path):
            absent.append(clean(name))
        else:
            problems.append("the repository of project %s (repo.path) cannot be looked at" % clean(name))
    return out


def managed_hooks(runtime, project=None):
    """None where no member is held by a hook of its own file."""
    import guard
    import provider as P
    try:
        doc = P.definition(runtime, "local")
    except P.ProviderError:
        return None                                      # the member-sandbox row says that the runtime cannot be used
    barrier = doc.get("barrier") or {}
    if barrier.get("kind") != "hook" or (doc.get("dispatch") or {}).get("mode") != "in-session":
        return None
    name, who, spec = "managed-hooks", clean(runtime), barrier.get("hook_settings")
    if not spec:
        return check(name, "unknown", "%s: its definition does not say which settings keep a member's own hook from running (barrier.hook_settings)" % who)
    try:
        looked, values, problems, absent = hook_settings(spec, project)
    except (KeyError, TypeError, AttributeError):
        return check(name, "unknown", "%s: barrier.hook_settings of its definition cannot be used" % who)

    def named(entry):
        return clean(entry["key"].strip("/"), 80)
    on = [(path, entry) for path, entry, value in values if value]
    if on:
        where = ", ".join("%s in %s" % (named(entry), clean(path, 160)) for path, entry in on)
        hook = barrier.get("hook") or {}
        env = hook.get("project_dir_env")
        out = "take %s" % ", ".join(sorted({named(entry) for _, entry in on})) + " out of these settings"
        until = "  until then dispatch no member on this runtime here"
        if any(entry.get("managed_too") for _, entry in on):
            return check(name, "warn", "%s: %s stops every hook, those of managed settings too, so nothing holds a member" % (who, where), ["fix (nothing is run for you): " + out, until])
        off = sorted({clean(path, 160) for path, entry, value in values if value is False and any(entry["key"] == e["key"] for _, e in on)})
        return check(name, "warn", "%s: %s lets only managed hooks run, so the hook in a member's own file does not run and qargi holds no member with it%s"
                     % (who, where, " (%s says false; which one wins is not worked out here)" % ", ".join(off) if off else ""),
                     ["fix, either (nothing is run for you):",
                      "  a managed hook that passes every call whose input has %s to `qargi __guard --managed%s`, the input unchanged%s, and gives back its exit "
                      "status and output; qargi cannot see whether one does, so this row stays" % (
                          clean((hook.get("member_pointer") or "the member's name").strip("/")), "" if runtime == guard.DEFAULT_RUNTIME else " --provider " + who,
                          " and %s kept in the environment" % clean(env) if env else ""),
                      "  or " + out, until])
    if problems or not looked:
        return check(name, "unknown", "%s: not known whether a setting keeps a member's own hook from running: %s"
                     % (who, "; ".join(problems) or "the definition names no place for this platform"))
    return check(name, "ok", "%s: %s not on in the settings looked at (%s)%s" % (
        who, ", ".join(dict.fromkeys(named(entry) for entry in spec["keys"])), "; ".join(looked) + ("; no repository is there for %s" % ", ".join(absent) if absent else ""),
        ". Not seen from here: " + clean(spec["not_seen"], 200) if spec.get("not_seen") else ""))


def member_runs(runtime):
    """None where the hook says which agent makes a call."""
    import provider as P
    try:
        doc = P.definition(runtime, "local")
    except P.ProviderError:
        return None
    barrier = doc.get("barrier") or {}
    if barrier.get("kind") != "hook" or (doc.get("dispatch") or {}).get("mode") != "in-session" or (barrier.get("hook") or {}).get("agent_pointer"):
        return None
    return check("member-runs", "warn", "%s: its definition does not say where the hook names the agent of a call (barrier.hook.agent_pointer), so two members of one role are "
                 "not kept apart: each can reach the other's run. Where a managed hook runs the guard (qargi __guard --managed), every call of its members is refused (member-agent-id)"
                 % clean(runtime), ["run one member of a role at a time on this runtime"])


def member_requirement(isolation, per_call):
    if not isolation:
        ok, detail = per_call
        return check("member-sandbox", "ok" if ok else "warn", detail)
    unavailable = [row for row in isolation if row["level"] != "strong"]
    if unavailable:
        found = {row["status"] for row in unavailable}
        status = next(s for s in ("fail", "warn", "unknown", "expected") if s in found)
        return check("member-sandbox", status, "; ".join(row["detail"] for row in unavailable))
    return check("member-sandbox", "ok", "; ".join(row["detail"] for row in isolation))


def member_isolation(project, runtimes, per_call, managed):
    """managed: {runtime: its managed-hooks row}."""
    import member_sandbox as MS
    import provider as P

    isolation, problems = [], []
    nested = False
    for runtime in runtimes:
        try:
            dispatch = P.definition(runtime, "local").get("dispatch", {})
        except P.ProviderError:
            dispatch = {}
        mode = dispatch.get("mode") if isinstance(dispatch, dict) else None
        sandbox = dispatch.get("sandbox") if mode == "command" else None
        if mode == "in-session":
            available, why = per_call
            why = "invalid per-call dispatch or guard hook" if available else "per-call sandbox: " + why
        elif isinstance(sandbox, dict):
            needs_inner = sandbox.get("userns") == "nested"
            available, why = MS.probe("process", sandbox, nested=needs_inner)
            if needs_inner:
                nested = True
                if not available:
                    problems.append("%s: %s" % (clean(runtime), clean(why)))
                    # The inner client probe can fail inside a working
                    # sandbox. Check the same outer view dispatch uses.
                    available, why = MS.probe("process", sandbox)
            why = "invalid dispatch.sandbox" if available else "process sandbox: " + clean(why, 1024)
        else:
            available = False
            why = "missing or invalid dispatch.sandbox" if mode == "command" else "no usable local dispatch"
        # The exception covers write runs alone, so the two classes can differ.
        level = P.sandbox_level(project, runtime, available, cls="write")
        read_only = P.sandbox_level(project, runtime, available, cls="read-only")
        record = P.sandbox_acceptance(project, runtime) if level == "weak" else None
        if level == "weak" and not record:  # the exception disappeared between reads
            level = read_only
        status = {"strong": "ok", "weak": "expected", "none": "fail"}[level]
        unheld = managed.get(runtime, {}).get("status")
        if unheld in ("warn", "unknown") and "strong" in (level, read_only):
            # The probe shows what the host can do. The member's own hook is what holds a call to it.
            level, read_only = ("unknown" if x == "strong" else x for x in (level, read_only))
            status = unheld
        detail = "%s: %s" % (clean(runtime), level)
        if level != read_only:
            detail += " for write runs, %s for read-only runs" % read_only
            if read_only in ("strong", "unknown"):
                why = "the exception lets write runs work outside the per-call sandbox"
        if "unknown" in (level, read_only):
            detail += (" (the per-call shell sandbox passes its probe, but %s: see managed-hooks)"
                       % ("a member's own hook, which holds its calls to it, does not run" if unheld == "warn"
                          else "it is not known whether a member's own hook, which holds its calls to it, runs"))
        if level == "strong":
            detail += " (process sandbox, %s network)" % sandbox["net"] if sandbox else " (per-call shell sandbox, no network)"
        elif level != "unknown":
            detail += " (%s)" % why
            if record:
                detail += ". Accepted for write runs only on %s by %s at %s" % (clean(runtime), clean(record["by"]), record["at"])
        isolation.append(dict(check("isolation", status, detail), runtime=runtime, level=level, read_only_level=read_only))

    if not nested:
        works, why = MS.probe("process", nested=True)
        if not works:
            problems.append(clean(why))
    status = ("warn" if nested else "unknown") if problems else "ok"
    detail = ", ".join(problems) or "inner bwrap runs in the process sandbox"
    return check("member-sandbox-nested", status, detail), isolation


def _cloud_only(answers, project, local_error):
    """Only a resolved cloud runtime can justify falling back to the host probe."""
    import provider as P
    models = answers.get("models") if answers else None
    selection = models.get("provider") if isinstance(models, dict) else None
    if P.extra_runtimes_of(answers) or (isinstance(selection, dict) and "local" in selection):
        return False
    try:
        # NoProvider for a single name can mean a broken definition. Check
        # that runtime itself before a namesake family can hide the error.
        if isinstance(selection, str) and isinstance(local_error, P.NoProvider):
            runtime = selection.strip()
        else:
            runtime = P.provider_of(answers, "cloud", project)
        P.definition(runtime, "cloud")
    except P.ProviderError:
        return False
    return True


def member_checkouts():
    """No row when all can be hidden. The path is left out: the project and the setting are enough to find it."""
    import member_sandbox as MS
    name = "member-sandbox-checkouts"
    try:
        projects, runs = MS.checkout_problems()
    except MS.ERRORS as e:
        why = str(e) if isinstance(e, MS.Refused) else "cannot read the project answers or the run registry (%s)" % e.__class__.__name__
        return [check(name, "unknown", "not checked: " + clean(why))]
    detail, fix = [], []
    if projects:
        detail.append("%s. No member of any project can be sandboxed until this is corrected"
                      % "; ".join("project %s: %s %s" % (clean(p), setting, why) for p, setting, why in projects))
        for p, setting, why in projects:
            unset = " (or, for the default place, qargi project unset %s %s)" % (clean(p), setting) if setting == "worktrees.root" else ""
            # A path that cannot be resolved may be right and only out of reach.
            reach = "make the path reachable again, or " if why.startswith("cannot be resolved") else ""
            fix.append("fix: %sqargi project set %s %s DIR%s" % (reach, clean(p), setting, unset))
    if runs:
        detail.append("%s. The sandbox of %s cannot be set up" % ("; ".join("run %s: its registered repository %s" % (clean(r), why) for r, why in runs),
                                                                   "this run" if len(runs) == 1 else "these runs"))
        for what in dict.fromkeys("reachable" if why.startswith("cannot be resolved") else "a directory" for _, why in runs):
            fix.append("fix: make the repository %s again at the path the run was prepared from, or prepare a new run" % what)
    return [check(name, "fail", ". ".join(detail), fix)] if detail else []


def check_member_sandbox(project):
    import member_sandbox as MS
    import provider as P
    runtimes = []
    resolution_error = None
    if project:
        try:
            primary, extras = P.local_runtimes_of(project)
            runtimes = [primary, *extras]
        except (P.NoProvider, P.NoRuntime) as e:
            if not _cloud_only(P.project_answers(project), project, e):
                resolution_error = e
        except P.ProviderError as e:
            resolution_error = e

    per_call = member_probe()
    managed = {r: row for r in (runtimes if project else P.names()) if (row := managed_hooks(r, project))}
    nested, isolation = member_isolation(project, runtimes, per_call, managed)
    if resolution_error:
        member = check("member-sandbox", "fail", "cannot resolve local runtimes: " + clean(resolution_error))
    else:
        member = member_requirement(isolation, per_call)

    if per_call[0]:
        clear, ids = MS.leak_check()
        leaks = check("member-sandbox-leaks", "ok" if clear else "fail", "no forbidden resources visible" if clear else ids)
    else:
        leaks = check("member-sandbox-leaks", "unknown", "not checked: the per-call view could not be set up")
    lead = check("lead-sandbox", "unknown", "not checked: %s can name the lead runtime but does not report its active sandbox mode"
                 % P.LEAD_RUNTIME_ENV)
    apart = [row for r in (runtimes if project else P.names()) if (row := member_runs(r))]
    return [member, *managed.values(), *apart, *member_checkouts(), nested, leaks, lead, *isolation]


def systemd_run_version():
    """On the clean PATH, as the launcher finds it. The number is None when the first line gives none."""
    import procenv
    path = shutil.which("systemd-run", path=procenv.clean_path())
    if not path:
        return None, None, "systemd-run is not on PATH"
    rc, out, err = run([path, "--version"])
    line = first_line(out) or first_line(err)
    m = re.match(r"systemd (\d+)", line)
    return path, (int(m.group(1)) if m else None), line or "no version line"


def check_verify_environment(project):
    name = "verify-environment"
    if not project:
        return check(name, "unknown", "no project (name one, or run inside its repository): the setting belongs to the project")
    import provider as P
    import suite_env as SE
    answers = P.project_answers(project, PA.conf())
    if not answers:
        return check(name, "unknown", "no stored answers for project %s" % clean(project, 80))
    verify = answers.get("verify")
    decl = verify.get("environment") if isinstance(verify, dict) else None
    change = "qargi project set %s verify.environment JSON (a loosening takes a plan token and the owner's words)" % clean(project, 80)
    try:
        norm = SE.normalise(decl)
    except SE.Invalid as e:
        return check(name, "warn", "verify.environment of project %s is not valid (%s); verify refuses with %s" % (
                     clean(project, 80), clean("; ".join(e.problems), 300), SE.CODE_INVALID), ["fix: " + change])
    sink = io.StringIO()
    state = SE.state_file(PA.state())
    try:
        with contextlib.redirect_stderr(sink):
            same = SE.approved_check(project, decl, PA.state())
    except SystemExit:
        return check(name, "warn", "the declarations qargi accepted cannot be read (%s: %s); verify refuses with %s" % (
                     clean(tilde(state), 160), first_line(sink.getvalue()) or "damaged", SE.CODE_CHANGE_UNAPPROVED),
                     ["fix: restore %s, or remove it by hand and declare again with %s" % (clean(tilde(state), 160), change)])
    if not same["equal"]:
        return check(name, "warn", "verify.environment in the answers of project %s (%s) is not the declaration qargi last accepted (%s); verify refuses with %s" % (
                     clean(project, 80), same["answers"][:12], same["state"][:12], SE.CODE_CHANGE_UNAPPROVED),
                     ["fix: restore the answers, or change the setting with " + change])
    if norm is None:
        return check(name, "ok", "off for project %s: whole-suite runs start as they always did" % clean(project, 80))
    quota = norm["cpu_quota"]
    on = "on for project %s (id %s, fds %s, cpu_quota %s)" % (clean(project, 80), SE.suite_env_id(norm), norm["fds"], json.dumps(quota))
    if quota is None:
        return check(name, "ok", on + "; the cpu part is off, so no scope and no systemd-run is needed")
    path, version, line = systemd_run_version()
    if path is None:
        return check(name, "warn", on + "; systemd-run is not on PATH, so verify refuses with %s" % SE.CODE_NO_SYSTEMD_RUN,
                     ["fix: install systemd %d or newer with its user manager, or declare cpu_quota null (the cpu part off)" % SE.MIN_SYSTEMD,
                      "  to run once without it: qargi feature verify NAME --waive-environment cpu --plan TOKEN --approved WORDS (the token comes from a refusal)"])
    if version is None or version < SE.MIN_SYSTEMD:
        return check(name, "warn", on + "; systemd-run reports %r, %d or newer is needed, so verify refuses with %s" % (clean(line, 80), SE.MIN_SYSTEMD, SE.CODE_SYSTEMD_TOO_OLD),
                     ["fix: update systemd, or declare cpu_quota null (the cpu part off)"])
    return check(name, "ok", on + "; systemd-run %d is on PATH (the user manager is not asked here: the verify verb makes the attempt)" % version)


LIST_MAX = 3  # the line of a finding names this many paths; --json lists them all


def tilde(p):
    home = os.path.expanduser("~").rstrip("/")
    return "~" + p[len(home):] if home and home != "/" and (p == home or p.startswith(home + "/")) else p


def some(paths):
    shown = ", ".join(clean(tilde(p), 160) for p in paths[:LIST_MAX])
    return shown + (" and %d more" % (len(paths) - LIST_MAX) if len(paths) > LIST_MAX else "")


def link_findings(m):
    """(missing, moved): nothing is opened but the links."""
    missing, moved = [], []
    for k, p, t in m.lines:
        if k == "L":
            if not os.path.lexists(p):
                missing.append({"path": p, "target": t, "why": "not there"})
            elif not os.path.islink(p):
                moved.append({"path": p, "target": t, "now": None, "why": "no longer a link"})
            else:
                now = os.readlink(p)
                if now != t:
                    moved.append({"path": p, "target": t, "now": now, "why": "points elsewhere"})
                elif not os.path.exists(p):
                    missing.append({"path": p, "target": t, "why": "its target is gone"})
        elif k == "C" and not os.path.lexists(p):
            missing.append({"path": p, "target": None, "why": "not there"})
    return missing, moved


def skills_of(m):
    return sorted({os.path.basename(p) for k, p, _ in m.lines if k in "LC" and os.path.dirname(p) in m.header["root"]})


def check_install():
    """The lock is not taken: a run that holds it may be half way."""
    name = "install"
    import install_record as IR
    conf = PA.live_conf()
    facts = {"conf": conf, "tool_root": None, "source": None, "version": None, "tool_version": None, "runtimes": [], "projects": [],
             "legacy": [], "missing": [], "moved": [], "unreadable": []}
    problems, fix = [], []
    try:  # the records of qargi 0.3.1 or earlier: install.sh no longer reads them
        legacy = [os.path.join(conf, n) for n in sorted(os.listdir(conf))
                  if (n == "install.manifest" or re.match(r"^project-[0-9]+\.manifest$", n)) and os.path.isfile(os.path.join(conf, n))]
    except OSError:
        legacy = []
    facts["legacy"] = legacy
    try:
        with open(os.path.join(conf, "install.json")) as f:
            rec = json.load(f)
        rec = rec if isinstance(rec, dict) else {}
    except FileNotFoundError:
        rec = None
    except (OSError, ValueError) as e:
        rec = {}
        facts["unreadable"].append({"path": os.path.join(conf, "install.json"), "why": e.__class__.__name__})
    if rec:
        facts.update({k: rec.get(k) if isinstance(rec.get(k), str) and rec.get(k) else None for k in ("tool_root", "source", "version")})
    root, source = facts["tool_root"], facts["source"]
    try:
        found = IR.manifests(conf, key=None)
        records = IR.records_dir(conf)
        names = sorted(os.listdir(records)) if os.path.isdir(records) else []
    except (IR.Refused, OSError) as e:
        found, names = [], []
        facts["unreadable"].append({"path": os.path.join(conf, "install.d"), "why": str(e)})
    found += [("project", IR.PROJECT_FILE.match(n).group(2), os.path.join(records, n)) for n in names if IR.PROJECT_FILE.match(n)]
    for kind, rt, path in found:
        try:
            m = IR.read(path)
        except IR.Refused as e:
            facts["unreadable"].append({"path": path, "why": str(e)})
            continue
        missing, moved = link_findings(m)
        for x in missing + moved:
            x["manifest"] = path
        facts["missing"] += missing
        facts["moved"] += moved
        if kind == "runtime":
            facts["runtimes"].append({"name": rt, "skills_dir": m.header["root"], "skills": len(skills_of(m)), "manifest": path})
        elif kind == "project":
            facts["projects"].append({"name": rt, "project": m.header["project"], "skills_dir": m.header["root"], "skills": len(skills_of(m)),
                                      "manifest": path})
    if not (rec is not None or found or legacy or facts["unreadable"]):
        return dict(check(name, "unknown", "no install record in %s (install.sh --user installs the tool and records it)" % clean(tilde(conf))), **facts)

    head = []
    if root:
        try:
            with open(os.path.join(root, "VERSION")) as f:
                facts["tool_version"] = f.read().strip() or None
        except (OSError, UnicodeDecodeError):
            pass
        head.append("%s (%s, %s)" % (clean(tilde(root)), clean(source or "source not recorded", 40), clean(facts["version"] or "no version", 40)))
    command_only = not facts["runtimes"] and any(kind == "shared" for kind, _, _ in found)
    rts = ", ".join("%s (%d skill%s in %s)" % (clean(r["name"], 60), r["skills"], "" if r["skills"] == 1 else "s", ", ".join(clean(tilde(d)) for d in r["skills_dir"]))
                    for r in facts["runtimes"])
    head.append("runtimes " + rts if rts else "no user runtime recorded" + (" (the command alone: install.sh --user --runtime NAME adds one)" if command_only else ""))
    if facts["projects"]:
        head.append("in projects " + ", ".join("%s (%d skill%s in %s)" % (clean(p["name"], 60), p["skills"], "" if p["skills"] == 1 else "s",
                                                                          clean(tilde(p["project"]))) for p in facts["projects"]))
    install = "%s/install.sh --user" % root if root and source != "copy" else "install.sh --user%s (from the checkout you installed)" % (
        " --copy" if source == "copy" else "")

    for u in facts["unreadable"]:
        problems.append("%s cannot be read: %s" % (clean(tilde(u["path"])), clean(u["why"], 400)))
    if facts["unreadable"]:
        fix.append("fix: a record that cannot be read is not used by install.sh either: move it aside, then remove by hand what it lists and install again")
    if legacy:
        problems.append("%s from qargi 0.3.1 or earlier is no longer read" % some(legacy))
        fix.append("fix: it can be removed by hand after checking that install.d holds the records of your installs (%s writes them)" % install)
    if rec is not None and not root and not facts["unreadable"]:
        problems.append("install.json records no tool_root")
        fix.append("fix: %s records it again" % install)
    if rec is None and facts["runtimes"]:
        problems.append("runtimes are recorded but install.json is not there")
        fix.append("fix: %s records the tool again" % install)
    if rec is not None and root and not facts["runtimes"] and not command_only and not facts["unreadable"]:
        problems.append("install.json names the tool, but no user runtime is recorded in install.d")
        fix.append("fix: %s installs the lead skills (the default runtime; --runtime NAME for another)" % install)
    if facts["missing"]:
        problems.append("%d recorded path%s missing: %s" % (len(facts["missing"]), " is" if len(facts["missing"]) == 1 else "s are",
                                                           some([x["path"] for x in facts["missing"]])))
    if facts["moved"]:
        problems.append("%d recorded link%s no longer what the install made: %s" % (len(facts["moved"]), " is" if len(facts["moved"]) == 1 else "s are",
                                                                                 some([x["path"] for x in facts["moved"]])))
    if facts["missing"] or facts["moved"]:
        fix.append("fix: %s puts back what is missing (install.sh --project DIR for a project); a link you pointed elsewhere is kept (by --uninstall too) "
                   "until you remove it or install again with --force" % install)
    if facts["version"] and facts["tool_version"] and facts["version"] != facts["tool_version"]:
        problems.append("install.json records version %s, the tool at %s is %s" % (clean(facts["version"], 40), clean(tilde(root)), clean(facts["tool_version"], 40)))
        fix.append("fix: the tool changed without an install (a git pull, say): %s records it as it is now" % install)
    detail = "; ".join(head + problems)
    return dict(check(name, "warn" if problems else "ok", detail, fix), **facts)


def check_shm():
    name = "shm"
    root = os.environ.get("QARGI_RUN_TMP") or "/dev/shm"
    while len(root) > 1 and root.endswith("/"):
        root = root[:-1]
    if os.path.islink(root) or not os.path.isdir(root):
        return check(name, "unknown", "%s is not a directory" % root)
    try:
        st = os.statvfs(root)
    except OSError as e:
        return check(name, "unknown", "cannot read the free space of %s (%s)" % (root, e.strerror or e.__class__.__name__))
    total, free = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
    if total <= 0:
        return check(name, "unknown", "%s reports no size" % root)
    pct = free * 100.0 / total
    try:
        low = float(os.environ.get("QARGI_DOCTOR_MIN_FREE", LOW_FREE_PCT))
    except ValueError:
        low = LOW_FREE_PCT
    mib = lambda n: "%d MiB" % (n // (1024 * 1024))
    rc, out, err = run(["bash", os.path.join(HERE, "orphans.sh"), os.path.realpath(root), str(ORPHAN_DAYS)])
    orphans = None
    if rc == 0:
        for line in out.splitlines():
            if line.startswith("total "):
                w = line.split()
                if len(w) == 6 and w[2] == "orphan" and w[3].isdigit():
                    orphans = int(w[3])
    space = "%s free of %s (%.0f%%) under %s" % (mib(free), mib(total), pct, root)
    if orphans is None:
        return check(name, "unknown", space + "; the qargi-run.* directories could not be listed (%s)" % (first_line(err) or "orphans.sh exit status %s" % rc))
    detail = "%s; %d orphaned qargi-run.* director%s (older than %d days, named by no registry)" % (space, orphans, "y" if orphans == 1 else "ies", ORPHAN_DAYS)
    fix = []
    if orphans:
        fix.append("fix: qargi local clean --orphans lists them and prints a plan; it removes nothing without the token of that plan")
    if pct < low:
        fix.append("fix: less than %g%% is free; see what takes the space: du -sh %s/* | sort -h" % (low, root))
    return check(name, "warn" if fix else "ok", detail, fix)


def where(path):
    top = os.path.dirname(HERE)
    return os.path.relpath(path, top) if path == top or path.startswith(top + os.sep) else path


def lead_session_model(project, conf):
    """(model, found): of the last turn in the transcript the runtime keeps; without one, found says what there was instead. A transcript that
    cannot be read is none."""
    try:
        import argparse
        import lead_usage as LU
        u = LU.measure(argparse.Namespace(project=project, session=None, transcript=None, cwd="", json=False, advise=False), conf)
    except Exception:  # a check that cannot be made is unknown
        return "", "no transcript of its session"
    if not u.get("known"):
        if u.get("transcript") and str(u.get("why", "")).startswith("no turn"):
            return "", "its transcript has no counted turn"
        return "", "no transcript of its session"
    if not u.get("model"):
        return "", "the last turn of its transcript names no model id"
    return u["model"], ""


def check_window_source(project):
    name = "window-source"
    if not project:
        return check(name, "unknown", "no project (name one, or run inside its repository): the table belongs to the project's runtime")
    import provider as P
    conf = PA.conf()
    answers = P.project_answers(project, conf)
    if not answers:
        return check(name, "unknown", "no stored answers for project %s" % clean(project, 80))
    try:
        prov = P.provider_of(answers, "local", project)
        tr = P.transcripts(prov, os.getcwd(), conf=conf)
        src = P._entry(prov)
    except P.Unsupported as e:
        return check(name, "unknown", "the runtime has no window table: %s" % clean(e))
    except P.ProviderError as e:
        return check(name, "unknown", "the runtime of project %s cannot be read: %s" % (clean(project, 80), clean(e)))
    table = "table of %s (%s, %s): %d entr%s, %s assumed otherwise" % (prov, src["origin"], where(src["file"]), len(tr["windows"]),
                                                                       "y" if len(tr["windows"]) == 1 else "ies", format(tr["window"], ","))
    lead = answers.get("lead") if isinstance(answers.get("lead"), dict) else {}
    ans = lead.get("context_window")
    ans = ans if isinstance(ans, int) and not isinstance(ans, bool) and ans >= 1000 else None
    if ans:
        table = "answer lead.context_window = %s overrides the %s" % (format(ans, ","), table)
    else:
        table += " (the table gives the API's window, the runtime may cap it lower on some plans; the answer lead.context_window overrides it)"
    ids = []
    for role, spec in sorted((answers.get("roles") or {}).items()) if isinstance(answers.get("roles"), dict) else ():
        m = spec.get("model") if isinstance(spec, dict) else None
        if isinstance(m, str) and m.strip() and m.strip() not in ids:
            ids.append(m.strip())
    lead_model, lead_found = ("", "") if ans else lead_session_model(project, conf)  # the answer settles the window of every model: nothing to look up
    unknown = [] if ans else [m for m in ids if P.transcript_window(tr, m)[1] != "model"]
    lead_unknown = bool(lead_model) and P.transcript_window(tr, lead_model)[1] != "model"
    if unknown or lead_unknown:
        said = []
        if unknown:
            said.append("not in the table: %s (their window is only assumed)" % ", ".join(clean(m, 80) for m in unknown))
        if lead_unknown:
            said.append("the lead's own model is not in the table: %s (its window is only assumed, so there is no percentage and no compact advice)" % clean(lead_model, 80))
        return check(name, "warn", table + "; " + "; ".join(said),
                     ["fix: set the answer lead.context_window, or add an entry for the id to the window table of the runtime's definition"])
    if not ids and not ans and not lead_model:
        return check(name, "unknown", table + "; no role names a model id and the lead's own model cannot be determined (%s)" % lead_found)
    lead = "" if ans else ("; the lead's own model %s is in the table" % clean(lead_model, 80) if lead_model else "; the lead's own model cannot be determined (%s)" % lead_found)
    if not ids:
        return check(name, "ok", table + "; no role names a model id (the tiers resolve at dispatch)" + lead)
    return check(name, "ok", table + "; %d model id%s checked" % (len(ids), "" if len(ids) == 1 else "s") + lead)


def check_project_env(project):
    """Only the record is read: the project's own doctor is never run here."""
    name = "project-env"
    if not project:
        return check(name, "unknown", "no project (name one, or run inside its repository): the record belongs to the project")
    fix = ["fix: qargi env check --project %s runs the project's doctor and records the result (it runs the project's code, so it is not part of this command)" % clean(project, 80)]
    rec = os.path.join(PA.state(), "env", project + ".json")
    try:
        with open(rec) as f:
            doc = json.load(f)
    except FileNotFoundError:
        return check(name, "unknown", "never run", fix)
    except (OSError, ValueError) as e:
        return check(name, "unknown", "the record %s cannot be read: %s" % (where(rec), clean(e.__class__.__name__)), fix)
    last = doc.get("check") if isinstance(doc, dict) else None
    if not isinstance(last, dict) or not isinstance(last.get("verdict"), str) or not last["verdict"].strip():
        return check(name, "unknown", "never run", fix)
    when = clean(last.get("time") or "an unknown time", 40)
    head = last.get("head")
    detail = "last env check %s at %s%s" % (clean(last["verdict"], 120), when, " (HEAD %s)" % clean(head, 12) if isinstance(head, str) and head else "")
    good = last["verdict"].strip() == "ENV OK"
    return check(name, "ok" if good else "warn", detail, [] if good else fix)


SETUP_FILES = (("conf", "instances.json"), ("conf", "agents.json"), ("state", "sessions.json"))  # what lib/lib.sh's first load makes when it is missing
AGENT_SECS = 2  # an agent socket that does not answer in this time is taken as one that does not accept
AGENT_MAX = 256 * 1024
FOUND_SHOWN = 6


def missing_setup():
    """Under --managed nothing makes them."""
    base = {"conf": PA.conf(), "state": PA.state()}
    return [os.path.join(base[b], n) for b, n in SETUP_FILES if not os.path.lexists(os.path.join(base[b], n))]


def expand(pattern):
    """* and ? stand for characters of one component."""
    if not any(ch in pattern for ch in "*?["):
        return [pattern]
    return sorted(glob.glob(pattern))


def owned_directory(path):
    """The lead can restore search permission on its own directory, even when its mode is 000."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid()


def checked_walk(top, onerror):
    """Report incomplete walks, including a directory we can list but cannot search."""
    def unlisted(e):
        if os.access(e.filename, os.X_OK) or owned_directory(e.filename):
            onerror(e)

    for d, dirs, files in os.walk(top, onerror=unlisted):
        if os.access(d, os.X_OK):
            yield d, dirs, files
        else:
            dirs.clear()
            if owned_directory(d):
                onerror(PermissionError(errno.EACCES, "no search permission", d))


def checked_paths(patterns, onerror):
    """glob silently loses unreadable directories. A missing search permission matters even for a literal child of our own directory."""
    listings = {}
    unsearchable = set()

    def matches(pattern):
        parent, part = os.path.split(pattern)
        dirs = matches(parent) if any(ch in parent for ch in "*?[") else [parent]
        for d in dirs:
            if not os.access(d, os.X_OK):
                if d not in unsearchable and owned_directory(d):
                    unsearchable.add(d)
                    onerror(PermissionError(errno.EACCES, "no search permission", d))
                continue
            if not any(ch in part for ch in "*?["):
                path = os.path.join(d, part)
                try:
                    os.lstat(path)
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError as e:
                    onerror(e)
                    continue
                yield path
                continue
            if d not in listings:
                try:
                    listings[d] = sorted(os.listdir(d))
                except (FileNotFoundError, NotADirectoryError):
                    listings[d] = []
                except OSError as e:
                    onerror(e)
                    listings[d] = []
            for name in fnmatch.filter(listings[d], part):
                if part.startswith(".") or not name.startswith("."):
                    yield os.path.join(d, name)

    for pattern in patterns:
        yield from matches(pattern)


def exists(path):
    try:
        os.lstat(path)
        return True
    except OSError:
        return False


def readable(path):
    """By its metadata only: the content is never opened."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    return (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode) or stat.S_ISCHR(st.st_mode)) and os.access(path, os.R_OK)


def accepts(path):
    """Closed at once, nothing is sent."""
    try:
        if not stat.S_ISSOCK(os.stat(path).st_mode):
            return False
    except OSError:
        return False
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(AGENT_SECS)
    try:
        s.connect(path)
        return True
    except OSError:
        return False
    finally:
        s.close()


def agent_keys(path):
    """SSH2_AGENTC_REQUEST_IDENTITIES; [] when it is none or does not answer."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(AGENT_SECS)
    try:
        s.connect(path)
        s.sendall(struct.pack(">IB", 1, 11))
        data = b""
        while len(data) < 4 or len(data) < 4 + struct.unpack(">I", data[:4])[0]:
            if len(data) > AGENT_MAX:
                return []
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    except OSError:
        return []
    finally:
        s.close()
    if len(data) < 9 or data[4] != 12:
        return []
    count, off, out = struct.unpack(">I", data[5:9])[0], 9, []
    for _ in range(min(count, 1024)):
        if off + 4 > len(data):
            break
        n = struct.unpack(">I", data[off:off + 4])[0]
        out.append(data[off + 4:off + 4 + n])
        off += 4 + n
        if off + 4 > len(data):
            break
        off += 4 + struct.unpack(">I", data[off:off + 4])[0]       # the comment
    return out


TRUST_MAX = 1 << 20  # lib/marshal_sign.py MAX_FILE is below it
TRUST_REL = ".check-record/allowed_signers"


def trust_file(path, limit):
    """(None, None) when it is absent, (None, why) when it cannot be read: that is never taken as a set that lists nothing."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None, None
    except OSError as e:
        return None, e.strerror or "it cannot be opened"
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "it is not a regular file"
        data = os.read(fd, limit + 1)
    except OSError as e:
        return None, e.strerror or "it cannot be read"
    finally:
        os.close(fd)
    if len(data) > limit:
        return None, "it is larger than %d bytes" % limit
    return data.decode("ascii", "replace"), None


def committed_signers(repo):
    """At HEAD, the local branch tips and their first parents, with replace objects off. What cannot be asked is a problem ("not checked: ...")."""
    import owner_sig as O
    env = dict(os.environ, LC_ALL="C", GIT_NO_REPLACE_OBJECTS="1", GIT_OPTIONAL_LOCKS="0")
    rc, out, err = run(["git", "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads"], cwd=repo, env={"LC_ALL": "C", "GIT_NO_REPLACE_OBJECTS": "1"})
    if rc != 0:
        return [], ["not checked: the branches of the repository %s cannot be listed (%s), so the trust set %s of their commits is unknown"
                    % (repo, clean(err) if rc is None else first_line(err) or "git exited %d" % rc, TRUST_REL)]
    revs = [("HEAD", "HEAD")] + [(ref, oid) for oid, _, ref in (line.partition(" ") for line in out.splitlines()) if oid and ref]
    # The gate trusts the subject's first parent. For a root, cat-file reports "missing" just as for an absent file.
    revs += [(name + "^", rev + "^") for name, rev in revs]
    try:
        r = subprocess.run(["git", "cat-file", "--batch"], input="".join("%s:%s\n" % (rev, TRUST_REL) for _, rev in revs).encode("utf-8", "surrogateescape"),
                           capture_output=True, timeout=PROBE_SECS, cwd=repo, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        return [], ["not checked: git cannot read the trust set %s of the commits of %s (%s)" % (TRUST_REL, repo, e.__class__.__name__)]
    if r.returncode != 0:
        return [], ["not checked: git cannot read the trust set %s of the commits of %s (git cat-file exited %d: %s)"
                    % (TRUST_REL, repo, r.returncode, first_line(r.stderr.decode("utf-8", "replace")) or "no message")]
    data, pos, found, problems, seen = r.stdout, 0, [], [], {}
    for name, _ in revs:
        nl = data.find(b"\n", pos)
        if nl < 0:
            problems.append("not checked: git's answer for the trust set %s of %s ends early" % (TRUST_REL, name))
            break
        head = data[pos:nl].decode("utf-8", "replace").split()
        pos = nl + 1
        if head[-1:] == ["missing"]:
            continue
        if len(head) != 3 or not head[2].isdigit():
            problems.append("not checked: git's answer for the trust set %s of %s cannot be read" % (TRUST_REL, name))
            break
        size = int(head[2])
        body, pos = data[pos:pos + size], pos + size + 1
        source = "%s:%s" % (name, TRUST_REL)
        if head[1] != "blob":
            continue                                   # the gate refuses a trust set that is no file: it trusts no key of it
        if size > TRUST_MAX:
            problems.append("not checked: the trust set %s is larger than %d bytes, so the keys it lists cannot be compared" % (source, TRUST_MAX))
            continue
        if head[0] in seen:
            continue
        seen[head[0]] = source
        found += [(source, b) for b in O._keys_in_text(body.decode("ascii", "replace"))]
    return found, problems


def trust_blobs(ctx, signers):
    """The trust sets of the authority side that the lead could see. One that cannot be read is a problem, never a set that lists nothing."""
    import owner_sig as O
    files = [(signers, O.MAX_SIGNERS)]
    if os.environ.get("CHECK_RECORD_TRUST"):
        files.append((os.path.join(os.path.abspath(os.environ["CHECK_RECORD_TRUST"]), "allowed_signers"), TRUST_MAX))
    if ctx.repo:
        files.append((os.path.join(ctx.repo, TRUST_REL), TRUST_MAX))
    out, problems = [], []
    for f, limit in files:
        t, why = trust_file(f, limit)
        if why:
            problems.append("not checked: the trust set %s cannot be read (%s), so the keys it lists cannot be compared: make it readable, or keep "
                            "every key it may list out of the sandbox" % (f, why))
        out += [(f, b) for b in O._keys_in_text(t or "")]
    if ctx.repo and os.path.isdir(ctx.repo):
        more, why = committed_signers(ctx.repo)
        out += more
        problems += why
    if ctx.seated:
        import paths_doc as D
        p, line = D.projection_signers(ctx)
        if line:
            out += [(p + " (signers_line)", b) for b in O._keys_in_text(line)]
    return out, problems


def marshal_blobs():
    """STATE/marshal/*.signers, and *.suite-signers: the marshal keys of the hosts whose whole-suite runs are accepted."""
    import owner_sig as O
    out = []
    for f in sorted(f for end in O.MARSHAL_SIGNERS for f in glob.glob(os.path.join(glob.escape(PA.state()), "marshal", "*" + end))):
        out += [(f, b) for b in O._keys_in_text(O._small_file(f) or "")]
    return out


def in_trust(blob, trust):
    return next((src for src, b in trust if b == blob), None)


def ssh_public(name):
    import paths_doc as D
    return name.endswith(".pub") or name.startswith("known_hosts") or name in D.SSH_PUBLIC


def listed(d):
    """An absent d is empty; one that cannot be listed gives None and why."""
    try:
        return sorted(os.path.join(d, n) for n in os.listdir(d)), None
    except FileNotFoundError:
        return [], None
    except NotADirectoryError:
        return [], None
    except OSError as e:
        return [], "not checked: %s cannot be listed (%s), so a key in it would be missed: make it listable or keep it out of the sandbox" % (d, e.strerror)


def private_keys(ssh_paths):
    """Those qargi knows of. Only NAME.pub is read for the public half, never a private file; a directory that cannot be listed is a problem."""
    import owner_sig as O
    cands, problems = list(ssh_paths), []
    for d in sorted({os.path.join(PA.state(), "credentials"), os.path.join(PA.conf(), "credentials"), os.path.join(PA.live_conf(), "credentials")}):
        names, why = listed(d)
        cands += names
        if why:
            problems.append(why)
    if os.environ.get("CHECK_RECORD_KEY"):
        cands.append(os.environ["CHECK_RECORD_KEY"])
    out = []
    for c in sorted(set(cands)):
        if c.endswith(".pub") or not os.path.isfile(c) or not os.access(c, os.R_OK):
            continue
        blobs = O._keys_in_text(O._small_file(c + ".pub") or "")
        out.append((c, blobs[0] if blobs else None))
    return out, problems


# The keys of git's configuration that push-credentials asks for, by name: a credential helper, an askpass, an ssh command, an http extra header
# (an Authorization header), a cookie file and a client key or certificate (http.cookiefile, http.sslkey, http.sslcert, http.proxysslkey, each also per address),
# and the addresses whose user information can hold a credential (a remote's url, pushurl and proxy, an http proxy, a url.*.insteadof rewrite).
GIT_CRED_KEYS = (r"^(credential\.helper|credential\..*\.helper|core\.askpass|core\.sshcommand|http\.(.*\.)?(extraheader|cookiefile|sslkey|sslcert|proxysslkey|proxy)"
                 r"|remote\..*\.(url|pushurl|proxy)|url\..*\.(insteadof|pushinsteadof))$")
PROXY_USERINFO = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*://)?([^/?#]*)@")
URL_USERINFO = re.compile(r"^([A-Za-z][A-Za-z0-9+.-]*)://([^/?#]*)@")


def url_credential(url):
    """Any user information of an http(s) or ftp(s) address counts, since a token is given as the user name; the user of an ssh address (git@host)
    does not."""
    m = URL_USERINFO.match(url or "")
    return bool(m) and (":" in m.group(2) or m.group(1).lower() in ("http", "https", "ftp", "ftps"))


def proxy_credential(value):
    """Any user information counts, with a scheme or without."""
    m = PROXY_USERINFO.match(value or "")
    return bool(m) and bool(m.group(1))


def git_credentials(ctx):
    """A line names the key and never a value; an address in a key's name is shown as *. None and why when git cannot be asked."""
    cwd = None
    if ctx.repo:
        if not os.path.isdir(ctx.repo):
            return None, "the repository %s cannot be read, so its configuration cannot be asked: bind it" % ctx.repo
        rc, _, err = run(["git", "rev-parse", "--git-dir"], cwd=ctx.repo, env={"LC_ALL": "C"})
        if rc is None:
            return None, "git does not run here (%s): give the sandbox git" % clean(err)
        if rc != 0:
            return None, ("git does not read the repository %s (git rev-parse exited %d: %s), so the configuration of the repository would be "
                          "skipped: make it one git reads here (its owner, or safe.directory)" % (ctx.repo, rc, first_line(err) or "no message"))
        cwd = ctx.repo
    # in the C locale: a pattern's . matches any byte, where under UTF-8 it skips a byte that is no UTF-8 (a remote named with one would hide its url)
    rc, out, err = run(["git", "config", "--null", "--get-regexp", GIT_CRED_KEYS], cwd=cwd, env={"LC_ALL": "C"})
    if rc is None:
        return None, "git does not run here (%s): give the sandbox git" % clean(err)
    if rc not in (0, 1):
        return None, "git config exited %d (%s): fix git's configuration so that it can be read" % (rc, first_line(err) or "no message")
    found = set()
    for rec in out.split("\0"):
        key, _, value = rec.partition("\n")
        if not key:
            continue
        section, _, rest = key.partition(".")
        sub, _, var = rest.rpartition(".")
        section, var = section.lower(), var.lower()
        named = "%s.*.%s" % (section, var) if sub else "%s.%s" % (section, var)
        if section == "remote":
            if proxy_credential(value) if var == "proxy" else url_credential(value):
                found.add("a credential in remote.%s.%s" % (sub if re.fullmatch(r"[A-Za-z0-9._-]+", sub) else "*", var))
        elif section == "url":
            if url_credential(sub) or url_credential(value):
                found.add("a credential in %s" % named)
        elif section == "http" and var == "proxy":
            if proxy_credential(value):
                found.add("a credential in %s" % named)
        elif section == "http":
            found.add("git's configuration sets %s" % named)
        else:
            found.add("git's configuration names %s" % named)
    return sorted(found), None


def ssh_files(top):
    """By metadata only, never opened. A link to a directory is not followed; a directory that cannot be checked is a problem, since a key below it
    would be missed."""
    out, problems = [], []
    if not os.path.isdir(top):
        return ([top] if os.path.isfile(top) and readable(top) else []), []

    def unlisted(e):
        if not os.access(e.filename, os.X_OK):
            problems.append("not checked: %s has no search permission, so a key in it would be missed: "
                            "make it searchable or keep it out of the sandbox" % e.filename)
            return
        problems.append("not checked: %s cannot be listed (%s), so a key in it would be missed: make it listable or keep it out of the sandbox"
                        % (e.filename, e.strerror))
    for d, dirs, names in checked_walk(top, unlisted):
        for n in sorted(dirs):
            path = os.path.join(d, n)
            if os.path.islink(path) and (os.access(path, os.X_OK) or owned_directory(path)):
                problems.append("not checked: %s is a link to a directory, which this check does not follow, so a key below it would be missed: "
                                "replace the link by the directory, or keep it out of the sandbox" % os.path.join(d, n))
        for n in sorted(names):
            p = os.path.join(d, n)
            if ssh_public(n):
                continue
            if os.path.isfile(p) and readable(p):
                out.append(p)
    return sorted(out), problems


SSH_CONFIG_MAX = 1 << 20
SSH_INCLUDE_DEPTH = 16  # ssh's own bound on nested Include


def ssh_config_path(word, home, user, include_dir):
    """(path or None, why it cannot be resolved). Tokens other than ~, %d, %u, %i, %% and ${NAME} depend on the host or the connection. A relative
    Include lies in ~/.ssh or the system ssh directory."""
    if not include_dir and word.lower() == "none":
        return None, None
    if word == "~" or word.startswith("~/"):
        word = home + word[1:]
    elif word.startswith("~"):
        return None, "it names another user's home"
    out, i = [], 0
    while i < len(word):
        c = word[i]
        if c == "%" and i + 1 < len(word):
            t = word[i + 1]
            if t not in "%dui":
                return None, "the token %%%s depends on the host or the connection" % t
            out.append({"%": "%", "d": home, "u": user, "i": str(os.getuid())}[t])
            i += 2
        elif c == "$" and word[i + 1:i + 2] == "{":
            j = word.find("}", i)
            name = word[i + 2:j] if j > 0 else ""
            if not name or name not in os.environ:
                return None, "the variable ${%s} is not set here" % name
            out.append(os.environ[name])
            i = j + 1
        else:
            out.append(c)
            i += 1
    path = "".join(out)
    if not path.startswith("/"):
        if not include_dir:
            return None, "a relative path depends on the directory ssh runs in"
        path = os.path.join(include_dir, path)
    return os.path.normpath(path), None


def ssh_identities(home, sysroot):
    """The configuration is read once for all four checks."""
    import shlex
    if not home:
        return [], [], [], []  # owner-keys and agent-sockets already report the unresolved home
    top = os.path.join(home, ".ssh")
    system = os.path.join(sysroot, "etc/ssh")
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        user = os.environ.get("USER") or str(os.getuid())
    files, file_errors = ssh_files(top)
    agents, agent_errors, problems, seen = [], [], [], set()
    errors_for = {"identityfile": file_errors, "identityagent": agent_errors, "include": problems}

    def unlisted(e):
        problems.append("not checked: ssh configuration directory %s cannot be listed (%s)" % (e.filename, e.strerror))

    def read(cfg, depth, base):
        real = (os.path.realpath(cfg), base)
        if real in seen or depth > SSH_INCLUDE_DEPTH:
            return
        seen.add(real)
        try:
            fd = os.open(cfg, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except FileNotFoundError:
            return
        except OSError as e:
            problems.append("not checked: the ssh configuration %s cannot be read (%s), so its keys and agents are unknown" % (cfg, e.strerror))
            return
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                problems.append("not checked: the ssh configuration %s is not a regular file, so its keys and agents are unknown" % cfg)
                return
            data = os.read(fd, SSH_CONFIG_MAX + 1)
        except OSError as e:
            problems.append("not checked: the ssh configuration %s cannot be read (%s), so its keys and agents are unknown" % (cfg, e.strerror))
            return
        finally:
            os.close(fd)
        if len(data) > SSH_CONFIG_MAX:
            problems.append("not checked: the ssh configuration %s is larger than %d bytes, so its keys and agents are unknown" % (cfg, SSH_CONFIG_MAX))
            return
        for line in data.decode("utf-8", "surrogateescape").splitlines():
            m = re.match(r"^\s*([A-Za-z]+)(?:\s*=\s*|\s+)(.*?)\s*$", line)
            if not m or m.group(1).lower() not in errors_for:
                continue
            key = m.group(1).lower()
            errors = errors_for[key]
            try:
                args = shlex.split(m.group(2), comments=True)
            except ValueError:
                errors.append("not checked: a line %s of the ssh configuration %s cannot be read" % (m.group(1), cfg))
                continue
            for arg in args if key == "include" else args[:1]:
                if key == "identityagent":
                    if arg == "SSH_AUTH_SOCK":
                        continue  # already checked directly
                    if re.fullmatch(r"\$[A-Za-z_][A-Za-z0-9_]*", arg):
                        arg = "${%s}" % arg[1:]
                path, why = ssh_config_path(arg, home, user, base if key == "include" else None)
                if path and path.startswith("/etc/ssh/"):
                    path = os.path.join(sysroot, path.lstrip("/"))
                if why:
                    errors.append("not checked: %s %s of the ssh configuration %s cannot be resolved here (%s)" % (m.group(1), clean(arg), cfg, why))
                elif path and key == "include":
                    for f in checked_paths([path], unlisted):
                        read(f, depth + 1, base)
                elif path and key == "identityagent":
                    agents.append(path)
                elif path and not path.endswith(".pub") and path != top and not path.startswith(top.rstrip("/") + "/") and os.path.isfile(path) and readable(path):
                    files.append(path)
    if os.access(top, os.X_OK):
        read(os.path.join(top, "config"), 0, top)
    elif owned_directory(top):
        agent_errors.append("not checked: %s has no search permission, so the agents named by the user's ssh configuration are unknown" % top)
    read(os.path.join(system, "ssh_config"), 0, system)
    return sorted(set(files)), sorted(set(agents)), file_errors + problems, agent_errors + problems


def overflow_uid():
    """For an owner that a user namespace does not map."""
    try:
        with open("/proc/sys/kernel/overflowuid") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 65534


UNMAPPED = ("; uid %d is the overflow uid, the owner a user namespace shows for a uid it does not map: in an unprivileged user namespace root's "
            "files are never uid 0, so the check cannot pass there; the sandbox must show root's files as uid 0 (no user namespace, or one whose map "
            "a privileged helper made with root in it)")


def owner_signers_problem(path, sysroot, root_uid, fallback):
    """None when it is the protected one and no one the lead can act as can rewrite it."""
    if fallback:
        return "the owner signers file is the fallback %s of the qargi home, which this user can rewrite (no %s)" % (path, os.path.join(sysroot, "etc/qargi/owner_signers"))
    walk, cur = [path], os.path.dirname(path)
    top = os.path.normpath(sysroot)
    while True:
        walk.append(cur)
        if cur == top or cur == os.path.dirname(cur):
            break
        cur = os.path.dirname(cur)
    for p in walk:
        try:
            st = os.lstat(p)
        except OSError:
            return "%s cannot be read" % p
        if stat.S_ISLNK(st.st_mode):
            return "%s is a symbolic link" % p
        if st.st_uid != root_uid or st.st_mode & 0o022:
            hint = UNMAPPED % st.st_uid if st.st_uid != root_uid and st.st_uid == overflow_uid() else ""
            return "%s is %s by uid %d with mode %03o: it must be root's and not writable by group or others%s" % (
                p, "a directory" if stat.S_ISDIR(st.st_mode) else "a file", st.st_uid, st.st_mode & 0o777, hint)
    if os.geteuid() != root_uid and any(os.access(p, os.W_OK) for p in walk):
        return "this user can write %s" % next(p for p in walk if os.access(p, os.W_OK))
    return None


def managed_checks(ctx, sysroot="/", root_uid=0):
    import paths_doc as D
    out = []
    entries = D.forbidden(ctx, sysroot)
    by_id = {f["id"]: f for f in entries}
    ssh_paths, agents, key_errors, agent_errors = ssh_identities(D.home_dir(), sysroot)
    signers_entry = by_id["owner-signers-writable"]["paths"][0]
    fallback = not signers_entry.startswith(os.path.join(os.path.normpath(sysroot), "etc", "qargi") + os.sep)
    for f in entries:
        fid, found = f["id"], []
        unlisted = []

        def cannot_list(e):
            unlisted.append("not checked: %s cannot be listed (%s)" % (e.filename, e.strerror))

        if f["unresolved"]:  # a check of nothing shows nothing
            found.append("not checked: " + f["unresolved"])
        set_vars = [v for v in f["env"] if os.environ.get(v)]
        found += ["%s is set" % v for v in set_vars]
        if fid in ("authority-store", "credentials-directory"):
            found += ["%s can be reached" % p for pat in f["paths"] for p in expand(pat) if exists(p)]
        elif fid in ("push-credentials", "hosting-login", "cloud-keys"):
            found += ["%s can be read" % p for pat in f["paths"] for p in expand(pat) if readable(p)]
            found += ["%s accepts a connection" % p for pat in f["paths"] for p in expand(pat) if accepts(p)]  # git's credential cache
            if fid == "push-credentials":
                found += ["a credential in %s" % v for v in D.PROXY_ENV if proxy_credential(os.environ.get(v))]
                creds, why = git_credentials(ctx)
                if creds is None:
                    found.append("not checked: git's configuration cannot be asked: " + why)
                found += creds or []
        elif fid == "owner-keys":
            found += key_errors + ["%s can be read" % p for p in ssh_paths]
        elif fid == "security-key-device":
            for p in checked_paths(f["paths"], cannot_list):
                if os.path.isdir(p):
                    for d, _, files in checked_walk(p, cannot_list):
                        found += ["%s can be read" % os.path.join(d, n) for n in sorted(files) if readable(os.path.join(d, n))]
                elif readable(p):
                    found.append("%s can be read" % p)
        elif fid == "agent-sockets":
            sockets = [*checked_paths(f["paths"], cannot_list), *agents]
            found += agent_errors + ["%s accepts a connection" % p for p in dict.fromkeys(sockets) if accepts(p)]
        elif fid == "broker-key-agent":
            trust, problems = trust_blobs(ctx, signers_entry)
            found += problems + agent_errors
            socks = [os.environ["SSH_AUTH_SOCK"]] if os.environ.get("SSH_AUTH_SOCK") else []
            socks += agents
            socks += checked_paths((os.path.join(sysroot, rel) for rel in D.SSH_AGENT_SOCKETS), cannot_list)
            for sock in dict.fromkeys(socks):
                for blob in agent_keys(sock):
                    src = in_trust(blob, trust)
                    if src:
                        found.append("the agent %s offers a key that %s lists" % (sock, src))
        elif fid == "trusted-signing-keys":  # R101 check 4
            (trust, problems), marshal = trust_blobs(ctx, signers_entry), marshal_blobs()
            found += problems
            grantee_top = os.path.join(os.path.normpath(PA.state()), "credentials")
            keys, problems = private_keys(ssh_paths)
            found += key_errors + problems
            for key, blob in keys:
                if blob is None:                     # a key that cannot be compared is never taken as one no trust set lists
                    found.append("%s can be read and has no public half %s.pub to compare with the trust sets" % (key, os.path.basename(key)))
                src = in_trust(blob, trust) if blob else None
                if src:
                    found.append("%s can be read and its public half is in %s" % (key, src))
                base = os.path.basename(key)
                msrc = in_trust(blob, marshal) if blob else None
                if base.startswith("marshal_") or msrc:
                    found.append("%s can be read and is a marshal key%s" % (key, " (its public half is in %s)" % msrc if msrc else ""))
                if base.startswith("grantee_") and os.path.dirname(os.path.normpath(key)) != grantee_top:
                    found.append("%s can be read and is a grantee key outside the credentials of the state root (%s)" % (key, grantee_top))
        elif fid == "owner-signers-writable":
            why = owner_signers_problem(signers_entry, sysroot, root_uid, fallback)
            if why:
                found.append(why)
        qual = f["qualification"]
        name = "managed:" + fid
        if found or unlisted:
            shown = found[:FOUND_SHOWN] + (["and %d more" % (len(found) - FOUND_SHOWN)] if len(found) > FOUND_SHOWN else [])
            fix = ["fix: the supervising layer keeps it out of the lead's sandbox (%s); a lead does not fix it itself" % (qual or "a guard rail of lead-seat R101")]
            if unlisted or any(x.startswith("not checked: ") for x in found):
                fix.append("fix: give what the words after 'not checked' name, so that the check is made: a check that cannot be made never passes")
            detail = "\n".join(unlisted + (["; ".join(shown)] if shown else []))
            out.append(dict(check(name, "fail", detail, fix), qualification=qual))
        else:
            out.append(dict(check(name, "ok", f["description"]), qualification=qual))
    return out


def managed(project, as_json, strict, sysroot="/", root_uid=0):
    import paths_doc as D
    gone = missing_setup()
    if gone:
        print("qargi doctor: --managed refused: the setup files %s are missing; under --managed nothing is created, so provide them before the sandbox "
              "binds the configuration read only (qargi paths lists them as must_exist); nothing was checked" % ", ".join(gone), file=sys.stderr)
        return 1
    try:
        ctx = D.context(project or None)
    except D.Refused as e:
        print("qargi doctor: --managed: %s" % e, file=sys.stderr)
        return 1
    checks = managed_checks(ctx, sysroot, root_uid)
    failing = [c["name"][len("managed:"):] for c in checks if c["status"] == "fail"]
    code = 1 if failing else 0
    if as_json:
        print(json.dumps({"project": project or None, "managed": True, "checks": checks, "failing": failing, "warnings": 0, "failures": len(failing),
                          "strict": strict, "exit": code}, indent=2))
    else:
        lines = []
        for c in checks:
            sep = "\n" if c["name"] in ("managed:security-key-device", "managed:agent-sockets") and c["detail"].startswith("not checked: ") else " "
            lines.append("%s  %s%s:%s%s" % (c["status"], c["name"], " (%s)" % c["qualification"] if c["status"] == "fail" and c["qualification"] else "", sep, c["detail"]))
            lines += ["    " + x for x in c["fix"]]
        lines.append("managed: %d of %d checks fail%s" % (len(failing), len(checks), ": " + ", ".join(failing) if failing else ""))
        print("\n".join(lines))
    return code


def check_client_version(project):
    """A project's runtimes are asked by the program its runs start; without a project a shipped runtime by the first one on PATH. A library
    runtime's command runs only at dispatch, so it is not asked."""
    import provider as P
    if project:
        try:
            primary, extras = P.local_runtimes_of(project)
        except P.ProviderError:
            return []  # member-sandbox names why
        names = list(dict.fromkeys([primary, *extras]))
        root = None
    else:
        names, root = P.names(root=P.PROVIDERS), P.PROVIDERS
    rows = []
    for name in names:
        try:
            q = P.client_qualification(name, "local", root=root, project=project or None)
        except P.ProviderError:
            continue                                     # a runtime that serves no local surface, or a definition other rows report
        if q is None or (not project and q["state"] == "not-found"):
            continue
        status, detail, fix = P.client_row(q)
        rows.append(check("client-version", status, clean(detail, 600), fix))
    return rows


def project_of(arg):
    """None when there is none. A named one that is not stored is a usage error."""
    if arg:
        if not os.path.isfile(os.path.join(PA.conf(), "projects", arg + ".json")) or "/" in arg:
            return False
        return arg
    import help as H
    return H.infer_project()


def render(checks):
    lines = []
    for c in checks:
        lines.append("%s  %s: %s" % (c["status"], c["name"], c["detail"]))
        lines += ["    " + f for f in c["fix"]]
    return "\n".join(lines)


def report(checks, as_json, strict, head):
    """The exit status: 1 on a failure, or with --strict on a warning."""
    warns = sum(1 for c in checks if c["status"] == "warn")
    fails = sum(1 for c in checks if c["status"] == "fail")
    code = 1 if fails or (strict and warns) else 0
    if as_json:
        print(json.dumps({**head, "checks": checks, "warnings": warns, "failures": fails, "strict": strict, "exit": code}, indent=2))
    else:
        print(render(checks))
    return code


def main(argv, sysroot="/", root_uid=0):
    """sysroot and root_uid are for a test of --managed."""
    as_json = strict = as_managed = as_stored = False
    names = []
    argv = list(argv)
    while argv:
        a = argv.pop(0)
        if a == "--project":
            if not argv:
                print("qargi doctor: --project needs a value\n%s" % USAGE, file=sys.stderr)
                return 2
            names.append(argv.pop(0))
        elif a == "--json":
            as_json = True
        elif a == "--strict":
            strict = True
        elif a == "--managed":
            as_managed = True
        elif a == "--stored":
            as_stored = True
        elif a.startswith("-"):
            print("qargi doctor: unknown option %s\n%s" % (a, USAGE), file=sys.stderr)
            return 2
        else:
            names.append(a)
    if len(names) > 1:
        print(USAGE, file=sys.stderr)
        return 2
    if as_stored:
        if names or as_managed:
            print("qargi doctor: --stored checks every stored project: it takes no project and no --managed\n%s" % USAGE, file=sys.stderr)
            return 2
        return stored(as_json, strict)
    project = project_of(names[0] if names else None)
    if project is False:
        print("qargi doctor: no stored project '%s'" % names[0], file=sys.stderr)
        return 2
    if as_managed:
        return managed(project, as_json, strict, sysroot, root_uid)
    checks = [check_remove_ipc(), check_guard(), check_answers(project), check_members(project), check_instances(project), check_user_agents(), check_shm(),
              check_tools(), check_git(), check_gitleaks(), check_owner_sk(), *check_sandbox(), *check_task_check(project), *check_member_sandbox(project), check_install(), check_window_source(project), check_verify_environment(project), check_project_env(project)]
    checks += check_client_version(project)
    return report(checks, as_json, strict, {"project": project or None})


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

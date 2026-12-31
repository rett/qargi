"""Member views on the gate's bwrap engine.

view() takes a trusted registry row (local_run.registry_line), never a run
directory to read policy from. argv() describes the actual bwrap invocation.
run(row, script) runs a per-call shell. For a process pass an argv list,
shape="process", the runtime's dispatch.sandbox and optionally its env_pass
and planned home. probe() and leak_check() return (ok, reason).
"""
import errno
import fcntl
import json
import os
import pwd
import struct
import subprocess
import sys
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gate_sandbox as gate
import member_policy
import paths
import paths_doc
import provider

POLICY = json.loads((HERE / "member-sandbox.json").read_text())
SHIPPED = member_policy.shipped()
Refused = gate.Refused
PROFILE = {"unshare": POLICY["unshare"]}
ERRORS = (Refused, OSError, ValueError, TypeError, RuntimeError)
ALLOCATION_WAIT = 10
COMMAND_DIR = "/tmp/.qargi-bin"


def _directory_lock(fd, command, kind):
    # Linux struct flock starts with short l_type. Zero the rest (SEEK_SET,
    # from byte zero to EOF, pid zero for an open-file-description lock),
    # including padding on both 32-bit and 64-bit hosts.
    record = struct.pack("h", kind).ljust(64, b"\0")
    return struct.unpack_from("h", fcntl.fcntl(fd, command, record))[0]


def check_binds(paths, protected, home=None):
    """Keep the gate's host paths out of member diagnostics."""
    try:
        gate.check_bind_paths({"binds": [{"path": p} for p in paths]}, home, protected)
    except Refused:
        raise Refused("member bind conflicts with a protected path") from None


def _reservations(current=None, *, expected_tmp=None, tick=None):
    try:
        parents, runs, tmps = paths_doc.sandbox_run_roots(current, expected_tmp=expected_tmp, tick=tick)
        scratch = set()
        for p in parents:
            if tick:
                tick()
            scratch.add((p, os.path.realpath(p)))
        if any(real == "/" for _, real in scratch) or "/" in runs or "/" in tmps:
            raise ValueError("cannot hide the filesystem root")
        return frozenset(scratch), runs, tmps
    except (OSError, ValueError):
        raise Refused("cannot resolve the run registry for the member sandbox") from None


@dataclass
class View:
    home: str
    xdg_runtime_dir: str
    protected: list  # Mount candidates. Bind and host checks still need every registered path.
    no_bind: list
    modes: dict
    logins: list
    foreign_tmps: list
    clone: str = "/"
    binds: dict = field(default_factory=dict)
    data: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)
    run: str | None = None
    qargi: str | None = None
    tmp: str | None = None
    scratch: frozenset = frozenset()
    checkouts: frozenset = frozenset()
    repo: str | None = None
    private_files: set = field(default_factory=set)
    per_call_row: dict | None = None

    def hold_directories(self, stack, *, refresh_source=None):
        """Hand off from prepare's shared flock to live directory locks."""
        if self.run is None:
            # A doctor probe can precede the state directory. It restores
            # no member directories and must not block concurrent prepares.
            if any(os.path.isdir(p) for p in self.binds):
                raise Refused("unexpected directory bind in sandbox probe")
            return
        state = os.open(paths.state(), os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            deadline = time.monotonic() + ALLOCATION_WAIT
            while True:
                try:
                    fcntl.flock(state, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise Refused("member allocation busy; retry after preparation finishes") from None
                    time.sleep(0.05)
            # A prepare can register after view() and before this point.
            # Check the final binds, including any added by the launcher.
            if not os.path.samestat(os.fstat(state), os.lstat(paths.state())):
                raise Refused("member state changed during launch")
            scratch, runs, tmps = _reservations(self.run, expected_tmp=self.tmp)
            roots = _roots(self.run)
            _, checkouts = _projects(roots["CONF"])
            if self.repo:
                checkouts.extend(_path_forms([self.repo]))
            # Refresh omits the member mounts. Still protect its allocation,
            # and check every added mount against every checkout and run.
            mounts = {*self.binds, self.run, self.tmp}
            check_binds(mounts, runs + tmps + checkouts)
            logins = _login_paths(roots)
            check_binds(mounts - {refresh_source}, logins)
            # Only the selected configuration files and resolver deliberately
            # cross private masks. No directory or writable bind is exempt.
            private = {p for p in self.private_files if self.binds.get(p) == "ro"
                       and os.path.realpath(p) == p and os.path.isfile(p)}
            check_binds(mounts - private, _site_paths(roots, [], []))
            if scratch != self.scratch or frozenset(checkouts) != self.checkouts or set(logins) != set(self.logins):
                raise Refused("member sandbox masks changed during preparation; retry launch")
            masks = set(gate._tmpfs_targets(self))
            # A mask lies at the real path. The registered name of a TMP or checkout can hold a link.
            if any(not _covered(os.path.realpath(p), masks) and os.path.exists(p) for p in runs + tmps + checkouts):
                raise Refused("member sandbox masks changed during preparation; retry launch")
            self._lock_mounts(stack)
        finally:
            os.close(state)

    def _lock_mounts(self, stack):
        # A live mount survives a rename or a change to the tool settings.
        # Hold the actual directories through child exit, never in the child.
        for path in self.binds:
            if not os.path.isdir(path):
                continue
            fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            _directory_lock(fd, fcntl.F_OFD_SETLK, fcntl.F_RDLCK)

    def check_tmps(self):
        """The mounts after the masks must not restore another run's TMP."""
        check_binds(self.binds, self.foreign_tmps)

    def check_logins(self, paths):
        """No host bind may undo a login mask, even inside an otherwise allowed root."""
        check_binds(paths, self.logins)


def _modes(shape, runtime):
    if shape == "per_call" and runtime is None:
        return POLICY["per_call"].copy()
    allowed = POLICY["process"]["runtime"]
    if (shape != "process" or not isinstance(runtime, dict) or runtime.keys() != allowed.keys()
            or any(runtime[k] not in values for k, values in allowed.items())):
        raise Refused("invalid member sandbox shape or runtime declaration")
    return dict(runtime, stdin=POLICY["process"]["stdin"])


def _directory(path):
    if not paths_doc.is_abs_normal(path) or path == "/" or os.path.realpath(path) != path or not os.path.isdir(path):
        raise Refused("expected an absolute, unlinked sandbox directory")
    return path


def _registered(conf, invalid=None):
    """The answers and the (project, setting, path) of every registered checkout.
    An unreadable answer could name a checkout outside any hidden area. A checkout that is no absolute path is refused, or, when
    invalid is a list, put there as (project, setting) and left out, for the lead's listing."""
    directory = Path(conf, "projects")
    answers, checkouts = {}, []
    if directory.exists():
        for file in sorted(directory.iterdir()):
            if file.suffix != ".json":
                continue
            if not file.is_file() or file.resolve() != file:
                raise Refused("invalid project answers file")
            doc = json.loads(file.read_text())
            if not isinstance(doc, dict):
                raise Refused("invalid project answers")
            answers[file.stem] = doc
            for name in POLICY["checkouts"]:
                group, key = name.split(".")
                section = doc.get(group, {})
                if not isinstance(section, dict):
                    raise Refused("invalid checkout settings")
                value = section.get(key)
                if value is None or value == "":
                    continue
                if not isinstance(value, str) or not os.path.isabs(os.path.expanduser(value)):
                    if invalid is None:
                        raise Refused("invalid checkout directory")
                    invalid.append((file.stem, name))
                    continue
                checkouts.append((file.stem, name, os.path.expanduser(value)))
    return answers, checkouts


def _projects(conf):
    answers, checkouts = _registered(conf)
    # Preserve the filesystem interpretation of link/.. before the gate
    # normalises paths. Keep the lexical name and the final entry too.
    return answers, _path_forms(path for _, _, path in checkouts)


def _roots(run):
    # The paths document normalises HOME lexically. A mount must follow
    # links before processing a subsequent .. component.
    home = os.path.expanduser("~")
    if not os.path.isabs(home):
        raise Refused("cannot resolve HOME")
    home = os.path.realpath(home, strict=True)
    try:
        passwd = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        passwd = home
    return dict(HOME=home, PASSWD_HOME=passwd, CONF=os.path.realpath(paths.conf()), STATE=os.path.realpath(paths.state()),
                AUTH=paths_doc.auth_root() or "", SCR=os.path.dirname(run), XDG_RUNTIME_DIR=os.environ.get("XDG_RUNTIME_DIR", ""))


def allocation_roots():
    """Only unconditional masks shared by both shapes across invocations.
    HOME can change between calls. The account home is masked independently.
    A scratch parent learned from the registry is too late for a live box.
    """
    roots = [p for p in POLICY["hide"] if p.startswith("/")]
    try:
        home = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        home = None
    if home and os.path.isabs(home) and "{PASSWD_HOME}" in POLICY["hide"]:
        roots.append(home)
    for path in roots:
        if os.path.isdir(path):
            real = os.path.realpath(path, strict=True)
            if real != "/" and not paths_doc.below(real, "/proc") and (
                    not paths_doc.below(real, "/dev") or paths_doc.below(real, "/dev/shm")):
                yield real


def allocation_exclusions(scratch, parent):
    """Check existing parents before mktemp and again at allocation. A shared
    parent is fine. Only the new children must be disjoint from every bind.
    """
    locations = [("--scratch", scratch)]
    if parent is not None:
        locations.append(("QARGI_RUN_TMP", parent))
    masks = tuple(allocation_roots())
    for option, directory in locations:
        if not any(paths_doc.below(directory, root) for root in masks):
            raise Refused(f"unsafe {option} {directory}: outside permanent member sandbox masks. "
                          "Use the account home, /tmp, /var/tmp or /dev/shm where the runtime permits it")
    scratch_masks, runs, tmps = _reservations()
    # Every run directory is restored whole, even for a read-only member.
    # A tool bind restored after the masks also exposes any new descendants.
    excluded = set(runs + tmps)
    installed = paths.installed_tool_root()
    if installed:
        excluded.add(installed)
    roots = _roots("")
    answers, checkouts = _projects(roots["CONF"])
    excluded.update(_path_forms(_site_paths(roots, checkouts, _login_paths(roots))))
    for answer in answers.values():
        sandbox = answer.get("sandbox", {})
        member = sandbox.get("member", {}) if isinstance(sandbox, dict) else None
        tools = member.get("binds", []) if isinstance(member, dict) else None
        if not isinstance(tools, list) or not all(isinstance(p, str) for p in tools):
            raise Refused("invalid sandbox.member.binds")
        excluded.update(_path_forms(os.path.expanduser(p) for p in tools))
    for path in excluded:
        for option, directory in locations:
            if paths_doc.below(directory, path):
                raise Refused(f"unsafe {option} {directory}: inside a member RUN, TMP, tool bind or protected path")
    # Check the actual directories too, including renamed mounts. Query
    # without taking a write lock so concurrent prepares never contend.
    checked = set()
    for _, directory in locations:
        while directory != "/" and directory not in checked:
            checked.add(directory)
            fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                if _directory_lock(fd, fcntl.F_OFD_GETLK, fcntl.F_WRLCK) != fcntl.F_UNLCK:
                    raise Refused(f"unsafe allocation under a locked directory (possible active member bind) {directory}")
            finally:
                os.close(fd)
            directory = os.path.dirname(directory)
    # Children of past scratch parents are fine. Never allocate a root
    # that would itself contain one of those parents, even an absent one.
    return excluded, {path for pair in scratch_masks for path in pair}


def _config_logins(roots):
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    cfg = xdg if os.path.isabs(xdg) else os.path.join(roots["HOME"], ".config")
    return [os.path.join(cfg, d) for d in SHIPPED.config_dirs]


def _login_paths(roots):
    """Protect both default homes as well as the locations selected by the lead's environment."""
    entries = SHIPPED.homes + [".config/" + d for d in SHIPPED.config_dirs]
    homes = [os.path.join(roots[h], d) for h in ("HOME", "PASSWD_HOME") for d in entries]
    configured = [os.environ[n] for n in SHIPPED.home_env if os.environ.get(n)]
    return _path_forms(homes + configured + _config_logins(roots))


def _path_forms(paths):
    # Anchor relative paths without abspath, which would collapse link/..
    # first. Keep the entry in its real parent even if it too is a link.
    forms = []
    for path in paths:
        if not os.path.isabs(path):
            path = os.path.join(os.getcwd(), path)
        parent, entry = os.path.split(path.rstrip("/"))
        forms.append(paths_doc.norm(path))
        if entry not in ("", ".", ".."):
            forms.append(os.path.join(os.path.realpath(parent), entry))
        forms.append(os.path.realpath(path))
    return list(dict.fromkeys(forms))


def _covered(path, masks):
    """Look up ancestors instead of scanning the mask list for every registration."""
    while path != "/":
        if path in masks:
            return True
        path = os.path.dirname(path)
    return False


def _mask_problem(path, masks):
    """Why no mask hides this path, without naming it, or None. An absent path needs none."""
    try:
        target = os.path.realpath(path, strict=True)
    except FileNotFoundError:
        return None
    except OSError as e:
        return "cannot be resolved (%s)" % errno.errorcode.get(e.errno, "unknown error")
    # The gate masks directories. A file needs a masked ancestor.
    if _covered(target, masks):
        return None
    return "is a directory the sandbox cannot hide" if os.path.isdir(target) else "is not a directory"


def _site_paths(roots, checkouts, logins):
    # Scratch is a mask shared by allocations. Keep independent protections
    # even when a checkout or another private site coincides with scratch.
    private = [p.format(**roots) for p in POLICY["protect"] if p != "{SCR}"]
    return gate.protected_paths(key_file=os.environ.get("CHECK_RECORD_KEY"), ledger=os.environ.get("GATE_LEDGER"),
                                state_dirs=private + logins + checkouts)


def _masked(roots, modes, checkouts, repo=None, *, tick=None):
    """The view, its masks and the other runs it reserves, before _base requires a mask over each reservation."""
    hidden = [p.format(**roots) for p in POLICY["hide"]]
    logins = _login_paths(roots)
    if repo:
        checkouts = checkouts + _path_forms([repo])
    scratch, runs, foreign = _reservations(roots.get("RUN"), expected_tmp=roots.get("TMP"), tick=tick)
    protected = _site_paths(roots, checkouts, logins)
    parents = sorted({path for pair in scratch for path in pair})
    if roots.get("RUN"):
        own = (roots["RUN"], roots["TMP"])
        check_binds(own, protected + runs)
        if any(paths_doc.below(p, d) for p in parents for d in own):
            raise Refused("run or TMP contains a protected path")
        protected.append(roots["SCR"])
    no_bind = list(dict.fromkeys(protected + parents + runs))
    registered = {real for _, real in scratch} | set(runs + foreign)
    if any(os.path.realpath(p) == "/" for p in hidden + protected):
        raise Refused("cannot hide the filesystem root")
    box = View(roots["HOME"], roots["XDG_RUNTIME_DIR"], hidden + protected, no_bind, modes, logins, foreign,
               run=roots.get("RUN"), tmp=roots.get("TMP"), scratch=scratch, repo=repo, checkouts=frozenset(checkouts))
    # The gate compares mount candidates pairwise. Most runs share a scratch
    # parent or keep TMP under an area the gate already hides.
    masks = set(gate._tmpfs_targets(box))
    for path in sorted(registered):  # ancestors before descendants
        if tick:
            tick()
        if not _covered(path, masks):
            box.protected.append(path)
            if os.path.isdir(path):
                masks.add(path)
    masks = set(gate._tmpfs_targets(box))
    return box, masks, runs


def _base(roots, modes, checkouts, repo=None, *, tick=None):
    box, masks, runs = _masked(roots, modes, checkouts, repo, tick=tick)
    # A member reads this refusal. Name the kind of path, never the path or its project.
    for kind, reserved in (("shipped login", box.logins), ("path reserved by another run", box.foreign_tmps + runs),
                           ("registered checkout", sorted(box.checkouts))):
        for path in reserved:
            if tick:
                tick()
            problem = _mask_problem(path, masks)
            if problem:
                raise Refused(f"cannot hide a {kind}: it {problem}")
    for p in POLICY["empty"]:
        box.data[p.format(**roots)] = "{}"
    if modes["net"] == "host":
        resolver = os.path.realpath(POLICY["resolver"])
        if gate.inside(resolver, "/run"):
            box.check_logins([resolver])
            box.binds[resolver] = "ro"
            box.private_files.add(resolver)
    return box


def _environment(roots, member, passed, home):
    run, tmp = roots["RUN"], roots["TMP"]
    fixed = {k: v.format(**roots) for k, v in POLICY["env"].items()}
    names = member["env_pass"]
    if not isinstance(names, list) or len(names) > gate.MAX_PASS or not isinstance(passed, (list, tuple)):
        raise Refused("invalid sandbox.member.env_pass or dispatch.env_pass")
    from conformance.review import SECRET_NAME
    import local_run
    extra = []
    if home is not None:
        if (not isinstance(home, dict) or not paths_doc.is_abs_normal(home.get("path"))
                or not gate.inside(home["path"], run + "/home")):
            raise Refused("invalid runtime home")
        extra.append(home.get("env"))
    seen = set(fixed).union(provider.HOME_ENV_SET)
    for n in names + list(passed) + extra:
        if (not isinstance(n, str) or not gate.ENV_NAME_RE.fullmatch(n) or provider.env_pass_problem(n)
                or n in gate.FORBIDDEN_NAMES or n.startswith(gate.FORBIDDEN_PREFIXES) or n in POLICY["never"]
                or n in seen or (n in names and SECRET_NAME.search(n.upper()))):
            raise Refused("forbidden member environment name")
        seen.add(n)
    return local_run.child_env(run, tmp, names + list(passed), home) | fixed


def _tools(box, roots, tools, *, bind=True):
    """Protect both homes, including credentials even below an otherwise permitted tool directory."""
    homes = {roots["HOME"], roots["PASSWD_HOME"]}
    protected = box.no_bind + [roots["TMP"], "/proc"]
    protected.extend(os.path.join(h, d) for h in homes for d in POLICY["private"])
    for tool in tools:
        if not isinstance(tool, str):
            raise Refused("invalid member bind")
        tool = os.path.expanduser(tool)
        if tool in gate.SHARED_TMP or (paths_doc.below(tool, "/dev") and not gate.inside(tool, "/dev/shm")):
            raise Refused("invalid member tool directory")
        for h in homes:
            check_binds([tool], protected, h)
        tool = _directory(tool)
        if bind:
            box.binds[tool] = POLICY["tool"]


def _install(box, roots, record):
    # install.sh records pwd -P in both link and copy mode. Check the
    # spelling before installed_tool_root() can resolve a relative path or
    # follow a link into an unrelated directory.
    try:
        data = json.loads(Path(record).read_text())
    except (OSError, ValueError) as e:
        raise Refused("invalid tool install record") from e
    root = data.get("tool_root") if isinstance(data, dict) else None
    if (not paths_doc.is_abs_normal(root) or os.pathsep in root or not root.isprintable()
            or root != paths.installed_tool_root()):
        raise Refused("invalid tool install record")
    # Validate even a visible installation, already read-only on /.
    hidden = any(paths_doc.below(root, p) for p in gate.hidden_areas(box))
    _tools(box, roots, [root], bind=hidden)
    command = root + "/bin/qargi"
    if os.path.realpath(command) != command:
        raise Refused("linked installed command or directory")
    # A directory-only development record supplies a tool bind but no
    # command. An install.sh record must supply its executable.
    if "source" not in data and not os.path.lexists(command):
        return
    if not os.path.isfile(command) or not os.access(command, os.X_OK):
        raise Refused("invalid installed qargi executable")
    box.qargi = command
    box.env["PATH"] = COMMAND_DIR + os.pathsep + box.env["PATH"]


def view(run_record, shape, runtime_sandbox=None, *, env_pass=(), home=None, executable=None):
    """Resolve mounts and the child environment. No fallback to the run's own files."""
    box = _view(run_record, shape, runtime_sandbox, env_pass, home, executable)
    box.check_tmps()
    return box


def _view(run_record, shape, runtime_sandbox=None, env_pass=(), home=None, executable=None, *, tick=None):
    if not isinstance(run_record, dict) or "closed" in run_record or "cleaned" in run_record:
        raise Refused("expected an open registry row")
    run = _directory(run_record.get("run"))
    tmp = _directory(run_record.get("tmpdir"))
    role, project = run_record.get("class"), run_record.get("project")
    if role not in ("write", "read-only") or not isinstance(project, str) or not paths_doc.PROJECT_RE.fullmatch(project):
        raise Refused("invalid registry class or project")
    modes = _modes(shape, runtime_sandbox)
    if shape != "process" and (env_pass or home is not None or executable):
        raise Refused("runtime options require a process sandbox")
    roots = dict(_roots(run), RUN=run, TMP=tmp, project=project)
    answers, checkouts = _projects(roots["CONF"])
    if project not in answers:
        raise Refused("no project answers for this run")
    sandbox = answers[project].get("sandbox", {})
    member = sandbox.get("member", {}) if isinstance(sandbox, dict) else None
    if not isinstance(member, dict) or member.keys() - POLICY["member"].keys():
        raise Refused("invalid sandbox.member settings")
    member = POLICY["member"] | member
    repo = run_record.get("repo")
    if repo and not paths_doc.is_abs_normal(repo):
        raise Refused("invalid registered repository")
    box = _base(roots, modes, checkouts, repo, tick=tick)
    if shape == "per_call" and "lifecycle" in run_record:
        box.per_call_row = dict(run_record)
    box.env = _environment(roots, member, env_pass, home)
    box.clone = box.env["CLONE"]
    box.data[POLICY["registry"].format(**roots)] = json.dumps(run_record, separators=(",", ":")) + "\n"
    if tmp == run or gate.inside(run, tmp) or (gate.inside(tmp, run) and tmp != run + "/tmp"):
        raise Refused("invalid registry TMP")
    for template, mode in POLICY["bind"].items():
        path = _directory(template.format(**roots))
        box.binds[path] = mode[role] if isinstance(mode, dict) else mode
    for template in POLICY["readonly"]:
        path = template.format(**roots)
        # An uninstalled checkout has no install record. No default allowlist means no exceptions.
        if os.path.lexists(path):
            if os.path.realpath(path) != path or not os.path.isfile(path):
                raise Refused("invalid configuration file bind")
            box.binds[path] = "ro"
            box.private_files.add(path)
    tools = member["binds"]
    if not isinstance(tools, list):
        raise Refused("invalid sandbox.member.binds")
    _tools(box, roots, tools)
    record = roots["CONF"] + "/install.json"
    if record in box.binds:
        _install(box, roots, record)
    if executable:
        executable = os.path.realpath(executable)
        box.check_logins([executable])
        directory = os.path.dirname(executable)
        if any(gate.inside(directory, roots[h]) or directory == roots[h] for h in ("HOME", "PASSWD_HOME")):
            _tools(box, roots, [directory])
    box.check_logins(box.binds)
    return box


def visible(path, run_record, write=False, *, search=False, tick=None):
    """Can a host file tool access this resolved path? Synthetic files, private tmpfs and the lead's procfs have no host equivalent."""
    try:
        box = _view(run_record, "per_call", tick=tick)
        target = os.path.realpath(os.path.join(box.clone, path))
        # A host tool accesses just its target. No wider bind is mounted.
        for tmp in box.foreign_tmps:
            if tick:
                tick()
            if paths_doc.below(target, tmp) or (search and paths_doc.below(tmp, target)):
                return False
        # A host search walks the real tree without the shell's masking mounts.
        if search and any(paths_doc.below(login, target) for login in box.logins):
            return False
        hidden = gate.hidden_areas(box)
        if search and any(paths_doc.below(mask, target) for mask in hidden):
            return False
        if target in box.data or paths_doc.below(target, "/proc"):
            return False
        for root in sorted(box.binds, key=len, reverse=True):
            if paths_doc.below(target, root):
                return not write or box.binds[root] == "rw"
        if write:
            return False
        if paths_doc.below(target, "/dev"):
            return target in ("/dev/" + n for n in gate.DEV_NODES)
        return not any(paths_doc.below(target, p) for p in hidden)
    except ERRORS:
        return False


def _expect(box):
    modes = box.modes
    exp = gate.expect(PROFILE, box, step=False, net=modes["net"], stdin=modes["stdin"],
                      userns="nested-allowed" if modes["userns"] == "nested" else "disabled")
    exp["expose"] = sorted([p for p, mode in box.binds.items() if mode == "ro"] + list(box.data))
    if box.qargi:
        exp["expose"].append(COMMAND_DIR)
    exp["writable"] += [p for p, mode in box.binds.items() if mode == "rw"]
    if modes["dev"] == "full":
        exp["writable"] += ["/dev", "/dev/pts", "/dev/tty"]
    return exp


def _helper(box, exp):
    cmd = gate.helper_command(gate.find_python(), expect=exp)
    # The gate uses shell conventions for a failed exec. A member must
    # distinguish that case from a script that itself returned 126 or 127.
    failure = "code = 127 if isinstance(e, FileNotFoundError) else 126"
    if cmd[-1].count(failure) != 1:
        raise Refused("unknown gate helper exec handling")
    cmd[-1] = cmd[-1].replace(failure, "code = 125").replace("gate: the step's shell", "qargi box: the command")
    if box.modes["dev"] == "full":
        # For devpts bwrap maps the caller through id zero in an intermediate
        # namespace. /proc/self/{uid,gid}_map shows only the last hop. Require
        # a single mapping and verify its end-to-end identity on the pipe
        # created by the caller, which crosses both hops. Fail on engine drift.
        check = "if rows != [[str(want), str(want), \"1\"]]:"
        if cmd[-1].count(check) != 1:
            raise Refused("unknown gate helper id check")
        cmd[-1] = cmd[-1].replace(check, '''owner = os.fstat(REPORT)
    if ((owner.st_uid, owner.st_gid) != (exp["uid"], exp["gid"]) or
            rows not in ([[str(want), str(want), "1"]], [[str(want), "0", "1"]])):''')
    return cmd


def argv(box, report_fd, spec_fd, data_fds, *, expect=None, refresh_source=None):
    """bwrap argv. data_fds is a descriptor per destination, in box.data order."""
    # Recheck after launch-specific mounts. Only the separate sign-in refresh
    # gets its locked input file, never its parent or a directory.
    if refresh_source is not None and (box.binds.get(refresh_source) != "rw" or not os.path.isfile(refresh_source)):
        raise Refused("invalid refresh source")
    box.check_logins(p for p in box.binds if p != refresh_source)
    box.check_tmps()
    binary = gate.find_bwrap()
    if not binary:
        raise Refused("bwrap is not installed")
    exp = expect or _expect(box)
    args = gate.bwrap_prefix(binary, PROFILE, cwd=box.clone, expect=exp)
    if box.modes["dev"] == "minimal":
        args += gate.view_base(box, PROFILE)
    else:
        args += ["--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev"]
        for path in exp["tmpfs"]:
            args += ["--tmpfs", path]
    for path, mode in box.binds.items():
        args += ["--bind" if mode == "rw" else "--ro-bind", path, path]
    for dest, fd in zip(box.data, data_fds, strict=True):
        args += ["--ro-bind-data", str(fd), dest]
    if box.qargi:
        # A private mount keeps adjacent commands off PATH and prevents
        # replacement. bin/qargi follows the link to locate its own lib/.
        if any(paths_doc.below(p, COMMAND_DIR) or paths_doc.below(COMMAND_DIR, p)
               for p in (*box.binds, *box.data)):
            raise Refused("member mount overlaps the private command directory")
        args += ["--tmpfs", COMMAND_DIR, "--symlink", box.qargi, COMMAND_DIR + "/qargi",
                 "--remount-ro", COMMAND_DIR]
    return args + ["--"] + _helper(box, exp) + [str(report_fd), str(spec_fd)]


# gate.launch passes exactly the report and spec descriptors. Split data out
# of the latter just before exec. Neither the registry nor the environment
# travels on the command line, and there is no named temporary file to race.
_BIND_DATA = r'''
import json, os, sys
args = sys.argv[1:]
spec = int(args[-1])
data = json.loads(os.pread(spec, os.fstat(spec).st_size, 0))["data"]
for i, arg in enumerate(args):
    if arg == "--":
        break
    if arg == "--ro-bind-data":
        fd = os.memfd_create("member-data", 0)
        with os.fdopen(fd, "wb", closefd=False) as f:
            f.write(data[int(args[i + 1])].encode("utf-8"))
        os.lseek(fd, 0, os.SEEK_SET)
        args[i + 1] = str(fd)
os.execv(args[0], args)
'''


def check_prepared_run(row):
    """Per-call launches have private RUN and TMP evidence but no command lifecycle lock."""
    import local_run
    store = local_run.A.Store(row["run"])
    if local_run.launch_tmp(store, row["run"], expected_row=row) != row["tmpdir"]:
        raise ValueError("TMP does not match the registry")


def _terminal(stream):
    fd = 1 if stream is None else stream if isinstance(stream, int) else stream.fileno()
    return fd >= 0 and os.isatty(fd)


def _launch(box, command, stdout, stderr, timeout=None):
    # bwrap --dev binds a terminal on its standard output at /dev/console. The
    # helper refuses that mount. Name the cause first, and keep that backstop.
    if box.modes["dev"] == "full" and _terminal(stdout):
        raise Refused("standard output is a terminal, which the sandbox would show as /dev/console; send the output to a pipe or a file")
    with ExitStack() as stack:
        box.hold_directories(stack)
        # A registered directory can appear during the wait. Take the masks
        # after it, as local_run.start_runtime does.
        exp = _expect(box)
        spec = dict(expect=exp, cwd=box.clone, env=box.env, argv=command, data=list(box.data.values()))

        def start(w, m):
            return [gate.find_python(), "-I", "-S", "-c", _BIND_DATA] + argv(box, w, m, range(len(box.data)), expect=exp)

        if box.per_call_row is not None:
            import local_run
            try:
                check_prepared_run(box.per_call_row)
            except (local_run.Stop, local_run.A.Refuse, OSError, ValueError):
                raise Refused("cannot verify prepared run registration and TMP ownership") from None
        lines, rc, err, error = gate.launch(start, spec, stdout, stderr, timeout=timeout)
    contained, why, done, problem = gate.parse(lines)
    if error or not contained or problem or rc != 0:
        detail = err.strip().splitlines()[0][:300] if err.strip() else "no successful helper report"
        raise Refused(error or why or problem or detail)
    return done["exit"]


def run(run_record, script, shape="per_call", runtime_sandbox=None, *, env_pass=(), home=None, stdout=None, stderr=None, timeout=None):
    """Start only through the helper. Inherit output by default. Return the member's status or 125 on a setup failure."""
    try:
        if shape == "per_call":
            if not isinstance(script, str) or "\0" in script or len(script.encode()) > 1 << 20:
                raise Refused("invalid script or script larger than 1 MiB")
            command = ["/bin/bash", "-c", script]
            exe = None
        else:
            if not isinstance(script, (list, tuple)) or not script or not all(isinstance(s, str) for s in script):
                raise Refused("invalid runtime argv")
            command = list(script)
            exe = command[0]
        box = view(run_record, shape, runtime_sandbox, env_pass=env_pass, home=home, executable=exe)
        if shape == "per_call" and len(script.encode()) >= 32 * os.sysconf("SC_PAGESIZE"):
            # Linux limits a single exec argument to 32 pages including NUL.
            # Keep stdin null even for a large envelope. /tmp is private.
            box.data["/tmp/.qargi-script"] = script
            command = ["/bin/bash", "-c", "source /tmp/.qargi-script"]
        return _launch(box, command, stdout, stderr, timeout)
    except ERRORS as e:
        print("qargi box:", e, file=sys.stderr)
        return 125


def _probe_view(shape, runtime):
    roots = _roots("")
    if shape == "process" and runtime is None:
        runtime = POLICY["process"]["probe"]
    box = _base(roots, _modes(shape, runtime), _projects(roots["CONF"])[1])
    box.data[POLICY["registry"].format(**roots)] = ""
    # Exercise the actual allowlist even when doctor has no prepared run.
    # These private paths name no host binds and the probe writes nothing.
    roots.update(RUN="/tmp/member-probe", TMP="/tmp/member-probe/tmp")
    box.env = _environment(roots, POLICY["member"], (), None)
    box.check_tmps()
    return box


def probe(shape=None, runtime_sandbox=None, *, nested=False, require_policy=False):
    """Probe both shapes by default. Diagnostics report policy failures as
    unavailable. A launch must distinguish them from a failed host probe."""
    checking_policy = False
    try:
        if shape in (None, "per_call"):
            ok, why = gate.probe_namespaces(PROFILE)
            if not ok:
                hints = gate.restriction_hints()
                if (any(" = 0)" in h for h in hints) or "user namespace" in why.lower()
                        or "no space left on device" in why.lower() or "creating new namespace" in why.lower()):
                    why = "user namespaces disabled: " + why
                return False, "; ".join([why] + hints)
        for kind in (shape,) if shape else ("per_call", "process"):
            checking_policy = True
            box = _probe_view(kind, runtime_sandbox if kind == "process" else None)
            # A gate helper this module no longer matches is a defect here,
            # not a host that cannot run the sandbox.
            _helper(box, _expect(box))
            checking_policy = False
            command = None
            if kind == "process" and nested:
                command = [gate.find_bwrap(), "--unshare-all", "--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev", "--", "/bin/true"]
            status = _launch(box, command, subprocess.DEVNULL, subprocess.PIPE, gate.PROBE_SECS)
            if status:
                return False, "inner bwrap exited %d" % status
        return True, ""
    except ERRORS as e:
        if checking_policy:
            if require_policy:
                raise Refused("cannot establish member sandbox policy") from None
            return False, "cannot establish member sandbox policy"
        why = str(e)
        if "/dev/tty" in why or "devpts" in why:
            why += "; the member sandbox needs /dev/tty on this host and a devpts mount in its user namespace"
        return False, why


def checkout_problems():
    """The registered checkouts that stop sandbox setup, for the lead: (project, setting, problem) for one that stops every member and
    (run id, problem) for the repository of an open run, which stops that run. Setup makes the same checks on the same paths, under the masks
    it would use: those of the registered checkouts and, for a run, its own repository. No path is returned."""
    roots = _roots("")
    invalid = []
    _, registered = _registered(roots["CONF"], invalid)
    # Setup refuses a relative path, and the filesystem root, before it looks at a mask, and no mask can be built with them. They are
    # named here, with the setting that holds them.
    refused = [(p, s, "is not an absolute path") for p, s in invalid]
    refused += [(p, s, "is the filesystem root") for p, s, path in registered if "/" in _path_forms([path])]
    registered = [r for r in registered if not any(r[:2] == f[:2] for f in refused)]
    modes, checkouts = _modes("per_call", None), _path_forms(path for _, _, path in registered)
    _, masks, _ = _masked(roots, modes, checkouts)

    def problem(path, masks=masks):
        return next(filter(None, (_mask_problem(p, masks) for p in _path_forms([path]))), None)

    projects = sorted(refused + [(project, setting, why) for project, setting, path in registered if (why := problem(path))])
    runs = []
    for row, _ in paths_doc.sandbox_registries([paths.state()])[1].values():
        repo = row.get("repo")
        if "closed" in row or "cleaned" in row or not repo or not paths_doc.is_abs_normal(repo):
            continue
        try:  # setup refuses a run without its directories before it reads the repository
            _directory(row["run"])
            _directory(row.get("tmpdir"))
        except Refused:
            continue
        if not problem(repo):
            continue
        try:  # setup masks the run's own repository too, so a directory outside the shared masks may be hidden by that
            own = _masked(roots, modes, checkouts, repo)[1]
        except Refused:
            own = masks
        if why := problem(repo, own):
            runs.append((os.path.basename(row["run"]), why))
    return projects, runs


# A tmpfs mount point still exists. Compare identities for directories that
# might be mount points. Globs and environment tests run only in the box.
_LEAK_TEST = r'''
import glob, json, os, sys
found = set()
state = os.environ["QARGI_STATE"]
if set(os.listdir(state)) - {"local-runs.jsonl", "sessions.json"}:
    found.add("state")
for name, paths, env, roots in json.loads(sys.argv[1]):
    if any(glob.glob(p) for p in paths):
        found.add(name)
    for n in env:
        if n in os.environ and not (n in ("GIT_SSH_COMMAND", "GIT_ASKPASS") and os.environ[n] == "false"):
            found.add(name)
    for p, dev, ino in roots:
        try:
            st = os.stat(p)
        except FileNotFoundError:
            continue
        if (st.st_dev, st.st_ino) == (dev, ino):
            found.add(name)
print(json.dumps(sorted(found)))
'''


def _identities(dirs):
    result = []
    for p in dirs:
        if p:
            try:
                st = os.stat(p)
            except FileNotFoundError:
                continue
            result.append((p, st.st_dev, st.st_ino))
    return result


def _leaks(roots, checkouts):
    checks = []
    for row in paths_doc.forbidden(paths_doc.context(None), login_config_dirs=SHIPPED.config_dirs):
        name = row["id"]
        if name in ("broker-key-agent", "owner-signers-writable"):
            continue
        patterns, dirs = row["paths"], []
        if name == "cloud-keys":
            patterns, dirs = [], _path_forms(patterns + _config_logins(roots))
        if name == "authority-store":
            patterns, dirs = [], patterns
        if name == "trusted-signing-keys":
            dirs = [roots["STATE"] + "/credentials", roots["CONF"] + "/credentials", os.environ.get("CHECK_RECORD_KEY")]
        checks.append((name, patterns, row["env"], _identities(dirs)))
    checks += [
        ("runtime-homes", [], POLICY["never"], _identities(_login_paths(roots))),
        ("pack-library", [roots["CONF"] + "/packs"], [], []),
        ("state", [], [], _identities([roots["STATE"]])),
        ("registered-checkout", [], [], _identities(checkouts + [roots["STATE"] + "/worktrees"])),
    ]
    others = paths_doc.registered_run_parents()
    for parent in list(others):
        others.extend(str(p) for p in Path(parent).glob("qargi.*") if str(p) != roots.get("RUN"))
    checks.append(("another-run", [], [], _identities(others)))
    return checks


def leak_check(run_record=None, shape="per_call", runtime_sandbox=None):
    """Report only known ids. No paths, environment values or child diagnostics leave this probe."""
    try:
        box = _probe_view(shape, runtime_sandbox) if run_record is None else view(run_record, shape, runtime_sandbox)
        roots = _roots(box.env.get("RUN_DIR", ""))
        checks = _leaks(roots | {"RUN": box.env.get("RUN_DIR")}, _projects(roots["CONF"])[1])
        command = [gate.find_python(), "-I", "-S", "-c", _LEAK_TEST, json.dumps(checks)]
        with os.fdopen(os.memfd_create("member-leaks"), "w+b") as result:
            status = _launch(box, command, result, subprocess.DEVNULL, gate.PROBE_SECS)
            if status:
                return False, "leak probe failed"
            result.seek(0)
            ids = json.load(result)
        known = {row[0] for row in checks}
        if not isinstance(ids, list) or not all(isinstance(n, str) and n in known for n in ids):
            return False, "invalid leak report"
        return not ids, ", ".join(ids)
    except ERRORS:
        return False, "leak probe failed"

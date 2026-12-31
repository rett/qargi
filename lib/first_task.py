"""`qargi try`: the first task with the prepared stand-in (lib/first-task), in a throwaway directory with a data directory of its own.

It supplies the words of two approvals itself, so what it runs must never reach a person's data: every command runs with an environment built from the few names
of KEPT, HOME and QARGI_HOME are in the directory just made, and no option or variable names another place. Do not add one."""
import contextlib
import errno
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys

import marshal_refs
import refusal

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
QARGI = os.path.join(ROOT, "bin", "qargi")
PREPARED = os.path.join(HERE, "first-task")
MEMBER = os.path.join(PREPARED, "stand-in", "member.py")
VERIFIER = os.path.join(ROOT, "tests", "conformance", "check-record", "verify-record.py")
TASK, CHECK, WORDS, SIGNER = "calc-sub", "python3 -B test_calc.py", "qargi try: throwaway project", "try-signer"
# QARGI_BWRAP names the program of the sandbox and XDG_RUNTIME_DIR a place the sandbox hides: neither names data of qargi
KEPT = ("PATH", "TERM", "XDG_RUNTIME_DIR", "QARGI_BWRAP")
INDEX, LOCK, BUSY = "made.json", "lock", "in-use"
USAGE = "usage: qargi try [--commands | --verify-lines | --clean]"


class Stop(Exception):
    pass


def say(text=""):
    print(text, flush=True)


def row(left, right=""):
    say(("  %-55s%s" % (left, right)).rstrip())


class Place:
    def __init__(self, env):
        self.home = os.path.realpath(env.get("HOME") or os.path.expanduser("~"))
        cache = env.get("XDG_CACHE_HOME", "")
        base = cache if os.path.isabs(cache) else os.path.join(self.home, ".cache")
        self.top = os.path.join(os.path.realpath(base), "qargi-try")
        self.data = [os.path.realpath(p) for p in (os.path.join(self.home, ".qargi"), os.path.join(ROOT, ".qargi"), env.get("QARGI_HOME"),
                                                   env.get("QARGI_CONF"), env.get("QARGI_STATE")) if p]

    def show(self, path):
        return "~" + path[len(self.home):] if below(path, self.home) else path

    def open(self, make=False):
        """A descriptor of the directory; None when it is not there, never with make: what is in it is named through that, so a link put in the way later is not followed."""
        up = os.path.dirname(self.top)
        while True:
            with contextlib.suppress(FileNotFoundError):
                st = os.stat(up)
                if st.st_uid not in (0, os.getuid()):
                    raise Stop("%s, a directory above %s, belongs to another user, who may rename what is in it: nothing was made or removed. Set XDG_CACHE_HOME to a place of your own" % (up, self.top))
                if st.st_mode & (stat.S_IWOTH | stat.S_ISVTX) == stat.S_IWOTH:
                    raise Stop("every user may rename what is in %s, a directory above %s: nothing was made or removed. Set XDG_CACHE_HOME to a place of your own" % (up, self.top))
            if up == os.path.dirname(up):
                break
            up = os.path.dirname(up)
        while True:
            if make:
                os.makedirs(os.path.dirname(self.top), exist_ok=True)
                with contextlib.suppress(FileExistsError):
                    os.mkdir(self.top, 0o700)
            try:
                fd = os.open(self.top, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                break
            except FileNotFoundError:
                if not make:            # with make a --clean removed it since the mkdir; None as a dir_fd would be the current directory
                    return None
            except OSError:
                raise Stop("%s is not a directory of its own (a symbolic link or a file): nothing was made or removed. Look at it, and move it away" % self.top) from None
        st = os.fstat(fd)
        if st.st_uid != os.getuid() or st.st_mode & 0o022:
            os.close(fd)
            raise Stop("%s belongs to another user or others may write in it: nothing was made or removed" % self.top)
        return fd


def below(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


@contextlib.contextmanager
def locked(place, make=False):
    """The descriptor of the directory, with its lock held, or None when it is not there. A --clean that had the lock before may have removed both, so a lock
    counts only while the name is still that of its file (NFS keeps the link count of a removed file that is open)."""
    while True:
        top = place.open(make)
        if top is None:
            yield None
            return
        try:
            fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=top)
        except FileNotFoundError:
            os.close(top)
            continue
        fcntl.flock(fd, fcntl.LOCK_EX)
        with contextlib.suppress(FileNotFoundError):
            if os.path.samestat(os.fstat(fd), os.stat(LOCK, dir_fd=top, follow_symlinks=False)):
                break
        os.close(fd)
        os.close(top)
    try:
        yield top
    finally:
        os.close(fd)
        os.close(top)


def index(top):
    try:
        with open(os.open(INDEX, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=top), encoding="utf-8") as f:
            made = json.load(f)["made"]
        if all(re.fullmatch(r"[1-9][0-9]*", m["name"]) and isinstance(m["id"], str) and isinstance(m["inode"], int) for m in made):
            return made
    except FileNotFoundError:
        return []
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise Stop("the record of what qargi try made (%s) cannot be read: nothing was made or removed" % INDEX)


def write_index(top, made):
    new = INDEX + ".new"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(new, dir_fd=top)
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=top), "w", encoding="utf-8") as f:
        json.dump({"schema": 1, "made": made}, f)
    os.replace(new, INDEX, src_dir_fd=top, dst_dir_fd=top)


def is_made(top, m):
    """Whether the entry is still the directory that was made: no link, the same inode, and the id in its own record."""
    try:
        fd = os.open(m["name"], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=top)
    except OSError:
        return False
    try:
        with open(os.open("id", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd), encoding="utf-8") as f:
            return os.fstat(fd).st_ino == m["inode"] and f.read() == m["id"]
    except (OSError, ValueError):
        return False
    finally:
        os.close(fd)


def find_python(home):
    """The interpreter to pin: a native program that is no link and is outside the home directory, which the sandbox hides. None when there is none."""
    for d in os.environ.get("PATH", "").split(os.pathsep) + ["/usr/bin"]:
        real = os.path.realpath(os.path.join(d, "python3"))
        with contextlib.suppress(OSError):
            with open(real, "rb") as f:
                if f.read(4) == b"\x7fELF" and os.access(real, os.X_OK) and not below(real, home):
                    return real
    return None


def preflight(place):
    """The rows of qargi doctor that stop the first task on this machine, and the module that prints them. Nothing is made before there is none."""
    import doctor as D
    import gate_sandbox as GS
    import member_sandbox as MS
    fault = GS.path_fault(os.environ.get("PATH"))        # first, since the checks below start programs from there
    if fault:
        return [D.check("path", "fail", "the PATH entry %s: the tree under test could supply the shell or a tool" % fault,
                        ["fix: start qargi try with a PATH without it (`env PATH=... qargi try`)"])], D
    rows = [D.check_tools(), D.check_git(), D.check_gitleaks()]
    for name in ("jq", "ssh-keygen"):
        if not shutil.which(name):
            rows.append(D.check(name, "fail", "%s is not on PATH" % name, ["fix: make bootstrap in the checkout of qargi installs it"]))
    if not find_python(place.home):
        rows.append(D.check("python", "fail", "no python3 on PATH or in /usr/bin is a native program outside your home directory, and the sandbox of a member hides that directory",
                            ["fix: install the python3 of your distribution"]))
    boxes = D.check_sandbox()[:2]
    rows += boxes
    if all(b["status"] == "ok" for b in boxes):
        with open(os.path.join(PREPARED, "stand-in.json"), encoding="utf-8") as f:
            shape = json.load(f)["dispatch"]["sandbox"]
        for kind, runtime in (("per_call", None), ("process", shape)):
            ok, why = MS.probe(kind, runtime)
            if not ok:
                rows.append(D.check("member-sandbox", "fail", "the sandbox of a member cannot be set up here: %s" % D.clean(why, 1024),
                                    ["fix: qargi doctor says more; there is no first task without the sandbox"]))
                break
    masks = [os.path.realpath(p) for p in MS.allocation_roots()]
    for what, path in (("your home directory", place.home), ("the place of the throwaway directory", place.top)):
        if not any(below(path, m) for m in masks):
            rows.append(D.check("place", "fail", "%s (%s) is not below the home directory of your account, /tmp, /var/tmp or /dev/shm, and only those are hidden from a member"
                                % (what, path), ["fix: unset XDG_CACHE_HOME, or set it to a directory below one of them (HOME too)"]))
            break
    if any(below(place.top, d) for d in place.data):
        rows.append(D.check("place", "fail", "%s is inside a data directory of qargi" % place.top, ["fix: set XDG_CACHE_HOME to a directory outside it"]))
    return [r for r in rows if r["status"] != "ok"], D


class Try:
    def __init__(self, place):
        self.place = place
        with locked(place, make=True) as top:
            made = index(top)
            n = 1
            while True:
                try:
                    os.mkdir(str(n), 0o700, dir_fd=top)
                    break
                except FileExistsError:
                    n += 1
            self.dir = os.path.join(place.top, str(n))
            ident = secrets.token_hex(16)
            self.write("id", ident)
            write_index(top, made + [{"name": str(n), "id": ident, "inode": os.stat(self.dir).st_ino}])
            self.write(BUSY, "")
            self.busy = open(self.path(BUSY))          # held until this process and every command it started have ended (run): --clean leaves a directory in use alone
            fcntl.flock(self.busy, fcntl.LOCK_EX)
        for d in ("home", "user", "repo/.check-record", "runs", "records", "log", "tmp", "key"):
            os.makedirs(self.path(d), 0o700)
        # what makes the stand-in a runtime, in this data directory alone (lib/provider.py first_task_dir)
        self.write("home/first-task.json", json.dumps({"home": os.path.realpath(self.path("home"))}) + "\n")
        self.env = {k: os.environ[k] for k in KEPT if k in os.environ}
        self.env.update(HOME=self.path("user"), QARGI_HOME=self.path("home"), TMPDIR=self.path("tmp"), QARGI_RUN_TMP=self.path("tmp"), LANG="C.UTF-8",
                        GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")
        self.steps = 0

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def write(self, name, text):
        with open(self.path(name), "x", encoding="utf-8") as f:
            f.write(text)

    def run(self, name, line, want=0, **values):
        argv = [w.format(repo=self.path("repo"), key=self.path("key", SIGNER), check=CHECK, **values) for w in line.split()]
        self.steps += 1
        log = self.path("log", "%02d-%s.txt" % (self.steps, name))
        line = shlex.join([self.relative(a) for a in argv])
        with open(self.path("log", "commands.txt"), "a", encoding="utf-8") as f:
            f.write("%02d  %s\n" % (self.steps, line))
        argv = [QARGI if argv[0] == "qargi" else argv[0]] + argv[1:]
        try:
            p = subprocess.run(argv, cwd=self.dir, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=(self.busy.fileno(),))
            out, rc = p.stdout.decode("utf-8", "replace"), p.returncode
        except OSError as e:
            out, rc = "%s\n" % e, 127
        with open(log, "x", encoding="utf-8") as f:
            f.write("$ %s\n%sexit %d\n" % (line, out, rc))
        self.last = (line, out, rc, log)
        if rc != want:
            self.unexpected("exit status %d" % rc)

    def relative(self, arg):
        return arg[len(self.dir) + 1:] if arg.startswith(self.dir + "/") else arg

    def unexpected(self, why):
        line, out, _, log = self.last
        raise Stop("not as expected (%s), so this is no first task. The command:\n  %s\nits output:\n%s\nlogs: %s" % (
            why, line, "\n".join("  " + x for x in out.rstrip().splitlines()), self.place.show(os.path.dirname(log))))

    @contextlib.contextmanager
    def reading(self, what):
        """Around the reads of what the last command left: an answer of another form is an unexpected one, like another exit status."""
        try:
            yield
        except (OSError, ValueError, LookupError, TypeError, AttributeError) as e:
            self.unexpected("%s cannot be read: %s: %s" % (what, type(e).__name__, e))

    def find(self, pattern, why):
        m = re.search(pattern, self.last[1], re.M)
        if not m:
            self.unexpected(why)
        return m.group(1) if m.groups() else m.group(0)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.path("repo"), *args], env=self.env, check=True, pass_fds=(self.busy.fileno(),), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True).stdout.strip()

    def approve(self, name, line, **values):
        """The plan of a verb and then the verb with its token. The words are qargi's own: only for the project in the directory made here."""
        self.run(name + "-plan", line, **values)
        token = self.find(r"^plan token: ([0-9a-f]+)", "no plan token")
        self.run(name, line + " --plan {token} --approved {words}", token=token, words=WORDS, **values)

    def project(self, prepared):
        import gate_sandbox as GS
        self.run("key", "ssh-keygen -q -t ed25519 -N {none} -C {signer} -f {key}", none="", signer=SIGNER)
        with open(self.path("key", SIGNER + ".pub"), encoding="utf-8") as f:
            public = " ".join(f.read().split()[:2])
        for name, text in prepared["files"].items():
            self.write("repo/" + name, text)
        self.write("repo/.check-record/allowed_signers", '%s namespaces="check-record/1" %s\n' % (SIGNER, public))
        self.write("repo/.check-record/sandbox_profiles", "default %s\n" % hashlib.sha256(GS.DEFAULT_BYTES).hexdigest())
        self.write("repo/.check-record/envs", "none\n")
        self.write("checks.txt", "test %s\n" % CHECK)
        self.run("git-init", "git init -q -b main {repo}")
        for key, value in (("user.name", "qargi try"), ("user.email", "try@example.invalid")):
            self.git("config", key, value)
        self.git("add", "-A")
        self.run("git-commit", "git -C {repo} commit -q -m {message}", message="A calculator that can add")
        self.approve("attach", "qargi project attach {repo} --name try --methodology plain --provider-local stand-in")
        self.approve("accept", "qargi provider accept stand-in --surface local --project try --executable {python} --script {member} --flag -I",
                     python=find_python(self.place.home), member=MEMBER)

    def attempt(self, n, passes):
        branch, main = "agent/sub-%s" % n, self.git("rev-parse", "main")
        self.write("task-%s.txt" % n, "Add a function sub(a, b) to calc.py.\nstand-in: %s %s\n" % (TASK, n))
        self.run("prepare", "qargi local prepare --repo {repo} --base main --slug sub-%s --scratch {runs} --role build --task-file {task} --done {check} --scope calc.py" % n,
                 runs=self.path("runs"), task=self.path("task-%s.txt" % n))
        run = self.find(r"^RUN=(.+)$", "no run directory")
        say("\nattempt %s" % n)
        self.run("run", "qargi local run {run}", run=run)
        self.find(r"^SANDBOX=strong$", "the run was not under the strong sandbox")
        self.find(r"^OUTCOME=ok$", "the run did not end ok")
        row("the stand-in works in its own copy of the repository", "sandboxed, no network, cannot push")
        with self.reading("the report"):
            with open(os.path.join(run, "out", "manifest.json"), encoding="utf-8") as f:
                report = json.load(f)
            patches = len(os.listdir(os.path.join(run, "out", "patches")))
            claim = "%s, the check %s" % (report["status"], "passes" if report["done"]["exit_code"] == 0 else "fails")
        row("it returns %d patch%s and reports" % (patches, "" if patches == 1 else "es"), claim)
        self.run("verify", "qargi local verify {run}", run=run)
        self.find(r"^refs unchanged", "the repository changed")
        row("your repository after the run", "refs unchanged")
        self.run("review-check", "qargi review check {out}", out=os.path.join(run, "out"))
        row("the form of what came back", "%s%s" % (self.find(r"^\d+ fail, \d+ warn\w*", "no result"), "" if passes else "   (form only: nobody has run the check yet)"))
        self.run("review-apply", "qargi review apply {run}", want=0 if passes else 1, run=run)
        row("the patch, on a branch of its own", branch + ("" if passes else "   (nothing is merged)"))
        if not passes:
            with self.reading("the task check"):
                self.show_failure()
            self.run("review-merge", "qargi review merge --project try " + branch, want=1)
            self.find(r"^qargi: refused \[task-check-failed\]", "the merge was not refused for the failed check")
            if self.git("rev-parse", "main") != main:
                self.unexpected("main moved")
            row("merge into main", "refused: main is unchanged")
            say("  The report said pass; the check says fail. A fail is final for this content: the way on is a new patch.")
            return
        self.find(r"^task check: pass \(", "no pass of the task check")
        row("qargi runs the task's check itself, on that commit", "pass")
        self.run("gate-merge", "qargi gate merge --repo {repo} --into main --from {branch} --checks {checks} --key {key} --ledger {records} -- {merger} {repo} {base} {commit}",
                 branch=branch, checks=self.path("checks.txt"), records=self.path("records"), merger=os.path.join(PREPARED, "merge.sh"),
                 base="{expect-base}", commit="{expect-commit}")
        answer = re.search(r"^check-record/1 (\S+) tree=(\S+)[^\n]*\s*\Z", self.last[1], re.M)
        if not answer:
            self.unexpected("the last line is no result of the gate")
        word, tree = answer.groups()
        if word != "merged":
            self.unexpected("the gate answered %s" % word)
        with self.reading("the signed record"):
            record = self.record(tree, "pass")
            with open(record, encoding="utf-8") as f:
                tested = json.load(f)["subject"]["commit"]
        if self.git("rev-parse", "main") != tested:
            self.unexpected("main is not the commit that was tested")
        row("and once more on the exact tree of the merge, signed", "pass")
        row("merge into main", "merged, because of that pass")
        row("the signed record", self.place.show(record))

    def record(self, tree, word):
        found = []
        for d, _, files in os.walk(self.path("records")):
            for name in files:
                if name.endswith(".%s.json" % word):
                    with open(os.path.join(d, name), encoding="utf-8") as f:
                        if json.load(f)["key"]["tree"] == tree:
                            found.append(os.path.join(d, name))
        if len(found) != 1:
            self.unexpected("%d signed records of this result, not one" % len(found))
        return found[0]

    def show_failure(self):
        """The exit status, and what the check said: the lines of its log without the frames of python's traceback."""
        status = self.find(r"^task check: FAIL \((exit [0-9]+), ", "no fail of the task check")
        row("qargi runs the task's check itself, on that commit", "FAIL  " + status)
        with open(self.find(r"^  log: (.+)$", "the task check names no log"), encoding="utf-8", errors="replace") as f:
            for line in f.read().splitlines():
                if line.strip(" ^~") and not re.match(r"Traceback|  File ", line):
                    say("        " + line.strip())


def first_task(place):
    failed, doctor = preflight(place)
    if failed:
        say(doctor.render(failed))
        raise Stop("this machine cannot do the first task as it is, for the reason%s above. Nothing was made; there is no mode without the sandbox or the scan" % ("s" if len(failed) > 1 else ""))
    spec = importlib.util.spec_from_file_location("member", MEMBER)
    member = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(member)
    t = Try(place)
    where = place.show(t.dir)
    say("qargi try: a first task with a prepared stand-in in place of an agent. No account, no network.")
    say("Made in %s, with its own data directory: nothing is written to your ~/.qargi." % where)
    say("In a project of yours, two steps of this set-up wait for your approval. Here qargi approves them itself, for this throwaway project only.\n")
    t.project(member.TASKS[TASK])
    row("the project     " + ", ".join(member.TASKS[TASK]["files"]), "one check: " + CHECK)
    row('the task        "Add a function sub(a, b) to calc.py."')
    t.attempt("1", False)
    t.attempt("2", True)
    count = sum(1 for x in commands(t.dir) if x[4:].startswith("qargi "))
    say("""
what you saw
  An agent's report is a claim. qargi ran the check itself, in a sandbox: no task is merged without that.
  The second attempt was checked again on the exact tree of the merge, and that result is signed.
  Every line above was a real qargi command:  qargi try --commands   (%d commands, with their full output in
  %s/log)

next
  check that record without qargi     qargi try --verify-lines   prints the three commands
  use qargi on your own repository    cd your-repository && qargi setup
  remove everything this made         qargi try --clean""" % (count, where))
    return 0


def commands(directory):
    with open(os.path.join(directory, "log", "commands.txt"), encoding="utf-8") as f:
        return f.read().splitlines()


def newest(place):
    top = place.open()
    made = [m for m in index(top) if is_made(top, m)] if top is not None else []
    if not made:
        raise Stop("there is no first task to show yet: run qargi try")
    return os.path.join(place.top, made[-1]["name"])


def shell_path(place, path):
    shown = place.show(path)
    return shown if shown[:1] == "~" and shlex.quote(shown[1:]) == shown[1:] else shlex.quote(path)


def show_commands(place):
    d = newest(place)
    say("The commands of the first task in %s, in their order. Each ran in that directory with HOME=user and QARGI_HOME=home there;" % place.show(d))
    say("the whole output of command NN is in log/NN-*.txt.\n")
    for line in commands(d):
        say(line)
    return 0


def verify_lines(place):
    d = newest(place)
    records = sorted(os.path.relpath(os.path.join(r, f), d) for r, _, files in os.walk(os.path.join(d, "records")) for f in files if f.endswith(".pass.json"))
    if len(records) != 1:
        raise Stop("the first task in %s did not end with a pass, so there is no record to check: run qargi try again" % place.show(d))
    if not os.path.isfile(VERIFIER):
        raise Stop("the program that checks a record is not in this installation (%s)" % VERIFIER)
    record = shlex.quote(records[0])
    say("# The program of the last line reads the accepted signers from the project itself (repo/.check-record), since no --trust DIR names other lists.")
    say("# qargi try made that project and its key, so the check shows that the record fits together, not that somebody you trust signed it.")
    say("cd %s" % shell_path(place, d))
    say("ssh-keygen -Y verify -f repo/.check-record/allowed_signers -I %s -n check-record/1 -s %s.sig < %s" % (SIGNER, record, record))
    say("python3 -I %s key %s --repo repo --checks checks.txt" % (shell_path(place, VERIFIER), shlex.quote(os.path.dirname(records[0]))))
    return 0


def clean(place):
    with locked(place) as top:
        if top is None:
            say("nothing to remove: qargi try has made nothing in %s" % place.show(place.top))
            return 0
        left = []
        for m in index(top):
            where = place.show(os.path.join(place.top, m["name"]))
            try:
                os.lstat(m["name"], dir_fd=top)
            except FileNotFoundError:
                continue
            if not is_made(top, m):
                print("qargi try: %s is not the directory that qargi try made there: left alone. Look at it, and remove it yourself" % where, file=sys.stderr)
                left.append(m)
                continue
            with open(os.open(m["name"] + "/" + BUSY, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=top)) as busy:
                try:
                    fcntl.flock(busy, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    print("qargi try: %s is in use by a qargi try or a command of it that still runs: left alone" % where, file=sys.stderr)
                    left.append(m)
                    continue
                shutil.rmtree(m["name"], dir_fd=top)
            say("removed %s" % where)
        write_index(top, left)
        others = sorted(set(os.listdir(top)) - {INDEX, LOCK} - {m["name"] for m in left})
        for name in others:
            say("left alone: %s, which qargi try did not make" % place.show(os.path.join(place.top, name)))
        if not left and not others:
            os.unlink(INDEX, dir_fd=top)
            os.unlink(LOCK, dir_fd=top)
            try:
                os.rmdir(place.top)
            except OSError as e:       # from the unlink on, another call may use the directory, or remove it itself
                if e.errno not in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                    raise
    return 1 if left else 0


def main(argv):
    options = {"--commands": show_commands, "--verify-lines": verify_lines, "--clean": clean}
    if len(argv) > 1 or argv and argv[0] not in options:
        print("qargi try: %s\n%s" % ("one option at a time" if len(argv) > 1 else "unknown argument %s" % argv[0], USAGE), file=sys.stderr)
        return 2
    if marshal_refs.in_member_run():
        return refusal.refuse("member-lead-verb", [], verb="try")
    place = Place(os.environ)
    kept = {k: os.environ[k] for k in KEPT if k in os.environ}
    os.environ.clear()
    # for the checks made in this process: a data directory that is not there, so no project of the person is read
    os.environ.update(kept, HOME=place.home, QARGI_HOME=os.path.join(place.top, "none"), LANG="C.UTF-8")
    try:
        return options[argv[0]](place) if argv else first_task(place)
    except Stop as e:
        print("qargi try: %s" % e, file=sys.stderr)
        return 1
    except (OSError, subprocess.CalledProcessError) as e:
        print("qargi try: stopped: %s. What it made is removed with: qargi try --clean" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nqargi try: stopped. What it made is removed with: qargi try --clean", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

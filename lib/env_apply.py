#!/usr/bin/env python3
"""qargi env plan and qargi env apply, the lead's verbs (a library for lib/env.py).

A dry run runs project code too: `make -n` expands $(shell ...) and runs lines marked + or holding $(MAKE). So plan needs --approve-exec as well.
Commands run without a shell and with a minimal environment: no token, no ssh agent. The executables a plan lists are best effort."""
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import env as E
import paths as P
import procenv as PE
import tools as T

CAP = 1024 * 1024
TIMEOUT = 120
KEEP = ("HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "TMPDIR")
PRIVILEGED = ("sudo", "doas", "pkexec", "su", "run0")
WRAPPERS = ("sudo", "doas", "pkexec", "run0", "env", "command", "nohup", "time", "exec", "nice", "ionice", "setsid", "timeout")
SHELLS = ("sh", "bash", "dash", "zsh", "ksh")
KEYWORDS = ("if", "then", "else", "elif", "fi", "for", "while", "until", "do", "done", "case", "esac", "in", "{", "}", "!", "function", "select")
BUILTINS = ("echo", "printf", "cd", "test", "[", "[[", "export", "set", "unset", "true", "false", ":", "exit", "pwd", "read", "shift", "return",
            "trap", "umask", "wait", "local", "declare", "readonly", "alias", "type", "hash", "ulimit")
SUDO_VALUE_OPTS = ("-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U", "-T")
USAGE = {"plan": "usage: qargi env plan [--project P] [--repo DIR] --approve-exec NAME",
         "apply": "usage: qargi env apply [--project P] [--repo DIR] --plan TOKEN --approved WORDS --approve-exec NAMES [--allow-root]"}
OPTS = {"plan": ((("--project", "--repo", "--approve-exec")), ()),
        "apply": ((("--project", "--repo", "--plan", "--approved", "--approve-exec")), ("--allow-root",))}


class Stop(Exception):
    """code 2: refused or wrong arguments, 1: it could not go on."""

    def __init__(self, msg, code=1):
        super().__init__(msg)
        self.code = code


def vis(s):
    """So a line from a project cannot hide or reorder what is shown."""
    return "".join(c if c.isprintable() else (c.encode("unicode_escape").decode("ascii") if c != "\t" else "\\t") for c in s)


def library():
    from conformance import library as L
    return L


def timeout():
    try:
        n = int(os.environ.get("QARGI_ENV_TIMEOUT", ""))
    except ValueError:
        return TIMEOUT
    return n if n > 0 else TIMEOUT


def child_env():
    env = PE.pass_env(KEEP)
    env["PATH"] = PE.clean_path()
    return env


def argv_of(cmd, what):
    """A line that needs a shell is refused."""
    try:
        argv = shlex.split(cmd)
    except ValueError as e:
        raise Stop("the %s command is not a command line (%s): %s" % (what, e, vis(cmd)), 2)
    bad = [w for w in argv if re.fullmatch(r"[;&|<>()]+", w)]
    if not argv or bad:
        raise Stop("the %s command needs a shell (%s): commands run without one; put it in a script or a target and name that: %s"
                   % (what, bad[0] if bad else "empty", vis(cmd)), 2)
    return argv


def which(argv0, env, repo):
    if "/" in argv0:
        full = argv0 if os.path.isabs(argv0) else os.path.join(repo, argv0)
        return full if os.path.isfile(full) and os.access(full, os.X_OK) else None
    return shutil.which(argv0, path=env["PATH"])


def head_of(repo, env):
    try:
        r = subprocess.run(["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return "none"
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else "none"


def dry_run(argv, repo, env):
    """(output with stderr, seconds). A non-zero exit, a time out and an output over the cap are Stops."""
    t0, limit = time.time(), timeout()
    with tempfile.TemporaryFile() as out:
        try:
            p = subprocess.Popen(argv, cwd=repo, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            raise Stop("could not run %s: %s" % (vis(argv[0]), e.strerror or "error"))
        try:
            rc = p.wait(limit)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            raise Stop("the dry run did not finish in %d seconds and was stopped (QARGI_ENV_TIMEOUT changes the limit); no plan" % limit)
        size = out.seek(0, 2)
        if size > CAP:
            raise Stop("the dry run printed more than %d KB; no plan" % (CAP // 1024))
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    if rc != 0:
        shown = "\n".join("  " + vis(ln) for ln in text.splitlines()[-20:])
        raise Stop("the dry run exited with status %d; no plan%s" % (rc, ("\nits last lines:\n" + shown) if shown else ""))
    return text, time.time() - t0


def words_of(line):
    """The shell's operators are words of their own."""
    lx = shlex.shlex(line, posix=True, punctuation_chars=True)
    lx.whitespace_split = True
    try:
        return list(lx)
    except ValueError:
        return re.findall(r"&&|\|\||[;|&()]|[^\s;|&()]+", line)


def scan(line, depth=0):
    """(names, privileged) of one line, read as text: a wrapper (sudo, env) and the command it runs are both listed, and sh -c STRING is read again."""
    names, priv, seg, skip = [], False, [], False
    toks = words_of(line) + [";"]
    for t in toks:
        if skip:
            skip = False
            continue
        if re.fullmatch(r"[;&|<>()]+", t):
            if "<" in t or ">" in t:
                skip = True
                continue
            n, p = command(seg, depth)
            names, priv, seg = names + n, priv or p, []
            continue
        seg.append(t)
    return names, priv


def command(words, depth):
    names, priv = [], False
    while words and (re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0]) or words[0] in KEYWORDS):
        words = words[1:]
    if words:
        words = [words[0].lstrip("@-+")] + words[1:]
    while words and words[0]:
        name = words[0]
        if name.endswith(":") and not names:
            break                                           # "make: Nothing to be done" is a label, not a command
        if name in PRIVILEGED:
            priv = True
        if name not in BUILTINS:
            names.append(name)
        if name in SHELLS and "-c" in words[1:] and depth < 2 and words.index("-c") + 1 < len(words):
            n, p = scan(words[words.index("-c") + 1], depth + 1)
            names, priv = names + n, priv or p
        if name not in WRAPPERS:
            break
        words = words[1:]
        while words and (words[0].startswith("-") or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0])):
            words = words[2:] if name in PRIVILEGED and words[0] in SUDO_VALUE_OPTS else words[1:]
    return names, priv


def analyse(text):
    lines, exes = [], set()
    for i, ln in enumerate(text.splitlines(), 1):
        names, priv = scan(ln)
        lines.append((i, ln, priv))
        exes.update(names)
    return {"lines": lines, "executables": sorted(exes)}


def token_of(text, ctx):
    return PE.plan_token(json.dumps({"dry_run_output": text, "dry_run_command": ctx["dry"], "bootstrap_command": ctx["boot"], "repo": ctx["repo"],
                                  "head": ctx["head"], "host": socket.gethostname(), "tools": ctx["tools"]}, sort_keys=True))


def tool_rows(ctx):
    return [(t,) + T.status(t, ctx["repo"]) for t in ctx["tools"]]


def pending(rows):
    return [t for t, state, _ in rows if t["kind"] in ("go", "binary") and state in ("missing", "wrong")]


def say_tools(rows):
    if not rows:
        return
    print("\ntools the roles declare (roles.<role>.tools), %d; apply installs the ones that are missing or wrong, after the bootstrap:" % len(rows))
    for t, state, text in rows:
        print("  %-8s%s   [%s]   %s" % (state, T.label(t), ", ".join(t["roles"]), vis(text)))


def parse(verb, argv):
    valued, flags = OPTS[verb]
    opts, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a in valued and i + 1 < len(argv):
            opts[a] = argv[i + 1]
            i += 2
        elif a in flags:
            opts[a] = True
            i += 1
        else:
            raise Stop(USAGE[verb], 2)
    return opts


def context(verb, opts):
    try:
        project, answers, repo = E.resolve(opts.get("--project"), opts.get("--repo"))
    except E.Problem as e:
        raise Stop(str(e), 2)
    d = E.effective(repo, answers)
    dry, boot = d["commands"]["dry_run_command"]["command"], d["commands"]["bootstrap_command"]["command"]
    if not dry or not boot:
        raise Stop("%s has no %s: add a bootstrap target (qargi env show) or set env.%s" % (
            repo, "bootstrap target" if not boot else "dry-run command", "bootstrap_command" if not boot else "dry_run_command"), 2)
    env = child_env()
    return {"project": project, "repo": repo, "dry": dry, "boot": boot, "dry_argv": argv_of(dry, "dry-run"), "boot_argv": argv_of(boot, "bootstrap"),
            "env": env, "head": head_of(repo, env), "detected": d, "tools": T.declared(answers)}


def say_command(ctx):
    print("environment of %s (%s)" % (ctx["project"] or "no stored project", ctx["repo"]))
    print("dry run:   %s" % vis(ctx["dry"]))
    print("bootstrap: %s" % vis(ctx["boot"]))


def plan(argv):
    opts = parse("plan", argv)
    ctx = context("plan", opts)
    names = sorted({x.strip() for x in opts.get("--approve-exec", "").split(",") if x.strip()})
    first = ctx["dry_argv"][0]
    if names != [first]:
        say_command(ctx)
        print("\nnothing was run. The plan runs the dry-run command in the repository: without a shell, with standard input from /dev/null, a minimal environment")
        print("(%s), and a limit of %d seconds." % (", ".join(sorted(ctx["env"])), timeout()))
        print("A dry run is not harmless: make -n still expands $(shell ...) and runs the recipe lines marked + or holding $(MAKE), and the dry run of the other")
        print("runners evaluates project code as well. Read the project's files, then run the same command with --approve-exec %s." % first)
        if names:
            raise Stop("--approve-exec names %s; the dry-run command's executable is %s" % (", ".join(names), first), 2)
        raise Stop("env plan needs --approve-exec %s" % first, 2)
    if which(first, ctx["env"], ctx["repo"]) is None:
        raise Stop("%s is not on the PATH of the dry run (absolute entries of PATH: %s)" % (vis(first), ctx["env"]["PATH"]), 2)
    text, secs = dry_run(ctx["dry_argv"], ctx["repo"], ctx["env"])
    a = analyse(text)
    tok = token_of(text, ctx)
    say_command(ctx)
    print("ran the dry run in %.1f s: %d lines of output, HEAD %s" % (secs, len(a["lines"]), ctx["head"][:12]))
    priv = [x for x in a["lines"] if x[2]]
    other = [x for x in a["lines"] if not x[2]]
    print("\nprivileged lines (%d): a command in the line is sudo, doas, pkexec, su or run0; apply needs --allow-root" % len(priv))
    for n, ln, _ in priv:
        print("  %4d: %s" % (n, vis(ln)))
    print("\nother lines (%d):" % len(other))
    for n, ln, _ in other:
        print("  %4d: %s" % (n, vis(ln)))
    print("\nexecutables seen in the lines (best effort, read from the text; a recipe can run more than its dry run shows, and a script it calls can call sudo):")
    for x in a["executables"] or ["none"]:
        print("  " + vis(x))
    for label, argv0 in (("dry run", ctx["dry_argv"][0]), ("bootstrap", ctx["boot_argv"][0])):
        print("%s runs %s -> %s" % (label, vis(argv0), which(argv0, ctx["env"], ctx["repo"]) or "not on the PATH"))
    rows = tool_rows(ctx)
    say_tools(rows)
    need = sorted({ctx["dry_argv"][0], ctx["boot_argv"][0]} | exec_for(pending(rows)))
    print("\nplan token: %s   (apply with: qargi env apply --plan %s --approved \"<the user's go-ahead after reading this plan>\" --approve-exec %s%s)"
          % (tok, tok, ",".join(vis(x) for x in need), " --allow-root" if priv else ""))
    return 0


def exec_for(todo):
    return {"go"} if any(t["kind"] == "go" for t in todo) else set()


def install(todo, ctx):
    """go is looked up now, after the bootstrap may have installed it."""
    out = []
    go = which("go", ctx["env"], ctx["repo"])
    for t in todo:
        if t["kind"] == "go":
            if go is None:
                out.append((t, 1, "go is not on the PATH (absolute entries of PATH: %s); not installed" % ctx["env"]["PATH"]))
                continue
            print("running: go install %s@%s" % (t["name"], t["version"]), flush=True)
            rc, text = T.install_go(t, go, ctx["repo"])
        else:
            print("downloading %s -> %s/%s (checked against its sha256)" % (vis(t["url"]), T.BIN_DIR, t["name"]), flush=True)
            rc, text = T.install_binary(t)
        out.append((t, rc, text))
    return out


def audit(verb, detail, opts):
    PE.audit(verb, detail, approved=opts.get("--approved", ""))


def record_name(ctx):
    n = ctx["project"] or re.sub(r"[^A-Za-z0-9._-]", "-", os.path.basename(ctx["repo"]))[:40].lstrip(".-")
    return n or "repository"


def write_record(ctx, entry):
    d = os.path.join(P.state(), "env")
    os.makedirs(d, mode=0o700, exist_ok=True)
    f = os.path.join(d, record_name(ctx) + ".json")
    try:
        with open(f) as fh:
            cur = json.load(fh)
    except (OSError, ValueError):
        cur = {}
    cur = cur if isinstance(cur, dict) else {}
    cur["apply"] = entry
    tmp = "%s.%d.tmp" % (f, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(cur, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, f)
    os.chmod(f, 0o600)
    return f


def check_after(ctx):
    cmd = [sys.executable, "-I"] + (["-B"] if sys.dont_write_bytecode else []) + [os.path.join(HERE, "env.py"), "check", "--repo", ctx["repo"]] + (["--project", ctx["project"]] if ctx["project"] else [])
    print("running: qargi env check", flush=True)
    return subprocess.run(cmd, cwd=ctx["repo"], env=dict(os.environ)).returncode


def apply(argv):
    opts = parse("apply", argv)
    if not opts.get("--plan") or not opts.get("--approved"):
        raise Stop("env apply needs --plan TOKEN and --approved WORDS from a plan you showed to the person (qargi env plan --approve-exec NAME)\n" + USAGE["apply"], 2)
    ctx = context("apply", opts)
    L = library()
    named = set(L.exec_names(opts))
    rows = tool_rows(ctx)
    todo = pending(rows)
    commands = {ctx["dry_argv"][0], ctx["boot_argv"][0]}
    required = commands | exec_for(todo)
    if required - named:
        raise Stop("--approve-exec must name %s (the dry-run and bootstrap executables%s) and does not name %s; nothing was run"
                   % (", ".join(sorted(required)), ", and go for the go tools of the plan" if "go" in required else "", ", ".join(sorted(required - named))), 2)
    for argv0 in sorted(commands):
        if which(argv0, ctx["env"], ctx["repo"]) is None:
            raise Stop("%s is not on the PATH (absolute entries of PATH: %s); nothing was run" % (vis(argv0), ctx["env"]["PATH"]), 2)
    text, _ = dry_run(ctx["dry_argv"], ctx["repo"], ctx["env"])
    a = analyse(text)
    tok = token_of(text, ctx)
    if opts["--plan"] != tok:
        raise Stop("the plan changed since it was made (the dry-run output, the commands, HEAD or the host differ): run qargi env plan again and show it; nothing was run")
    extra = sorted(named - required - set(a["executables"]))
    if extra:
        raise Stop("--approve-exec names %s, which %s neither the dry-run or bootstrap executable nor one the plan listed; nothing was run"
                   % (", ".join(extra), "is" if len(extra) == 1 else "are"), 2)
    priv = [x for x in a["lines"] if x[2]]
    if priv and not opts.get("--allow-root"):
        raise Stop("the plan has %d privileged line(s) (first: %s) and --allow-root is not given; nothing was run" % (len(priv), vis(priv[0][1])), 2)
    say_command(ctx)
    say_tools(rows)
    if os.environ.get("QARGI_DRY_RUN"):
        print("QARGI_DRY_RUN is set: the plan matches and the bootstrap command would run now%s; it was not run"
              % (", then %d tool install(s)" % len(todo) if todo else ""))
        return 0
    detail = "%s %s token %s head %s" % (record_name(ctx), ctx["boot"], tok, ctx["head"][:12])
    audit("env:apply", detail + (" allow-root" if priv else ""), opts)
    print("running: %s   (in %s, with your terminal)" % (vis(ctx["boot"]), ctx["repo"]), flush=True)
    t0, rc = time.time(), None
    try:
        rc = subprocess.run(ctx["boot_argv"], cwd=ctx["repo"], env=ctx["env"]).returncode
    except KeyboardInterrupt:
        rc = 130
    except OSError as e:
        print("qargi: could not run %s: %s" % (vis(ctx["boot_argv"][0]), e.strerror or "error"), file=sys.stderr)
        rc = 127
    audit("env:apply-result", "%s exit %d" % (detail, rc), opts)
    done = install(todo, ctx) if rc == 0 else []
    failed = [(t, msg) for t, trc, msg in done if trc != 0]
    for t, trc, msg in done:
        print("%s: %s" % (T.label(t), "installed" if trc == 0 else "FAILED"), flush=True)
        for ln in msg.splitlines():
            print("  " + vis(ln))
    f = write_record(ctx, {"time": PE.now(), "seconds": round(time.time() - t0, 1), "exit": rc, "command": ctx["boot"],
                           "dry_run_command": ctx["dry"], "token": tok, "head": ctx["head"], "host": socket.gethostname(), "repo": ctx["repo"],
                           "dry_run_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "allow_root": bool(priv),
                           "tools": [{"kind": t["kind"], "name": t["name"], "version": t.get("version"), "exit": trc} for t, trc, _ in done]})
    print("recorded in %s" % f)
    if rc != 0:
        print("qargi: the bootstrap command exited with status %d%s" % (rc, "; the %d tool install(s) were not run" % len(todo) if todo else ""), file=sys.stderr)
        return 1
    if failed:
        print("qargi: %d tool(s) could not be installed: %s" % (len(failed), ", ".join(T.label(t) for t, _ in failed)), file=sys.stderr)
        return 1
    return check_after(ctx)


def main(verb, argv):
    try:
        return {"plan": plan, "apply": apply}[verb](argv)
    except Stop as e:
        print(str(e) if str(e).startswith("usage") else "qargi: " + str(e), file=sys.stderr)
        return e.code
    except library().Failure as e:
        print("qargi: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    print("lib/env_apply.py is the library of qargi env plan and apply; run qargi env", file=sys.stderr)
    sys.exit(2)

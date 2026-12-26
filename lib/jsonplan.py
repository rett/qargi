#!/usr/bin/env python3
"""qargi ... --json: the plan of a gated verb as one JSON object, so the lead does not read a token out of text.

bin/qargi hands every call that carries --json here (the one place; no verb knows about it). The call runs as it would without the flag,
with the same standard input and error, and its standard output is captured and wrapped:

  a plan token     {"verb": "packs seed", "plan": TEXT, "token": HEX, "apply": COMMAND LINE, "exit": N}
  none             {"verb": "packs seed", "plan": null, "token": null, "output": TEXT, "exit": N}

Where the token comes from, never from a search of the printed text (a review prints lines a pack holds, and a pack may hold a line that
looks like a token):

- a pack verb that writes a structured result (skill|tool import, seal and update, which take --plan-out FILE; PLAN_OUT_VERBS): the call is
  run with --plan-out in a private directory made for it (or with the --plan-out FILE the call gives itself), and the token is the one of the
  JSON object the verb writes there ({token, verb, state}: the verb this call names, the state planned, a token of 12 hex digits), only when
  the call succeeded (exit 0) and wrote that file in this call (a FILE that was there before and was not written again gives none). Nothing
  else ever gives such a verb a token, not even a last line of its text that is the token line. TEXT is the output without its last line
  when that line is the token line of that token;
- any other verb: the last line of the output that is not blank, when that whole line is the token line (`plan token: HEX`, then at most a
  hint in parentheses); TEXT is the output without it. A token printed anywhere else (inside a longer line, or followed by more output) is
  no token: the call is wrapped with a null token and its whole text in output.

COMMAND LINE is the call as given, without --json, plus --plan HEX and --approved "<the user's go-ahead>": the flag never supplies the
approval, only the person's words do. A verb that has a form whose token is enough (token or go in its row of lib/approvals.json; the upgrade and the finish of a feature are two) prints a hint that names the token and no
--approved; COMMAND LINE has none then either. A call that already carries --plan or --approved was not asking for a plan: it runs and its output is
wrapped with a null token. A verb that has an option --json of its own (lib/commands.py) is left alone and sees the flag (but `packs check` with
--target or --archive-unmanaged, whose findings and plan are the wrapper's: OWN_JSON_NOT_WITH); a flag written before such a verb
(`qargi packs --json manifest`) is moved after it, so the verb's script never takes it for its verb. The exit status is the verb's.

Usage (from bin/qargi): jsonplan.py AREA ARGUMENT...   (the arguments with --json in them). The program it runs is the bin/qargi beside this lib, never a
name it is given: the guard judges the call by its words.

Library: token_line(text) (the token of a final token line), read_plan_out(path, verb) (the token of a structured result), plan_out_dir()."""
import json, os, re, shlex, shutil, stat, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# a whole line that is the token line: the token, then at most the hint in parentheses ("   (apply with: ...)")
TOKEN_LINE = re.compile(r"plan token: ([0-9a-f]{12,64})(?:[ \t]+\([^\n]*\))?[ \t]*\Z")
PLAN_TOKEN = re.compile(r"[0-9a-f]{12}\Z")        # the token of a structured result (lib/packs_txn.py, plan_out)
PLAN_OUT_MAX = 4096                               # a structured result is read up to this size
GO_AHEAD = "<the user's go-ahead>"
GATE_FLAGS = ("--plan", "--approved")
# the verbs that write their plan as a structured result with --plan-out FILE (lib/packs.sh, lib/packs_txn.py plan_out)
PLAN_OUT_VERBS = {("skill", "import"), ("skill", "seal"), ("skill", "update"), ("tool", "import"), ("tool", "seal"), ("tool", "update")}


def verb_name(args):
    """'AREA VERB' for a call that names a verb the command description knows, else 'AREA'."""
    sys.path.insert(0, HERE)
    import commands as C
    area = args[0] if args else ""
    spec = C.COMMANDS.get(area, {})
    verbs = spec.get("verbs")
    verb = args[1] if len(args) > 1 and isinstance(verbs, dict) and args[1] in verbs else ""
    return (area + " " + verb).strip(), spec, verbs.get(verb) if verb else None


# the options that make a call of a verb that describes --json take the wrapper after all: `packs check PROJECT --json` prints the inventory of the checkout
# itself, but with --target the call is the render check (text, exit 1 on a finding) and with --archive-unmanaged it plans a move and prints a token, which
# are the wrapper's to read
OWN_JSON_NOT_WITH = {("packs", "check"): ("--target", "--archive-unmanaged")}


def has_own_json(spec, verb_spec, args=(), key=("", "")):
    """True when the verb (or, for a command without verbs, the command) documents --json for itself and the call is of the form that prints it."""
    opts = (verb_spec["opts"] if verb_spec else spec.get("opts", []))
    if any(a == w or a.startswith(w + "=") for a in args for w in OWN_JSON_NOT_WITH.get(key, ())):
        return False
    return any(o["flag"] == "--json" for o in opts)


def carries_gate(args):
    return any(a in GATE_FLAGS or a.startswith(tuple(f + "=" for f in GATE_FLAGS)) for a in args)


def last_line(out):
    """(the index of the last line of out that is not blank, its text), or (None, None)."""
    lines = out.split("\n")
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip():
            return i, lines[i]
    return None, None


def token_line(out):
    """The token of out when its last line that is not blank is the token line in full, else None."""
    _, line = last_line(out)
    m = TOKEN_LINE.match(line or "")
    return m.group(1) if m else None


def needs_words(name, out, token):
    """False when the verb NAME has a form that needs no words (lib/approvals.json) and the hint of the final token line has the token and no --approved."""
    sys.path.insert(0, HERE)
    import approvals
    row = ((approvals.load() or {}).get("verbs") or {}).get(name) or {}
    _, line = last_line(out)
    return not ((row.get("token") or row.get("go")) and "--plan " + token in (line or "") and "--approved" not in line)


def plan_text(out, token):
    """The output without its last line when that line is the token line of token."""
    i, line = last_line(out)
    lines = out.split("\n")
    if i is not None and token_line(out) == token:
        del lines[i]
    return "\n".join(lines).strip("\n")


def plan_out_dir():
    """A new private directory (mode 700, of this user) for a structured result: the caller removes it."""
    return tempfile.mkdtemp(prefix="qargi-plan-out.")


def read_plan_out(path, verb):
    """The token of the structured result a pack verb wrote to path (--plan-out): one JSON object {token, verb, state} of the verb named, in
    the state planned, with a token of 12 hex digits; else None (no result, a result of another verb, a verb that planned nothing). The
    file is opened without following a link and must be a regular file of this user."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            return None
        data = os.read(fd, PLAN_OUT_MAX + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(data) > PLAN_OUT_MAX:
        return None
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(doc, dict) or set(doc) != {"token", "verb", "state"} or doc["verb"] != verb or doc["state"] != "planned":
        return None
    token = doc["token"]
    return token if isinstance(token, str) and PLAN_TOKEN.match(token) else None


def plan_out_given(args):
    """(whether the call gives --plan-out itself, the FILE it gives or None when the option has no value)."""
    for i, a in enumerate(args):
        if a == "--plan-out":
            return True, args[i + 1] if i + 1 < len(args) else None
        if a.startswith("--plan-out="):
            return True, a[len("--plan-out="):] or None
    return False, None


def file_identity(path):
    """What tells one file at path from the next (device, inode, change times, size), None when there is none: a verb writes its result
    beside the file and renames it over, so a result written by the call has another identity than whatever was there before it."""
    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return None
    return (st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)


def main(argv):
    qargi, given = os.path.join(os.path.dirname(HERE), "bin", "qargi"), argv
    args = [a for a in given if a != "--json"]
    name, spec, vspec = verb_name(args)
    env = dict(os.environ, QARGI_NO_JSON_WRAP="1")          # bin/qargi takes it out again: nothing below this call sees it
    area, verb = (args[0] if args else ""), (args[1] if len(args) > 1 else "")
    if has_own_json(spec, vspec, args[2:], (area, verb)):
        if vspec is not None and given[:2] != args[:2]:   # `packs --json manifest`: a flag where the verb goes would reach the verb's script as its verb (which
            given = args[:2] + ["--json"] + args[2:]       # can make the state before it says so); the call goes on in the verb's own form, the flag after the verb
        os.execve(qargi, [qargi] + given, env)
    converted = (area, verb) in PLAN_OUT_VERBS and not carries_gate(args)
    given, path = plan_out_given(args) if converted else (False, None)
    work = plan_out_dir() if converted and not given else None
    if work:
        path = os.path.join(work, "plan.json")
    before = file_identity(path) if given and path else None
    try:
        extra = ["--plan-out", path] if work else []
        r = subprocess.run([qargi] + args + extra, stdout=subprocess.PIPE, env=env)
        out = r.stdout.decode("utf-8", "replace")
        if carries_gate(args):
            token = None
        elif converted:              # the structured result alone: of a call that succeeded, written by this call
            after = file_identity(path) if path else None
            token = read_plan_out(path, "%s %s" % (area, verb)) if r.returncode == 0 and after is not None and after != before else None
        else:
            token = token_line(out)
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
    code = r.returncode if r.returncode >= 0 else 128 - r.returncode
    if token:
        apply = " ".join(["qargi"] + [shlex.quote(a) for a in args] + ["--plan", token]
                         + (["--approved", '"%s"' % GO_AHEAD] if needs_words(name, out, token) else []))
        doc = {"verb": name, "plan": plan_text(out, token), "token": token, "apply": apply, "exit": code}
    else:
        doc = {"verb": name, "plan": None, "token": None, "output": out, "exit": code}
    sys.stdout.write(json.dumps(doc) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""qargi ... --json: run a gated verb and wrap its plan as one JSON object {verb, plan, token, apply | output, exit}.

jsonplan.py AREA ARGUMENT..., from bin/qargi; the exit status is the verb's. The token is never searched for in the text, since a review prints lines a pack
holds: it comes from the --plan-out result of a pack verb, or for any other verb from a last line that is the token line in full. The `apply` line never
supplies an approval. The program run is the bin/qargi beside this lib, never a name it is given: the guard judges the call by its words."""
import json, os, re, shlex, shutil, stat, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# a whole line: the token, then at most the hint in parentheses
TOKEN_LINE = re.compile(r"plan token: ([0-9a-f]{12,64})(?:[ \t]+\([^\n]*\))?[ \t]*\Z")
PLAN_TOKEN = re.compile(r"[0-9a-f]{12}\Z")
PLAN_OUT_MAX = 4096
GO_AHEAD = "<the user's go-ahead>"
GATE_FLAGS = ("--plan", "--approved")
# lib/packs_txn.py plan_out; nothing but that result ever gives these verbs a token
PLAN_OUT_VERBS = {("skill", "import"), ("skill", "seal"), ("skill", "update"), ("tool", "import"), ("tool", "seal"), ("tool", "update")}


def verb_name(args):
    sys.path.insert(0, HERE)
    import commands as C
    area = args[0] if args else ""
    spec = C.COMMANDS.get(area, {})
    verbs = spec.get("verbs")
    verb = args[1] if len(args) > 1 and isinstance(verbs, dict) and args[1] in verbs else ""
    return (area + " " + verb).strip(), spec, verbs.get(verb) if verb else None


# with these options the verb prints text and a plan, not its own JSON, so the wrapper takes the call
OWN_JSON_NOT_WITH = {("packs", "check"): ("--target", "--archive-unmanaged")}


def has_own_json(spec, verb_spec, args=(), key=("", "")):
    opts = (verb_spec["opts"] if verb_spec else spec.get("opts", []))
    if any(a == w or a.startswith(w + "=") for a in args for w in OWN_JSON_NOT_WITH.get(key, ())):
        return False
    return any(o["flag"] == "--json" for o in opts)


def carries_gate(args):
    return any(a in GATE_FLAGS or a.startswith(tuple(f + "=" for f in GATE_FLAGS)) for a in args)


def last_line(out):
    lines = out.split("\n")
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip():
            return i, lines[i]
    return None, None


def token_line(out):
    """None unless the last line that is not blank is the token line in full."""
    _, line = last_line(out)
    m = TOKEN_LINE.match(line or "")
    return m.group(1) if m else None


def needs_words(name, out, token):
    """False when lib/approvals.json has a form of the verb that needs no words and the token line's hint shows it."""
    sys.path.insert(0, HERE)
    import approvals
    row = ((approvals.load() or {}).get("verbs") or {}).get(name) or {}
    _, line = last_line(out)
    return not ((row.get("token") or row.get("go")) and "--plan " + token in (line or "") and "--approved" not in line)


def plan_text(out, token):
    i, line = last_line(out)
    lines = out.split("\n")
    if i is not None and token_line(out) == token:
        del lines[i]
    return "\n".join(lines).strip("\n")


def plan_out_dir():
    """The caller removes it."""
    return tempfile.mkdtemp(prefix="qargi-plan-out.")


def read_plan_out(path, verb):
    """None unless it is a plain file of this user with a planned result of exactly this verb."""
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
    """(whether --plan-out is given, its FILE or None)."""
    for i, a in enumerate(args):
        if a == "--plan-out":
            return True, args[i + 1] if i + 1 < len(args) else None
        if a.startswith("--plan-out="):
            return True, a[len("--plan-out="):] or None
    return False, None


def file_identity(path):
    """The verb renames its result into place, so a result of this call has another identity than what was there before."""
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
        if vspec is not None and given[:2] != args[:2]:   # `packs --json manifest`: the verb's script would take the flag for its verb
            given = args[:2] + ["--json"] + args[2:]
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
        elif converted:              # only of a call that succeeded, and written by this call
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

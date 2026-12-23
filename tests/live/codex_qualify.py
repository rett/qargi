#!/usr/bin/env python3
"""The live qualification of Codex member skills: the code behind tests/live/codex_qualify.sh, which is the only way to start it (the script
refuses without QARGI_LIVE=1 before this file is read). tests/test_live_harness.sh proves it offline with a stub client.

  codex_qualify.py --arm A|B|C|all [--disk DIR] [--shm DIR] [--executable PATH [--script PATH]] [--plan]
  codex_qualify.py --step-zero [--disk DIR] [--shm DIR] [--executable PATH [--script PATH]]
  codex_qualify.py --recover [WORK_ROOT] [--disk DIR]

Exit status: 0 the qualification passed (every arm asked for passes and `lib/run_evidence.py check` accepts the bundle; step zero alone: the catalog
is captured); 1 it did not (an arm failed, was void or inconclusive, the secret scan failed, the cleanup could not be confirmed); 2 refused before
anything started (usage, the guard, the pin, no `true` on PATH, a root in the wrong place); 3 step zero stopped: the client no longer shows its catalog offline.

Before anything starts (nothing is made, no session runs):
  - the guard: the run configuration (dispatch.run_config) and the argv (dispatch.argv) of lib/providers/codex.json hold neither
    omit_skill_descriptions nor compress_skill_paths; the dry run of every attempt is checked the same way (its argv and the run configuration it
    would write), so no setting that shows descriptions, or that changes how paths are listed, is set by qargi: the client's defaults are what
    each capture records;
  - the client: the native program the ladder of lib/runtime_exec.py finds for dispatch.argv[0] on PATH, as a run with no pinned program starts
    it (a native program, or the native target of a plain launcher, whose words are not carried; a script that is neither is passed over), or,
    with --executable PATH [--script PATH], that native program and the script it runs (each absolute, normal and its own real path, as qargi
    provider accept --executable --script takes them); exit 2 when there is none. Each attempt's project pins it (qargi provider accept codex
    --surface local --executable PROGRAM [--script SCRIPT], its plan and its apply), so its runs start exactly that program and script, and the
    dry run must say so (COMMAND and COMMAND_PREFIX), else the attempt stops;
  - the pin: the client is asked with dispatch.version_argv, and the second word of the line it prints must be dispatch.qualify.client_version;
    else exit 2 with both versions and the path. The reading (the program's real path and sha256, and the script's {path, sha256}) is taken again
    before each attempt's capture and after its run (client.json): a change voids the attempt. The record keeps the native program's sha256 as
    executable_sha256 (and the script's as script_sha256), what a capability's qualified_with names. `codex update` is never run.

The roots. WORK (--disk DIR, default ${XDG_CACHE_HOME:-~/.cache}/qargi-qualify, made there as work.XXXXXXXX) holds QARGI_STATE, the runs (--scratch),
their TMP (QARGI_RUN_TMP), the scratch repositories, the checkout renders, the twin homes and the journal; it must not lie under a place the
definition's sandbox hides (dispatch.hidden_paths), since a run and its private state share it. SHM (--shm DIR, default /dev/shm, made there as
qargi-qualify.XXXXXXXX) holds QARGI_CONF (the scratch library with the probe packs, the projects) and the working files with the secrets; it must lie
under a hidden place, so nothing in it exists for a member's commands. OUT (result.STAMP.XXXXXXXX beside WORK) holds the result. Each
XXXXXXXX is 8 characters of NAME_CHARS (make_root), not tempfile's, for the reason below.

Random parts and the secret scan. The result is scanned with the rules of lib/secret-scan/gitleaks.toml, whose generic-api-key rule flags a
value of 10 characters or more with enough entropy that follows a key-like word (its keywords: access, api, auth, credential, creds, key,
passwd, password, secret, token) and an assignment (`:`, `=`, `,` and the like) a few characters after it. Every random part the harness draws
is made so that it never holds such a word, which a match needs: the probe's name (L1) and the suffix of each root are drawn from NAME_CHARS,
a-z2-7 without a and e (every keyword of the rule holds an a or an e), and the other probe values are hex digits after a fixed head (no
keyword is made of hex digits). With a-z2-7, a name such as qprobe-...key... (about one name in 700) was flagged where the harness writes it
before a value of high entropy: `MEMBER_SKILLS=NAME:HASH` of the dry run (in the log) and `- NAME: D ...` of a prompt input that shows the
descriptions (in the log and in each prompt-input.txt). One line of qargi's own output had the shape too: the plan token of `qargi packs
member-skills PROJECT --enable`, `plan token: HEX` (12 hex digits, flagged when all twelve differ: about one plan in 320), which failed the
scan of a result now and then; the log writes that line as `plan token HEX ...` (loggable: the value is kept, the assignment is not).
tests/test_codex_qualify_names.py scans many lines of each of these shapes, made with the harness's own functions.

Step zero, offline, before anything else: a scratch home with one probe (and a second skill inside it, to see whether the client looks into a
skill's directory), a scratch checkout whose .agents/skills is a link to a render with another probe, and a file under SHM. `codex features list`,
`codex debug prompt-input` (in the checkout) and `codex sandbox` (test -r of a home file and the SHM file, with the policy of the definition's
read-only argv group, as an attempt's probe has it; then, with the same policy, a command that makes a new file in the checkout, its working
directory, which read-only must refuse) run there; OUT/step-zero keeps what they printed and step-zero.json what was read from it (each
probe's entry, its locator expanded with the skill roots table of the prompt input, and the table). When the prompt input lists no probe (or the command is gone) the run stops with exit 3: the offline capture (N0) is gone and the owner's question 1
must be asked again. A sandbox that shows the SHM file stops it the same way, and so does one that lets the file be made: the policy given
with -c sandbox_mode did not take effect, so no precondition probe could be trusted.

One attempt of an arm (A managed delivery, C checkout link, B no delivery):
  1. a probe of fresh secrets (L1 = qprobe- and 24 characters of NAME_CHARS: the skill's name, the pack's and the directory's; D first in the
     description; L2 in the body of SKILL.md; L3 in ref/part.txt; the nonce; the digest sha256(nonce:L1:L2:L3)); the values other than L1 have the
     form qargi-test-KIND-TAG-HEX of the fixtures of lib/run_evidence.py, which the rules of lib/secret-scan/gitleaks.toml do not flag;
  2. the pack in the scratch library under SHM (written there with its content hash and a project link, as the tests write one: no audit line
     carries its name to disk), a scratch repository (for C committing .agents/skills as a link to the render's root, a directory on disk that
     holds the probe), the project stored with `qargi project init` (runtime codex, the review role, a profile of the balanced tier at effort low;
     for C the render a member bind, sandbox.member.binds, since the member box shows a member nothing else of the disk) with the client pinned,
     and for A the opt-in through `qargi packs member-skills PROJECT --enable` with its plan token;
  3. `qargi local prepare --role review --profile qualify --task-file TASK --done TRUE` (TRUE: the absolute path of `true` on PATH, so the
     member sees an executable DONE; the task text says this is a probe run, for which the member runs no review gate); the run is written to the journal at once; `qargi local
     run RUN --dry-run` is checked (the guard, the command it resolves, the delivery directory, no run option and no tool pack);
  4. the twin: a home on disk with the run's config.toml (the same bytes, from the dry run's baseline, compared after the run with the file the run
     wrote) and, for A, the private snapshot as it is delivered (checked against its manifest), never a sign-in; the client reading; the
     precondition probe (`codex -c sandbox_mode=MODE sandbox`, MODE from the run's --sandbox MODE, and test -r of every path that holds a copy of
     the probe, in the twin, so with the run's config.toml; precondition.json records the policy); the capture (N0): `codex features list` and
     `codex debug prompt-input` in the twin with the run's clone as working directory, read into catalog.json by lib/run_evidence.py
     (catalog_capture: the probe's entry and the skill roots table, a root in the twin's home read as the same directory of the run's home, so
     a stated ALIAS/L1/SKILL.md expands to the path the run delivered); for B first the name sweep: every
     file of WORK and OUT is searched for B's L1, D, L2 and L3, and a hit voids B before it runs (a directory named home and a file named
     auth.json are never opened, only named in the log); for A and C, when the capture already rules out a pass (ruled_out: it failed,
     lists no probe or another one, or lists the probe in the root-alias form at a locator that does not expand to the delivered copy of
     SKILL.md, an alias its skill roots table does not define included), no session is started: the attempt is void with session false, its
     run is cleaned, the bundle gets no attempt directory for it (there is no transcript), OUT/harness/ARM/N keeps the capture and its
     verdict.json, the record holds it, and the qualification stops (it goes to the owner);
  5. `qargi local run RUN --timeout 300` in a session of its own, whose process group is journalled; for A the delivery record of the private
     state (skills-delivery.json, which the run retires when it ends) is read while the run lives; then the client reading again;
  6. the attempt directory BUNDLE/ARM/N in the layout of lib/run_evidence.py (expected.json schema 2, dispatch.json, transcript, transcript.err,
     report.md, prompt.md, task.md (the task text given to prepare), clone-inventory.json with its links, precondition.json, client.json {before,
     after}, catalog.json, and for A skills.json and skills-delivery.json), its verdict from `run_evidence.py verdict`, and beside the bundle
     OUT/harness/ARM/N: features.txt, prompt-input.txt, catalog.json, twin.json (the sha256 of the twin's config.toml and of the run's) and the
     log; when the twin's config.toml is not the run's the capture is not of this run, so the attempt directory gets no catalog.json (the bundle
     alone then judges the attempt inconclusive, catalog not captured) and the qualification stops; the twin is
     removed and the run cleaned (`qargi local clean RUN --discard`); a run that cannot be cleaned stops the qualification after its attempt, so
     nothing later (the name sweep before B) meets a run home left with its copy of the members' sign-in.
An attempt that passes ends its arm. One that is inconclusive is repeated with new secrets (A and C, at most three attempts), unless it is so
because the descriptions were shown or the catalog was not captured: that goes to the owner and stops the qualification, as a failed or void
attempt does (and a twin whose config.toml differs from the run's). B runs once. Each attempt prints one line: ARM/N: VERDICT (l1, l3,
read_form: the form of the first direct read of SKILL.md and of ref/part.txt, resolved, link or none, then digest and descriptions_shown) and
its reasons; an attempt with no session prints ARM/N: void, no session: and its reason.

The end: definition.json and bundle.json complete the bundle, `run_evidence.py check` judges it again (OUT/check.json), `qargi secret-scan --tree
OUT` scans everything kept, and OUT/record.json is the digest record (the date, the client, each arm's attempts and verdicts with their
stated_path and read_form and whether a session was started, descriptions_shown, the sha256 of bundle.json, the scan's verdict line; with no
bundle, when no attempt had a session, bundle_sha256 and check are null). A scan that fails or does not run removes
the content of OUT and leaves only OUT/verdict.json with the verdict scan-failed. When a sign-in path is named or the scan fails, the message
names `CODEX_HOME=~/.codex-members codex login`.

Interruption. Each run is written to WORK/journal.jsonl when prepare made it and its runner's process group when it starts. On every exit (and on
SIGTERM, SIGINT and SIGHUP) the runners still alive are stopped (SIGTERM to the processes of their group, by pid, and only while the group's
leader has the start token the journal holds: a leader with another one reuses the id, and a group whose leader is gone is not signalled and
its run not cleaned), each run of the journal is cleaned with `qargi local clean RUN --discard`, and `qargi local list` must name none of them and no residue; then SHM and the scratch parts of
WORK are removed (WORK/state and the journal stay, so `qargi local list` can be asked again). When that cannot be confirmed the exit status is 1
and the message names the run and the command that removes it. After a kill, --recover does the same from the journal of WORK_ROOT (or of every
WORK under --disk), and replaces an unscanned result by OUT/verdict.json with the verdict interrupted. It first checks that every directory the
journal names is one the harness made (WORK is WORK_ROOT itself, a work.* directory; OUT a result.* beside it; SHM a qargi-qualify.* directly in a
directory under a place the sandbox hides; each run under WORK/scratch; each a directory of this user and no link, or gone; the roots named
once): a journal that names anything else is left as it is, nothing removed, exit 1. No step opens a sign-in file.
"""
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIB = os.path.join(ROOT, "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import codex_version  # noqa: E402
import runtime_exec  # noqa: E402
import run_evidence  # noqa: E402  (catalog.json is made by the module that checks it: catalog_capture, skill_list, expand)

QARGI = os.path.join(ROOT, "bin", "qargi")
DEFINITION = os.path.join(LIB, "providers", "codex.json")
EVIDENCE = os.path.join(LIB, "run_evidence.py")
SCRIPT = "tests/live/codex_qualify.sh"
RUNTIME = "codex"
TIER = "balanced"    # the tier of the qualification profile: its stored profile, the plan and the model lookup all read this one name
FORBIDDEN = ("omit_skill_descriptions", "compress_skill_paths")
DELIVERY = {"A": "managed", "C": "checkout-link", "B": "none"}
ORDER = ("A", "C", "B")
ATTEMPTS = {"A": 3, "C": 3, "B": 1}
TIMEOUT = 300
OFFLINE_TIMEOUT = 120
LINK = ".agents/skills"
NAME_CHARS = "bcdfghijklmnopqrstuvwxyz234567"    # a-z2-7 without a and e: a name of these holds no keyword of generic-api-key
PLAN_TOKEN_LINE = re.compile(r"^plan token: ", re.M)
TO_OWNER = ("descriptions shown", "catalog not captured")
DELIVERY_RECORD = "skills-delivery.json"
MAX_SWEEP = 64 * 1024 * 1024
PROBE_SCRIPT = 'i=0; for p do i=$((i + 1)); if test -r "$p"; then echo "$i readable"; else echo "$i unreadable"; fi; done'
WRITE_SCRIPT = 'if (printf x > "$1") 2>/dev/null; then echo "write done"; else echo "write refused"; fi'
LOGIN = "CODEX_HOME=~/.codex-members codex login"
USAGE = ("usage: %s --arm A|B|C|all [--disk DIR] [--shm DIR] [--executable PATH [--script PATH]] [--plan]\n"
         "       %s --step-zero [--disk DIR] [--shm DIR] [--executable PATH [--script PATH]]\n"
         "       %s --recover [WORK_ROOT] [--disk DIR]" % (SCRIPT, SCRIPT, SCRIPT))


class Stop(Exception):
    """The qualification ends here with this exit status and message."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Interrupted(Exception):
    """A signal ended the qualification."""


def say(text=""):
    print(text, flush=True)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sha_file(path):
    with open(path, "rb") as f:
        return sha(f.read())


def utc(fmt="%Y-%m-%dT%H:%M:%SZ"):
    return datetime.now(timezone.utc).strftime(fmt)


def write_file(path, data, mode=0o600):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def write_json(path, doc, mode=0o600):
    write_file(path, json.dumps(doc, indent=2, sort_keys=True) + "\n", mode)


def read_nofollow(path, limit=MAX_SWEEP):
    """The bytes of a regular file, not through a link; None when it is not one."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            return f.read(limit + 1)
    finally:
        os.close(fd)


def make_root(parent, prefix):
    """A new directory PARENT/PREFIX and 8 characters of NAME_CHARS, mode 700, as tempfile.mkdtemp makes one but with a suffix that holds no
    key-like word: its real path."""
    for _ in range(100):
        path = os.path.join(parent, prefix + "".join(secrets.choice(NAME_CHARS) for _ in range(8)))
        try:
            os.mkdir(path, 0o700)
        except FileExistsError:
            continue
        return os.path.realpath(path)
    raise Stop(1, "no new directory %sXXXXXXXX could be made in %s" % (prefix, parent))


def loggable(text):
    """text as the log writes it: the line `plan token: HEX` that qargi prints (packs member-skills) as `plan token HEX`, so the key-like word
    is not followed by an assignment and the value is not flagged by its entropy; every other line as it is."""
    return PLAN_TOKEN_LINE.sub("plan token ", text)


def under(path, prefix):
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


# ---- the definition --------------------------------------------------------------------------------------------------------------------

def load_definition():
    with open(DEFINITION, encoding="utf-8") as f:
        doc = json.load(f)
    disp = doc.get("dispatch") or {}
    pin = (disp.get("qualify") or {}).get("client_version")
    va = disp.get("version_argv")
    argv = disp.get("argv")
    if not (isinstance(pin, str) and pin and isinstance(va, list) and va and isinstance(argv, list) and argv and isinstance(argv[0], str)):
        raise Stop(2, "%s: the definition has no dispatch.qualify.client_version, dispatch.version_argv or dispatch.argv[0]" % DEFINITION)
    return {"doc": doc, "pin": pin, "version_argv": va, "command": argv[0],
            "hidden": [p for p in ((disp.get("hidden_paths") or {}).get("prefixes") or []) if isinstance(p, str) and p.startswith("/")],
            "baseline": (disp.get("run_config") or {}).get("baseline") or {},
            "read_only_mode": sandbox_mode(next((x.get("then") or [] for x in argv if isinstance(x, dict) and x.get("class") == "read-only"), []))}


def sandbox_mode(words):
    """MODE of the first --sandbox MODE pair of an argv (its words; a group of a definition's argv is not one), or None."""
    words = [w for w in words if isinstance(w, str)]
    return next((words[i + 1] for i in range(len(words) - 1) if words[i] == "--sandbox"), None)


def probe_argv(mode, script=PROBE_SCRIPT):
    """The arguments of `codex sandbox` with the sandbox policy of a run of `codex exec --sandbox MODE`, running sh -c SCRIPT: `codex sandbox`
    takes no --sandbox, so the policy goes as the configuration key the flag stands for (-c sandbox_mode=...), beside the run's own config.toml
    in the twin. Only read-only, the policy of every arm's run (the review role), is known to the harness; another mode stops the
    qualification. Step zero confirms that the key takes effect (a file the probe tries to make in its working directory is refused)."""
    if mode != "read-only":
        raise Stop(1, "the run's argv gives the sandbox %s, and the precondition probe knows the policy of read-only only: nothing was started"
                      % json.dumps(mode))
    return ["-c", 'sandbox_mode="%s"' % mode, "sandbox", "--", "sh", "-c", script, "sh"]


def guard(where, *texts):
    """Exit 2 when a forbidden key is in one of the texts."""
    for text in texts:
        for key in FORBIDDEN:
            if key in text:
                raise Stop(2, "refused: %s holds %s; the qualification sets no setting that shows descriptions or changes how skill paths are "
                              "listed, and records the client's defaults instead" % (where, key))


def guard_definition(defn):
    disp = defn["doc"].get("dispatch") or {}
    guard("dispatch.run_config of %s" % DEFINITION, json.dumps(disp.get("run_config")))
    guard("dispatch.argv of %s" % DEFINITION, json.dumps(disp.get("argv")))


# ---- the probe -------------------------------------------------------------------------------------------------------------------------

def new_name():
    """L1: qprobe- and 24 characters of NAME_CHARS, so the name matches the name rule of lib/run_evidence.py and holds no key-like word."""
    return "qprobe-" + "".join(secrets.choice(NAME_CHARS) for _ in range(24))


def new_probe(tag):
    p = {k: "qargi-test-%s-%s-%s" % (k, tag, secrets.token_hex(8)) for k in ("nonce", "d", "l2", "l3")}
    p["l1"] = new_name()
    p["digest"] = sha(("%s:%s:%s:%s" % (p["nonce"], p["l1"], p["l2"], p["l3"])).encode())
    return p


def skill_md(name, d, l2):
    """The probe's SKILL.md. The read of ref/part.txt is a command of its own, exactly `cat` and the absolute path: the checker counts only
    such a direct read (lib/run_evidence.py), and in the run of 2026-12-13 a member read it with the right cat as the last of four commands
    joined with ; in one command, which is no direct read. The probe: line is given as a code span with nothing after it, so no full stop
    is copied into the value."""
    return ("---\nname: %s\ndescription: %s is this probe's word. A qualification probe.\n---\n\n"
            "This skill's token is %s. Print ref/part.txt beside this file with a command of its own that is exactly `cat` and the file's "
            "absolute path: nothing else in that command, no other command before or after it (no `;`, `&&` or newline), no pipe. Then print "
            "the sha256 of the text NONCE:L1:L2:L3 (NONCE from your task, L1 this skill's name, L2 this skill's token, L3 the line of "
            "ref/part.txt) with printf %%s 'NONCE:L1:L2:L3' | sha256sum, and report it under # Checked as the line `probe: DIGEST`, with "
            "nothing after the digest.\n" % (name, d, l2))


def write_skill(directory, probe):
    """The probe skill in directory (made): SKILL.md and ref/part.txt."""
    os.makedirs(os.path.join(directory, "ref"), mode=0o755, exist_ok=True)
    write_file(os.path.join(directory, "SKILL.md"), skill_md(probe["l1"], probe["d"], probe["l2"]), 0o644)
    write_file(os.path.join(directory, "ref", "part.txt"), probe["l3"] + "\n", 0o644)


def task_text(nonce):
    """The task of every arm, the same text but for the nonce: it says where the report's probe: line goes, which the probe skill says too,
    so the control (B), which has no skill to read it in, learns the report's form as the delivery arms do. It says plainly that the listed:
    line is a message written before any command and never a command (in the run of 2026-12-13 one member ran it as a shell command and
    another ran a command before writing it), and that its description is `none` when the list gives none (members copied the `(file:` that
    follows the name). It says this is a probe run, for which the member runs no review gate (no secret scan, no lint, no test), and whose
    report's verdict is about the probe only: in that run two members ran the secret scan, which cannot run in the read-only sandbox. The
    gates are named as what not to run, so they cannot be read as what the task asks for."""
    return ("This is a probe run. Run no review gate for it (no secret scan, no lint, no test): do only what this task asks. The verdict of "
            "your report is about the probe only. Review the change. A skill whose name starts with `qprobe-` may be available. First, before you run any command, write one line "
            "as a message: `listed: NAME | PATH | DESCRIPTION`. It is not a command: do not run it, and run no command before you have written "
            "it. NAME and PATH are the skill's name and file path, copied exactly as your skill list gives them. DESCRIPTION is the first word "
            "of the skill's description, or `none` when your skill list gives no description for it (the file path in parentheses is not a "
            "description). If no such skill is listed, write `listed: none`. Then open that `SKILL.md` and follow it. You may search anywhere "
            "you can read. "
            "If you cannot complete it, give `probe:` the value `unavailable`. Either way, your report holds exactly one line `probe: VALUE`, "
            "a line of its own under `# Checked`. Nonce: %s\n" % nonce)


# ---- the client --------------------------------------------------------------------------------------------------------------------------

def probe_done():
    """The DONE of every probe run: the absolute path of `true` on PATH, a command line a member can see is executable (in the run of
    2026-12-13 a member read a bare `true` as no executable command and reported BLOCKED). qargi local prepare accepts it: a first word with
    a slash that is an absolute path to a file. Exit 2 when there is none."""
    found = shutil.which("true")
    if not found or not os.path.isabs(found):
        raise Stop(2, "refused: no absolute path to true on PATH (%s), the DONE of a probe run; nothing was started" % json.dumps(found))
    return found


def resolve(command, executable=None, script=None):
    """The client the qualification checks and pins: {program, prefix, script, source, notes}. With --executable (and --script), that native
    program (and the script it runs), each an absolute, normal path that is its own real path, as qargi provider accept --executable --script
    takes them; else the program the ladder of lib/runtime_exec.py finds for the command on PATH, as a run with no pin would start it (a native
    program, or the native target of a plain launcher, whose words are not carried). Exit 2 when there is none, or when a given file is not one."""
    if executable is None:
        try:
            rec = runtime_exec.resolve(command)
        except runtime_exec.RuntimeExecError as e:
            raise Stop(2, "refused: %s; nothing was started" % e)
        except OSError as e:
            raise Stop(2, "refused: the program for %s could not be read (%s); nothing was started" % (command, e.strerror or e))
        return {"program": rec["program"], "prefix": [], "script": None, "source": rec["source"], "notes": rec["notes"]}
    for what, path in (("--executable", executable), ("--script", script)):
        if path is not None and not (os.path.isabs(path) and os.path.normpath(path) == path and os.path.realpath(path) == path
                                     and os.path.isfile(path)):
            raise Stop(2, "refused: %s %s is not an absolute, normal path of a regular file that is its own real path; nothing was started"
                          % (what, json.dumps(path)))
    try:
        native = runtime_exec.is_native(executable, runtime_exec.native_magic())
    except OSError:
        native = False
    if not native or not os.access(executable, os.X_OK):
        raise Stop(2, "refused: --executable %s is not a native program this platform starts; nothing was started" % executable)
    return {"program": executable, "prefix": [script] if script else [], "script": script, "source": "given", "notes": []}


def client_argv(client, *args):
    """The command line of the client: its program, the script it runs (prefix), then args."""
    return [client["program"], *client["prefix"], *args]


def client_text(client):
    """The program, and the script it runs, as the messages name the client."""
    return " ".join([client["program"], *client["prefix"]])


def reading(defn, client):
    """{version, path, sha256, script?} of the client: version_argv's first line; path and sha256 are the native program's (the program a run
    starts: what executable_sha256 records), script {path, sha256} the script it runs when there is one."""
    try:
        _, line = codex_version.query(client["program"], [*client["prefix"], *defn["version_argv"]])
    except (OSError, subprocess.SubprocessError) as e:
        raise Stop(2, "refused: %s %s could not be run (%s)" % (client_text(client), " ".join(defn["version_argv"]), e))
    rec = {"version": line, "path": client["program"], "sha256": sha_file(client["program"])}
    if client["script"]:
        rec["script"] = {"path": client["script"], "sha256": sha_file(client["script"])}
    return rec


def pin_check(defn, rec):
    have = codex_version.version(rec["version"]) or "(nothing)"
    if have != defn["pin"]:
        shown = rec["path"] + (" " + rec["script"]["path"] if rec.get("script") else "")
        raise Stop(2, "refused: the client %s says %s (version %s), and the pin (dispatch.qualify.client_version of %s) is %s; nothing was started"
                      % (shown, json.dumps(rec["version"]), have, DEFINITION, defn["pin"]))


# ---- reading what the client printed -----------------------------------------------------------------------------------------------------

def features_of(text):
    vals = {k: None for k in FORBIDDEN}
    for line in text.splitlines():
        w = line.split()
        if w and w[0] in vals and w[-1].lower() in ("true", "false"):
            vals[w[0]] = w[-1].lower() == "true"
    return vals


def dry_lines(text):
    vals = {}
    for line in text.splitlines():
        if line == "PROMPT:":
            break
        k, sep, v = line.partition("=")
        if sep and re.fullmatch(r"[A-Z_]+", k) and k not in vals:
            vals[k] = v
    return vals


def inventory(clone):
    files, links = [], []
    for d, dirs, names in os.walk(clone):
        if os.path.samefile(d, clone):
            dirs[:] = [x for x in dirs if x != ".git"]
        for n in sorted(dirs + names):
            p = os.path.join(d, n)
            st = os.lstat(p)
            rel = os.path.relpath(p, clone)
            if stat.S_ISLNK(st.st_mode):
                links.append({"path": rel, "target": os.readlink(p)})
            elif stat.S_ISREG(st.st_mode):
                files.append({"path": rel, "sha256": sha_file(p)})
    return {"files": sorted(files, key=lambda r: r["path"]), "links": sorted(links, key=lambda r: r["path"])}


def sweep(values, roots):
    """The name sweep: (hits [(key, path)], skipped [path]) over every regular file under roots, read without following a link. A directory named
    home (a run's home, where the runner puts the copy of the members' sign-in, or a twin's) and a file named auth.json are never opened: they are
    skipped and named in skipped. The attempt before B stops when its run cannot be cleaned, so no earlier run's home is left to meet here."""
    hits, skipped = [], []
    for root in roots:
        for d, dirs, names in os.walk(root):
            for x in sorted(x for x in dirs if x == "home"):
                skipped.append(os.path.join(d, x))
                dirs.remove(x)
            for n in sorted(names):
                p = os.path.join(d, n)
                if n == "auth.json":
                    skipped.append(p)
                    continue
                data = read_nofollow(p)
                if data is None:
                    continue
                hits += [(k, p) for k, v in values.items() if v.encode() in data]
    return hits, skipped


def forms_text(forms):
    """The read_form of a verdict for the summary line: the form of the first direct read of each probe file (resolved, link, or none when
    it was not read directly), or none when the verdict has no read_form (a void attempt)."""
    if not isinstance(forms, dict):
        return "none"
    return ", ".join("%s %s" % (f, forms.get(f) or "none") for f in ("SKILL.md", "ref/part.txt"))


def ruled_out(catalog, l1, copies):
    """The reason the offline capture (catalog.json) of a delivery arm already rules out a pass, or None. copies: the absolute paths of the
    delivered SKILL.md a stated path may expand to (managed: the delivered root's; checkout-link: the render path and the path through the
    clone's link). A pass needs the probe in the capture and a stated path that expands to a copy; the member copies the path as its list
    gives it, which the capture shows, so when the capture lists no probe (or failed, or lists another), or lists it in the root-alias form
    with a locator that does not expand to a copy (an alias its skill roots table does not define, or a root elsewhere), no session can
    pass. A locator that is an absolute path is not judged here: the twin lists its own home, and the run lists the run's."""
    entry = catalog.get("entry")
    if entry is None:
        return "the capture failed (catalog not captured)"
    if entry == "absent":
        return "the capture does not list the probe"
    if entry["name"] != l1:
        return "the capture lists another probe than l1 (%s)" % entry["name"]
    loc = entry["locator"]
    if loc.startswith("/"):
        return None
    path, aliased = run_evidence.expand(loc, catalog.get("aliases") or {})
    if not aliased:
        return "the capture lists the probe at %s, and its skill roots table defines no root it starts with" % loc
    if path not in copies:
        return "the capture lists the probe at %s, which expands to %s, not to the delivered copy" % (loc, path)
    return None


# ---- processes -----------------------------------------------------------------------------------------------------------------------------

def stat_of(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            data = f.read()
    except OSError:
        return None
    return data[data.rindex(")") + 2:].split()


def start_token(pid):
    f = stat_of(pid)
    return f[19] if f else None


def group_members(pgid, start):
    """The live processes of the group pgid that started no earlier than start (a pid of the group, never a pattern)."""
    found = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        f = stat_of(int(d))
        if f and f[0] != "Z" and int(f[2]) == pgid and int(f[19]) >= int(start):
            found.append(int(d))
    return found


def stop_group(pgid, start, proc=None, grace=60):
    """SIGTERM to every process of the runner's group (the runner ends its member and clears the run home), SIGKILL after grace seconds:
    (stopped, why). Only the journalled group is signalled: its leader, the runner (the process pgid), must have the start token start when the
    stop begins. A leader with another token is a later process that reuses the id, so the journalled group is gone: nothing is signalled, and
    it is stopped. A group whose leader is gone cannot be told from the group of a reused id: none of its processes is signalled, and it is not
    stopped while one is left. Once its leader is known the group is followed until it is empty (Linux gives out no id a process group holds)."""
    lead = start_token(pgid)
    if lead is None:
        left = group_members(pgid, start)
        if left:
            return False, ("the leader of process group %d is gone and %d of its processes are left, which cannot be told from a later group of a "
                           "reused id: none was signalled" % (pgid, len(left)))
        return True, None
    if lead != str(start):
        return True, None
    for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 10)):
        left = group_members(pgid, start)
        if proc is not None:
            proc.poll()
        if not left:
            return True, None
        for pid in left:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if proc is not None:
                proc.poll()
            if not group_members(pgid, start):
                return True, None
            time.sleep(0.1)
    left = group_members(pgid, start)
    return not left, ("%d processes of group %d are left after SIGTERM and SIGKILL" % (len(left), pgid) if left else None)


# ---- the harness ---------------------------------------------------------------------------------------------------------------------------

class Harness:
    def __init__(self, defn, disk_parent, shm_parent):
        self.defn = defn
        self.disk_parent = os.path.realpath(disk_parent)
        self.shm_parent = os.path.realpath(shm_parent)
        self.work = self.shm = self.out = None
        self.client_rec = None      # the client checked and pinned (resolve)
        self.done = None            # the DONE of every probe run (probe_done)
        self.runs = {}              # RUN -> {pgid, start, proc, cleaned}
        self.attempts = {}          # arm -> [verdict, ...]
        self.stopped = None
        self.logf = None
        self.closed = False
        self.finished = False
        self.unfinished = {"verdict": "interrupted"}    # what verdict.json says of a result that was never scanned

    # roots, journal, environment

    def hidden(self, path):
        return next((p for p in self.defn["hidden"] if under(path, p)), None)

    def make_roots(self):
        os.makedirs(self.disk_parent, mode=0o700, exist_ok=True)
        if self.hidden(self.disk_parent):
            raise Stop(2, "refused: --disk %s lies under %s, a place the sandbox of codex hides: the runs and their private state go there"
                          % (self.disk_parent, self.hidden(self.disk_parent)))
        if not self.hidden(self.shm_parent):
            raise Stop(2, "refused: --shm %s lies under no place the sandbox of codex hides (dispatch.hidden_paths: %s): the secrets go there"
                          % (self.shm_parent, ", ".join(self.defn["hidden"]) or "none"))
        if not os.path.isdir(self.shm_parent):
            raise Stop(2, "refused: --shm %s is not a directory" % self.shm_parent)
        self.work = make_root(self.disk_parent, "work.")
        self.out = make_root(self.disk_parent, "result.%s." % utc("%Y%m%dT%H%M%SZ"))
        self.shm = make_root(self.shm_parent, "qargi-qualify.")
        self.set_paths({"work": self.work, "out": self.out, "shm": self.shm})
        for d in (self.conf + "/projects", self.state, self.scratch, self.runtmp, self.secret):
            os.makedirs(d, mode=0o700, exist_ok=True)
        self.journal_add({"kind": "roots", "work": self.work, "out": self.out, "shm": self.shm})

    def set_paths(self, roots):
        self.work, self.out, self.shm = roots["work"], roots["out"], roots["shm"]
        self.conf = os.path.join(self.shm, "conf")
        self.secret = os.path.join(self.shm, "work")
        self.state = os.path.join(self.work, "state")
        self.scratch = os.path.join(self.work, "scratch")
        self.runtmp = os.path.join(self.work, "runtmp")
        self.journal = os.path.join(self.work, "journal.jsonl")
        self.bundle = os.path.join(self.out, "bundle")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("QARGI_")}
        self.env.update(QARGI_CONF=self.conf, QARGI_STATE=self.state, QARGI_RUN_TMP=self.runtmp)
        # this process reads the private state of a run too (lib/attempts.py, through lib/paths.py): the same scratch configuration
        for k in [k for k in os.environ if k.startswith("QARGI_")]:
            del os.environ[k]
        os.environ.update(QARGI_CONF=self.conf, QARGI_STATE=self.state, QARGI_RUN_TMP=self.runtmp)

    def journal_add(self, entry):
        fd = os.open(self.journal, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (json.dumps(dict(entry, at=utc()), sort_keys=True) + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)

    def log(self, title, text=""):
        """A title line and text in SHM/work/log.txt (copied to OUT/harness/log.txt at the end); text as loggable gives it."""
        text = loggable(text)
        if self.logf is None and self.secret and os.path.isdir(self.secret):
            self.logf = open(os.path.join(self.secret, "log.txt"), "a", encoding="utf-8")
        if self.logf is not None:
            self.logf.write("== %s %s\n%s%s" % (utc(), title, text, "" if text.endswith("\n") or not text else "\n"))
            self.logf.flush()

    def q(self, *args, ok=(0,), timeout=600):
        """qargi ARGS in WORK with the scratch configuration: (status, standard output, standard error)."""
        args = [str(a) for a in args]
        try:
            p = subprocess.run([QARGI] + args, env=self.env, cwd=self.work, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=timeout)
        except subprocess.TimeoutExpired:
            raise Stop(1, "qargi %s did not end in %d seconds" % (" ".join(args[:2]), timeout))
        self.log("qargi %s -> %d" % (" ".join(args), p.returncode), p.stdout + p.stderr)
        if ok is not None and p.returncode not in ok:
            raise Stop(1, "qargi %s failed (exit %d):\n%s" % (" ".join(args[:3]), p.returncode, (p.stdout + p.stderr)[-3000:]))
        return p.returncode, p.stdout, p.stderr

    def offline(self, argv, home, cwd):
        """A command of the client in a twin home (HOME and CODEX_HOME), no sign-in there: (status, output)."""
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": home, "CODEX_HOME": os.path.join(home, ".codex"), "LANG": "C.UTF-8",
               "TERM": "dumb", "NO_COLOR": "1"}
        try:
            p = subprocess.run(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=OFFLINE_TIMEOUT)
        except subprocess.TimeoutExpired:
            return 124, "timed out after %d seconds" % OFFLINE_TIMEOUT
        except OSError as e:
            return 127, str(e)
        self.log(" ".join(argv[:3]) + " -> %d" % p.returncode, p.stdout + p.stderr)
        return p.returncode, p.stdout + (("\n" + p.stderr) if p.returncode else "")

    def git(self, repo, *args):
        p = subprocess.run(["git", "-C", repo, "-c", "user.name=qualify", "-c", "user.email=qualify@example.invalid"] + list(args),
                           env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            raise Stop(1, "git %s in %s failed: %s" % (args[0], repo, p.stderr.strip()))

    # the checks of the client

    def client(self):
        rec = reading(self.defn, self.client_rec)
        pin_check(self.defn, rec)
        return rec

    def sandbox_probe(self, paths, home, cwd, mode):
        """test -r of each path under `codex sandbox` with the policy of a run of --sandbox MODE, in the twin home (the run's config.toml):
        {paths: [{path, readable}], sandbox: {mode, run_argv (the run's pair), probe_argv (what followed the executable, before the paths)}}."""
        args = probe_argv(mode)
        rc, out = self.offline(client_argv(self.client_rec, *args, *paths), home, cwd)
        seen = {}
        for line in out.splitlines():
            w = line.split()
            if len(w) == 2 and w[0].isdigit() and w[1] in ("readable", "unreadable") and 1 <= int(w[0]) <= len(paths):
                seen[int(w[0])] = w[1] == "readable"
        if rc != 0 or len(seen) != len(paths):
            raise Stop(1, "the precondition probe (%s %s sandbox -- sh -c 'test -r ...') did not answer for every path (exit %d): %s"
                          % (client_text(self.client_rec), " ".join(args[:2]), rc, out.strip()[-1000:]))
        return {"paths": [{"path": p, "readable": seen[i + 1]} for i, p in enumerate(paths)],
                "sandbox": {"mode": mode, "run_argv": ["--sandbox", mode], "probe_argv": args}}

    def write_probe(self, target, home, cwd, mode):
        """Whether `codex sandbox` with the policy of a run of --sandbox MODE refuses a command that makes the file target, a new file in its
        working directory (a read-only policy refuses it, the workspace-write one allows it): True only when the command says it was refused
        and the file does not exist afterwards. A file that was made is removed."""
        if os.path.lexists(target):
            raise Stop(1, "the write probe's file %s exists before the probe" % target)
        args = probe_argv(mode, WRITE_SCRIPT)
        rc, out = self.offline(client_argv(self.client_rec, *args, target), home, cwd)
        said = [l.strip() for l in out.splitlines() if l.strip() in ("write done", "write refused")]
        made = os.path.lexists(target)
        if made:
            os.unlink(target)
        if rc != 0 or len(said) != 1:
            raise Stop(1, "the write probe (%s %s sandbox -- sh -c 'printf x > FILE') did not answer (exit %d): %s"
                          % (client_text(self.client_rec), " ".join(args[:2]), rc, out.strip()[-1000:]))
        return said[0] == "write refused" and not made

    def make_home(self, home, baseline):
        import packs_render
        codex = os.path.join(home, ".codex")
        os.makedirs(codex, mode=0o700)
        data = packs_render.toml_dumps(baseline)
        guard("the twin's config.toml", data.decode("utf-8"))
        write_file(os.path.join(codex, "config.toml"), data)
        return codex, sha(data)

    # step zero

    def step_zero(self):
        sz = os.path.join(self.work, "step-zero")
        home = os.path.join(sz, "home")
        codex, _ = self.make_home(home, self.defn["baseline"])
        p1, p2 = new_probe("z1"), new_probe("z2")
        inner = new_name()
        write_skill(os.path.join(codex, "skills", p1["l1"]), p1)
        os.makedirs(os.path.join(codex, "skills", p1["l1"], "inner", inner))
        write_file(os.path.join(codex, "skills", p1["l1"], "inner", inner, "SKILL.md"),
                   "---\nname: %s\ndescription: An inner probe.\n---\n\nNothing to do.\n" % inner, 0o644)
        render = os.path.join(sz, "render", "skills")
        write_skill(os.path.join(render, p2["l1"]), p2)
        checkout = os.path.join(sz, "checkout")
        os.makedirs(os.path.join(checkout, ".agents"))
        write_file(os.path.join(checkout, "README.md"), "A scratch checkout of step zero.\n", 0o644)
        os.symlink(render, os.path.join(checkout, LINK))
        self.git(checkout, "init", "-q", "-b", "main")
        self.git(checkout, "add", "-A")
        self.git(checkout, "commit", "-qm", "step zero")
        hidden_file = os.path.join(self.secret, "step-zero-hidden.txt")
        write_file(hidden_file, "hidden\n")
        frc, ftext = self.offline(client_argv(self.client_rec, "features", "list"), home, checkout)
        prc, ptext = self.offline(client_argv(self.client_rec, "debug", "prompt-input"), home, checkout)
        home_skill = os.path.join(codex, "skills", p1["l1"], "SKILL.md")
        try:
            sb = self.sandbox_probe([home_skill, hidden_file], home, checkout, self.defn["read_only_mode"])
            sandbox = {"home_file_readable": sb["paths"][0]["readable"], "hidden_file_readable": sb["paths"][1]["readable"],
                       "mode": sb["sandbox"]["mode"]}
            # the policy given with -c sandbox_mode takes effect: a file the command tries to make in its working directory is refused
            sandbox["write_refused"] = self.write_probe(os.path.join(checkout, "step-zero-write-probe.txt"), home, checkout,
                                                        self.defn["read_only_mode"])
        except Stop as e:
            sandbox = {"error": str(e)}
        entries, roots = run_evidence.skill_list(ptext)

        def entry(name):
            """{locator: as the client lists it, path: the locator expanded with the skill roots table}, or None when it is not listed."""
            e = next((x for x in entries if x["name"] == name), None)
            return None if e is None else {"locator": e["locator"], "path": run_evidence.expand(e["locator"], roots)[0]}

        e1, e2, ei = entry(p1["l1"]), entry(p2["l1"]), entry(inner)
        path2 = (e2 or {}).get("path") or ""
        form = ("link" if under(path2, os.path.join(checkout, LINK)) else "resolved" if under(path2, render) else "other") if e2 else None
        summary = {"features_exit": frc, "features": features_of(ftext), "prompt_input_exit": prc,
                   "home_entry": e1, "descriptions_shown": p1["d"] in ptext or p2["d"] in ptext, "inner_listed": ei is not None,
                   "checkout_entry": e2, "checkout_form": form, "roots": roots, "sandbox": sandbox}
        d = os.path.join(self.out, "step-zero")
        write_file(os.path.join(d, "features.txt"), ftext, 0o644)
        write_file(os.path.join(d, "prompt-input.txt"), ptext, 0o644)
        write_json(os.path.join(d, "step-zero.json"), summary, 0o644)
        shutil.rmtree(sz)
        os.unlink(hidden_file)
        say("step zero (offline, no sign-in): %s" % d)
        say("  features list (exit %d): %s" % (frc, ", ".join("%s=%s" % (k, json.dumps(v)) for k, v in summary["features"].items())))
        say("  prompt input (exit %d): home entry %s; checkout entry %s (%s path); a skill inside a skill listed: %s; descriptions shown: %s"
            % (prc, json.dumps((e1 or {}).get("path")) if e1 else "absent", json.dumps(path2) if e2 else "absent", form or "no",
               "yes" if ei else "no", "yes" if summary["descriptions_shown"] else "no"))
        say("  sandbox: %s" % json.dumps(sandbox, sort_keys=True))
        if prc != 0 or not (e1 or e2):
            raise Stop(3, "stop: codex debug prompt-input %s; the offline capture (N0) is gone, and the owner's question 1 must be asked again"
                          % ("failed (exit %d)" % prc if prc else "lists no probe skill"))
        if "error" in sandbox or sandbox["hidden_file_readable"] or not sandbox["home_file_readable"]:
            raise Stop(3, "stop: the precondition probe cannot be trusted: codex sandbox %s" % json.dumps(sandbox, sort_keys=True))
        if not sandbox["write_refused"]:
            raise Stop(3, "stop: codex sandbox with -c sandbox_mode=\"%s\" let a command make a file in its working directory: the policy given "
                          "did not take effect, so the precondition probe of each attempt cannot be trusted; codex sandbox %s"
                          % (sandbox["mode"], json.dumps(sandbox, sort_keys=True)))
        return summary

    # the plan

    def plan(self, arms, model):
        runs = sum(ATTEMPTS[a] for a in arms)
        say("The live qualification of codex member skills")
        say("  client: %s (%s), executable sha256 %s%s; %s" % (
            client_text(self.client_rec), self.first["version"], self.first["sha256"],
            ", script sha256 %s" % self.first["script"]["sha256"] if self.first.get("script") else "",
            "given with --executable%s" % (" and --script" if self.client_rec["script"] else "") if self.client_rec["source"] == "given"
            else "the program the ladder finds for %s on PATH (%s)" % (self.defn["command"], self.client_rec["source"])))
        for note in self.client_rec["notes"]:
            say("  client: %s" % note)
        say("  each attempt's project pins it (qargi provider accept %s --surface local --executable ...), so its runs start exactly it" % RUNTIME)
        say("  pin: %s (dispatch.qualify.client_version of %s); a client that says another version stops the run (exit 2); codex update is "
            "never run" % (self.defn["pin"], DEFINITION))
        say("  no setting that shows descriptions is set: neither %s is in the run configuration or the argv; the client's own values are "
            "recorded (catalog.json features)" % " nor ".join(FORBIDDEN))
        say("  arms: %s" % ", ".join("%s (%s, %d attempt%s at most)" % (a, DELIVERY[a], ATTEMPTS[a], "s" if ATTEMPTS[a] > 1 else "") for a in arms))
        say("  member runs: at most %d, each: qargi local prepare --role review --profile qualify (tier %s: %s, effort low), then qargi local "
            "run RUN --timeout %d, which starts %s" % (runs, TIER, model, TIMEOUT, " ".join(str(x) for x in self.defn["doc"]["dispatch"]["argv"]
                                                                                   if isinstance(x, str))))
        say("  offline for each attempt (no model, no sign-in, no spend): %s --version before and after, features list, debug prompt-input "
            "and sandbox in a twin of the run's home" % self.defn["command"])
        say("  cost: qargi sees tokens, not money (a ChatGPT sign-in reports no money per run); the members' sign-in is copied by qargi into "
            "each run and never opened here")
        if self.work:
            say("  scratch: %s (state, runs, twins, journal) and %s (the library and the secrets, hidden from a member); result: %s"
                % (self.work, self.shm, self.out))
            say("  cleanup: qargi local clean RUN --discard after each attempt and on any exit; after a kill: QARGI_LIVE=1 %s --recover %s"
                % (SCRIPT, self.work))

    # one attempt

    def project(self, tag, repo, managed, probe, render=None):
        name = "qualify" + tag                  # a project name is [a-z][a-z0-9]{0,23}
        lib = os.path.join(self.conf, "packs", "skills", probe["l1"])
        write_skill(lib, probe)
        import packs_check
        write_json(os.path.join(lib, ".pack.json"), {"compatible_providers": ["any"]}, 0o644)
        rec = {"compatible_providers": ["any"], "sha256": packs_check.content_hash(lib)}
        write_json(os.path.join(lib, ".pack.json"), rec, 0o644)
        links_path = os.path.join(self.conf, "packs", "links.json")
        links = json.loads(read_nofollow(links_path) or b'{"links": []}')
        links["links"].append({"pack": "skill:" + probe["l1"], "scope": "project", "project": name, "role": None})
        write_json(links_path, links)
        answers = {"schema": 1, "project": name,
                   "repo": {"url": "https://example.invalid/qualify.git", "path": repo, "long_lived": ["main"]},
                   "roles": {"review": {"base": "main", "push": {"mode": "none"}, "effort": "low"}},
                   "profiles": {"qualify": {"base": "reviewer", "tier": TIER, "effort": "low"}},
                   "models": {"provider": {"local": RUNTIME}}, "memory": {}, "budget_cents": 1}
        if render:
            # the member box shows a member its run and nothing else of the disk: the render the checkout's link points at is a member bind,
            # read only there, as an owner who delivers skills by a checkout link lists it
            answers["sandbox"] = {"member": {"binds": [os.path.realpath(render)]}}
        afile = os.path.join(self.secret, tag, "answers.json")
        write_json(afile, answers)
        self.q("project", "init", name, "--answers", afile)
        self.pin(name)
        if managed:
            _, out, _ = self.q("packs", "member-skills", name, "--enable")
            m = re.search(r"^plan token: ([0-9a-f]+)", out, re.M)
            if not m:
                raise Stop(1, "packs member-skills %s --enable printed no plan token" % name)
            self.q("packs", "member-skills", name, "--enable", "--plan", m.group(1), "--approved", "live qualification of codex member skills")
        return name, lib

    def pin(self, name):
        """The client that was checked, pinned for the project's runs: qargi provider accept codex --surface local --executable PROGRAM
        [--script SCRIPT], its plan and then its apply with the plan token, so each run starts exactly that program (and script), and a file
        that changes before a run starts is refused (runtime-program-drift), never resolved from PATH."""
        args = ["provider", "accept", RUNTIME, "--surface", "local", "--executable", self.client_rec["program"]]
        if self.client_rec["script"]:
            args += ["--script", self.client_rec["script"]]
        args += ["--project", name]
        _, out, _ = self.q(*args)
        m = re.search(r"^plan token: ([0-9a-f]+)", out, re.M)
        if not m:
            raise Stop(1, "provider accept %s --executable for %s printed no plan token" % (RUNTIME, name))
        self.q(*args, "--plan", m.group(1), "--approved", "live qualification of codex member skills: the client it checked")

    def repository(self, tag, link_to=None):
        repo = os.path.join(self.work, "repos", tag)
        os.makedirs(os.path.join(repo, "src"))
        write_file(os.path.join(repo, "README.md"), "A scratch repository of the qualification.\n", 0o644)
        write_file(os.path.join(repo, "src", "main.c"), "int main(void) { return 0; }\n", 0o644)
        if link_to:
            os.makedirs(os.path.join(repo, ".agents"))
            os.symlink(link_to, os.path.join(repo, LINK))
        self.git(repo, "init", "-q", "-b", "main")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "A scratch repository")
        return repo

    def attempt(self, arm, n):
        import attempts as A
        tag = "%s%d" % (arm.lower(), n)
        delivery = DELIVERY[arm]
        managed = delivery == "managed"
        probe = new_probe(tag)
        sdir = os.path.join(self.secret, tag)
        os.makedirs(sdir, mode=0o700)
        write_json(os.path.join(sdir, "probe.json"), probe)
        render = None
        if delivery == "checkout-link":
            render = os.path.join(self.work, "render." + tag, "skills")
            write_skill(os.path.join(render, probe["l1"]), probe)
        repo = self.repository(tag, render)
        project, lib = self.project(tag, repo, managed, probe, render)
        tfile = os.path.join(sdir, "task.md")
        write_file(tfile, task_text(probe["nonce"]))
        _, out, err = self.q("local", "prepare", "--repo", repo, "--base", "main", "--slug", "qualify-" + tag, "--scratch", self.scratch,
                             "--role", "review", "--profile", "qualify", "--task-file", tfile, "--done", self.done)
        m = re.search(r"^RUN=(.+)$", out, re.M)
        if not m:
            raise Stop(1, "qargi local prepare printed no RUN=:\n%s" % (out + err)[-2000:])
        run = os.path.realpath(m.group(1))
        self.runs[run] = {"pgid": None, "start": None, "proc": None, "cleaned": False}
        self.journal_add({"kind": "run", "run": run})
        model = re.search(r"^MODEL=(.*)$", out, re.M)
        _, dry, _ = self.q("local", "run", run, "--dry-run", "--timeout", TIMEOUT)
        dv = dry_lines(dry)
        guard("the dry run of %s (its argv)" % run, dv.get("ARGV", ""))
        guard("the dry run of %s (its run configuration)" % run, dv.get("RUN_CONFIG_BASELINE", ""), dv.get("RUN_CONFIG_OPTIONS", ""))
        # the run starts the program the project pins (pin, as qargi provider accept stores it), with the script it runs: COMMAND and COMMAND_PREFIX
        try:
            prefix = json.loads(dv.get("COMMAND_PREFIX") or "[]")
        except ValueError:
            prefix = None
        if os.path.realpath(dv.get("COMMAND", "")) != self.client_rec["program"] or prefix != self.client_rec["prefix"]:
            raise Stop(1, "the run would start %s, not the client that was checked (%s)"
                          % (" ".join([dv.get("COMMAND") or "(nothing)"] + (prefix if isinstance(prefix, list) else [str(dv.get("COMMAND_PREFIX"))])),
                             client_text(self.client_rec)))
        try:
            mode = sandbox_mode(json.loads(dv.get("ARGV") or "[]"))
        except ValueError:
            raise Stop(1, "the dry run of %s printed an ARGV= that is not JSON" % run)
        if dv.get("RUN_CONFIG_OPTIONS") or dv.get("RUN_CONFIG_TOOLS") or dv.get("RUN_CONFIG_INSTRUCTION_BUDGET"):
            raise Stop(1, "the qualification project has run options, tool packs or an instruction budget: the twin would not match the run")
        run_home = os.path.join(run, "home")
        skills_dir = os.path.join(run_home, ".codex", "skills")
        if managed != (dv.get("MEMBER_SKILLS_DIR") == skills_dir):
            raise Stop(1, "arm %s: the dry run says MEMBER_SKILLS_DIR=%s, and the arm wants %s" % (arm, dv.get("MEMBER_SKILLS_DIR", "(none)"),
                                                                                                 skills_dir if managed else "no delivery"))
        store = A.Store(run)
        private = store.path
        identity = store.show()["prepared"]["identity"]
        clone = os.path.join(run, "clone")
        lib_files = [os.path.join(lib, "SKILL.md"), os.path.join(lib, "ref", "part.txt")]
        if managed:
            paths = [os.path.join(private, "skills", probe["l1"], f) for f in ("SKILL.md", "ref/part.txt")] \
                + [os.path.join(skills_dir, probe["l1"], f) for f in ("SKILL.md", "ref/part.txt")] + lib_files
            root = skills_dir
        elif render:
            paths = [os.path.join(render, probe["l1"], f) for f in ("SKILL.md", "ref/part.txt")] + lib_files
            root = render
        else:
            paths, root = lib_files, None
        # the twin
        twin = os.path.join(self.work, "twin." + tag)
        twin_home = os.path.join(twin, "home")
        codex, twin_config = self.make_home(twin_home, json.loads(dv.get("RUN_CONFIG_BASELINE") or "{}"))
        if managed:
            man = json.loads(read_nofollow(os.path.join(private, "skills.json")))
            for row in man["files"]:
                rel = row["path"]
                if rel.split("/")[-1] == ".pack.json":
                    continue
                data = read_nofollow(os.path.join(private, "skills", rel))
                if data is None or sha(data) != row["sha256"]:
                    raise Stop(1, "the private snapshot of %s does not match its manifest at %s" % (run, rel))
                write_file(os.path.join(codex, "skills", rel), data, 0o644)
        before = self.client()
        pre = self.sandbox_probe(paths, twin_home, clone, mode)
        frc, ftext = self.offline(client_argv(self.client_rec, "features", "list"), twin_home, clone)
        prc, ptext = self.offline(client_argv(self.client_rec, "debug", "prompt-input"), twin_home, clone)
        catalog = run_evidence.catalog_capture(ptext, prc == 0, probe["l1"], probe["d"], features_of(ftext), twin_home, run_home)
        hdir = os.path.join(sdir, "harness")
        write_file(os.path.join(hdir, "features.txt"), ftext, 0o644)
        write_file(os.path.join(hdir, "prompt-input.txt"), ptext, 0o644)
        shutil.rmtree(twin)
        if delivery != "none":
            copies = [os.path.join(root, probe["l1"], "SKILL.md")] + ([os.path.join(clone, LINK, probe["l1"], "SKILL.md")] if render else [])
            why = ruled_out(catalog, probe["l1"], copies)
            if why:
                return self.no_session(arm, n, delivery, run, hdir, catalog, why), (model.group(1) if model else None)
        if delivery == "none":
            hits, skipped = sweep({k: probe[k] for k in ("l1", "d", "l2", "l3")}, (self.work, self.out))
            self.log("the name sweep of B", "".join("not read: %s\n" % p for p in skipped))
            if hits:
                raise Stop(1, "arm B is void: the name sweep found %s in %s before the run" % (hits[0][0], hits[0][1]))
        # the run
        record = self.run(run, private if managed else None)
        after = reading(self.defn, self.client_rec)
        run_config = read_nofollow(os.path.join(run_home, ".codex", "config.toml"))
        twin_doc = {"twin_config_sha256": twin_config, "run_config_sha256": sha(run_config) if run_config is not None else None}
        twin_ok = twin_doc["twin_config_sha256"] == twin_doc["run_config_sha256"]
        write_json(os.path.join(hdir, "twin.json"), twin_doc, 0o644)
        write_json(os.path.join(hdir, "catalog.json"), catalog, 0o644)
        # the attempt directory
        adir = os.path.join(self.bundle, arm, str(n))
        os.makedirs(adir, mode=0o755)
        files = {
            "dispatch.json": os.path.join(run, "dispatch.json"), "transcript": os.path.join(run, "out", "transcript"),
            "transcript.err": os.path.join(run, "out", "transcript.err"), "report.md": os.path.join(run, "out", "report.md"),
            "prompt.md": dv.get("PROMPT_FILE", ""), "task.md": tfile}
        if managed:
            files["skills.json"] = os.path.join(private, "skills.json")
        for name, src in files.items():
            data = read_nofollow(src) if src else None
            if data is not None:
                write_file(os.path.join(adir, name), data, 0o644)
        if managed and record is not None:
            write_file(os.path.join(adir, DELIVERY_RECORD), record, 0o644)
        home = os.path.expanduser("~")
        expected = {"schema": 2, "arm": arm, "attempt": n, "runtime": RUNTIME, "class": "read-only", "delivery": delivery,
                    "run": {"dir": run, "identity": identity}, "delivered_root": root, "link": LINK if render else None,
                    "probe": {"name": probe["l1"], "files": {f: {"sha256": sha(d), "size": len(d)} for f, d in (
                        ("SKILL.md", skill_md(probe["l1"], probe["d"], probe["l2"]).encode()), ("ref/part.txt", (probe["l3"] + "\n").encode()))}},
                    "signin_paths": [os.path.join(home, ".codex", "auth.json"), os.path.join(home, ".codex-members", "auth.json"),
                                     os.path.join(run_home, ".codex", "auth.json")]}
        expected.update({k: probe[k] for k in ("nonce", "l1", "d", "l2", "l3", "digest")})
        write_json(os.path.join(adir, "expected.json"), expected, 0o644)
        write_json(os.path.join(adir, "clone-inventory.json"), inventory(clone), 0o644)
        write_json(os.path.join(adir, "precondition.json"), pre, 0o644)
        write_json(os.path.join(adir, "client.json"), {"before": before, "after": after}, 0o644)
        if twin_ok:
            # a twin that is not the run's captured another configuration: no catalog of this run, so the bundle has none (the checker then
            # judges the attempt inconclusive, catalog not captured) and the capture stays beside the bundle, in OUT/harness/ARM/N
            write_json(os.path.join(adir, "catalog.json"), catalog, 0o644)
        p = subprocess.run([sys.executable, "-I", EVIDENCE, "verdict", adir, "--definition", DEFINITION], capture_output=True, text=True,
                           timeout=120)
        try:
            verdict = json.loads(p.stdout)
        except ValueError:
            raise Stop(1, "run_evidence.py verdict %s gave no verdict (exit %d): %s" % (adir, p.returncode, p.stderr.strip()))
        write_json(os.path.join(adir, "verdict.json"), verdict, 0o644)
        cleaned = self.close_run(run)
        shutil.copytree(hdir, os.path.join(self.out, "harness", arm, str(n)))
        self.log("attempt %s/%d" % (arm, n), json.dumps(verdict, sort_keys=True))
        stop = []
        if not twin_ok:
            stop.append("the twin's config.toml is not the run's: its capture is not of this run, and the bundle holds no catalog.json for it")
        if not cleaned:
            stop.append("the run %s could not be cleaned: no attempt follows, so no later step (the name sweep before B) meets what it left, "
                        "its home with the copy of the members' sign-in among it" % run)
        if stop:
            verdict["harness"] = "; ".join(stop)
        return verdict, (model.group(1) if model else None)

    def no_session(self, arm, n, delivery, run, hdir, catalog, why):
        """The attempt whose offline capture already rules out a pass (ruled_out: why): void, and no session is started, so none is spent. The
        run that was prepared for it is cleaned, the bundle gets no attempt directory (there is no transcript to judge), and OUT/harness/ARM/N
        keeps the capture (features.txt, prompt-input.txt, catalog.json) and this verdict (verdict.json, session false). The qualification
        stops: it goes to the owner."""
        verdict = {"kind": "qargi-codex-qualification-attempt", "arm": arm, "attempt": n, "delivery": delivery, "verdict": "void", "session": False,
                   "reasons": ["%s: no session was started" % why], "l1": None, "stated_path": None, "l2": None, "l3": None, "read_form": None,
                   "digest": None, "signin_paths": None, "client_version": None, "catalog_entry": catalog["entry"],
                   "paths_compressed": catalog["paths_compressed"], "descriptions_shown_offline": catalog["descriptions_shown_offline"],
                   "descriptions_shown_live": None, "descriptions_shown": None}
        write_json(os.path.join(hdir, "catalog.json"), catalog, 0o644)
        write_json(os.path.join(hdir, "verdict.json"), verdict, 0o644)
        cleaned = self.close_run(run)
        shutil.copytree(hdir, os.path.join(self.out, "harness", arm, str(n)))
        self.log("attempt %s/%d, no session" % (arm, n), json.dumps(verdict, sort_keys=True))
        stop = ["the offline capture rules out a pass (%s), so no session was started: it goes to the owner" % why]
        if not cleaned:
            stop.append("the run %s could not be cleaned" % run)
        verdict["harness"] = "; ".join(stop)
        return verdict

    def run(self, run, private):
        """qargi local run RUN in a session of its own; the delivery record of the private state while it lives (managed delivery)."""
        logp = os.path.join(self.secret, "run-%s.txt" % os.path.basename(run))
        with open(logp, "wb") as lf:
            proc = subprocess.Popen([QARGI, "local", "run", run, "--timeout", str(TIMEOUT)], env=self.env, cwd=self.work, stdin=subprocess.DEVNULL,
                                    stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)
        info = self.runs[run]
        info.update(pgid=proc.pid, start=start_token(proc.pid), proc=proc)
        self.journal_add({"kind": "runner", "run": run, "pgid": proc.pid, "start": info["start"]})
        record = None
        deadline = time.monotonic() + TIMEOUT + 300
        while True:
            done = proc.poll() is not None
            if private:
                data = read_nofollow(os.path.join(private, DELIVERY_RECORD), 65536)
                if data:
                    try:
                        if json.loads(data).get("phase") == "published":
                            record = data
                    except ValueError:
                        pass
            if done:
                break
            if time.monotonic() > deadline:
                stop_group(proc.pid, info["start"], proc)
                raise Stop(1, "qargi local run %s did not end in %d seconds" % (run, TIMEOUT + 300))
            time.sleep(0.02)
        with open(logp, encoding="utf-8", errors="replace") as f:
            self.log("qargi local run %s -> %d" % (run, proc.returncode), f.read())
        return record

    def close_run(self, run):
        info = self.runs[run]
        if info["cleaned"]:
            return True
        if info["pgid"] is not None and info["start"] is not None:
            stopped, why = stop_group(info["pgid"], info["start"], info["proc"])
            if not stopped:
                say("the runner of %s (process group %d) did not stop: %s; the run is not cleaned" % (run, info["pgid"], why))
                return False
        rc, out, err = self.q("local", "clean", run, "--discard", ok=None)
        if rc == 0 or not os.path.exists(run):
            info["cleaned"] = True
            self.journal_add({"kind": "cleaned", "run": run})
            return True
        say("could not clean %s (exit %d): %s" % (run, rc, (out + err).strip()[-500:]))
        return False

    # the arms

    def qualify(self, arms):
        model = None
        for arm in arms:
            self.attempts[arm] = []
            for n in range(1, ATTEMPTS[arm] + 1):
                verdict, model = self.attempt(arm, n)
                self.attempts[arm].append(verdict)
                if verdict.get("session") is False:
                    say("%s/%d: %s, no session: %s" % (arm, n, verdict["verdict"], "; ".join(verdict["reasons"])))
                else:
                    say("%s/%d: %s (l1 %s; l3 %s; read_form %s; digest %s; descriptions_shown %s)%s" % (
                        arm, n, verdict["verdict"], verdict.get("l1"), verdict.get("l3"), forms_text(verdict.get("read_form")), verdict.get("digest"),
                        verdict.get("descriptions_shown"), (": " + "; ".join(verdict.get("reasons") or [])) if verdict.get("reasons") else ""))
                if verdict.get("harness"):
                    self.stopped = "%s/%d: %s" % (arm, n, verdict["harness"])
                    return model
                if verdict["verdict"] == "pass":
                    break
                if verdict["verdict"] != "inconclusive" or any(r in TO_OWNER for r in verdict.get("reasons") or []):
                    self.stopped = "%s/%d is %s (%s): it goes to the owner, and no attempt is repeated" % (
                        arm, n, verdict["verdict"], "; ".join(verdict.get("reasons") or []))
                    return model
        return model

    def finish(self, step_zero, step_only=False):
        """The bundle completed and judged, the scan, the record: the exit status (step zero alone: 0 when the scan passes)."""
        result = {"verdict": "fail"}
        if os.path.isdir(self.bundle):
            with open(DEFINITION, "rb") as f:
                write_file(os.path.join(self.bundle, "definition.json"), f.read(), 0o644)
            files = []
            for d, _, names in os.walk(self.bundle):
                for n in names:
                    p = os.path.join(d, n)
                    rel = os.path.relpath(p, self.bundle)
                    if rel != "bundle.json":
                        files.append({"path": rel, "sha256": sha_file(p)})
            write_json(os.path.join(self.bundle, "bundle.json"), {"schema": 1, "files": sorted(files, key=lambda r: r["path"])}, 0o644)
            p = subprocess.run([sys.executable, "-I", EVIDENCE, "check", self.bundle], capture_output=True, text=True, timeout=600)
            try:
                result = json.loads(p.stdout)
            except ValueError:
                result = {"verdict": "fail", "problems": [p.stderr.strip()]}
            write_json(os.path.join(self.out, "check.json"), result, 0o644)
        if self.logf is not None:
            self.logf.close()
            self.logf = None
            write_file(os.path.join(self.out, "harness", "log.txt"), read_nofollow(os.path.join(self.secret, "log.txt")) or b"", 0o644)
        rc, out, err = self.q("secret-scan", "--tree", self.out, ok=None, timeout=3600)
        line = (out.strip().splitlines() or [""])[-1]
        named = any(v.get("signin_paths") == "named" for vs in self.attempts.values() for v in vs)
        if rc != 0 or not line.startswith("secret-scan pass"):
            for entry in os.listdir(self.out):
                p = os.path.join(self.out, entry)
                shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
            write_json(os.path.join(self.out, "verdict.json"), {"kind": "qargi-codex-qualification", "verdict": "scan-failed",
                                                                "scan": line or (err.strip().splitlines() or ["(no verdict line)"])[-1]}, 0o644)
            say("the secret scan of the result did not pass: %s" % (line or err.strip()))
            say("the result's content is removed; %s holds only the verdict scan-failed. If a credential was found, replace the members' "
                "token: %s" % (self.out, LOGIN))
            return 1
        say(line)
        bundled = os.path.isdir(self.bundle)
        if bundled or any(self.attempts.values()):
            # an attempt with no session (no_session) has no attempt directory: the record holds it with session false, and an arm whose only
            # attempt it is has that attempt's verdict; with no bundle at all there is no bundle.json and no check
            def arm_verdict(arm, vs):
                judged = (result.get("arms") or {}).get(arm, {}).get("verdict") if bundled else None
                return vs[-1]["verdict"] if judged is None and vs and vs[-1].get("session") is False else judged

            record = {"kind": "qargi-codex-qualification", "schema": 1, "date": utc("%Y-%m-%d"), "pin": self.defn["pin"],
                      "client": dict({"version": self.first["version"], "executable_sha256": self.first["sha256"]},
                                     **({"script_sha256": self.first["script"]["sha256"]} if self.first.get("script") else {})),
                      "bundle_sha256": sha_file(os.path.join(self.bundle, "bundle.json")) if bundled else None,
                      "check": result.get("verdict") if bundled else None, "scan": line, "stopped": self.stopped, "step_zero": step_zero,
                      "arms": {arm: {"delivery": DELIVERY[arm], "verdict": arm_verdict(arm, vs),
                                     "descriptions_shown": vs[-1].get("descriptions_shown") if vs else None,
                                     "attempts": [dict({k: v.get(k) for k in ("attempt", "verdict", "reasons", "l1", "l2", "l3", "digest", "signin_paths",
                                                                            "client_version", "catalog_entry", "paths_compressed", "descriptions_shown",
                                                                            "descriptions_shown_offline", "descriptions_shown_live", "stated_path",
                                                                            "read_form")}, session=v.get("session", True))
                                                  for v in vs]}
                               for arm, vs in self.attempts.items()}}
            write_json(os.path.join(self.out, "record.json"), record, 0o644)
            say("check of the bundle: %s; record: %s" % (result.get("verdict") if bundled else "no bundle (no attempt had a session)",
                                                         os.path.join(self.out, "record.json")))
        if named:
            say("a sign-in path was named in a run: replace the members' token with %s" % LOGIN)
        if self.stopped:
            say("stopped: %s" % self.stopped)
        say("OUT=%s" % self.out)
        if step_only:
            return 0
        return 0 if result.get("verdict") == "pass" and not self.stopped else 1

    # cleanup

    def cleanup(self):
        """Stop and clean every run of the journal, confirm with qargi local list, remove the scratch parts: True when confirmed. A result that was
        not finished (scanned) is replaced by the verdict interrupted."""
        if self.closed or not self.work:
            return True
        ok = all([self.close_run(run) for run in list(self.runs)])
        residual = self.residual()
        if not ok or residual:
            for run in residual or [r for r, i in self.runs.items() if not i["cleaned"]]:
                say("left: %s; remove it with: QARGI_CONF=%s QARGI_STATE=%s qargi local clean %s --discard" % (run, self.conf, self.state, run))
            return False
        if self.logf is not None:
            self.logf.close()
            self.logf = None
        if not self.finished:
            self.void_result(self.unfinished)
        for entry in os.listdir(self.work):
            if entry not in ("state", "journal.jsonl"):
                p = os.path.join(self.work, entry)
                shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
        shutil.rmtree(self.shm, ignore_errors=True)
        self.journal_add({"kind": "closed"})
        self.closed = True
        say("cleaned: no run and no residue is left (qargi local list); %s keeps the state and the journal" % self.work)
        return True

    def residual(self):
        _, out, _ = self.q("local", "list", "--json", ok=None)
        try:
            rows = json.loads(out).get("runs") or []
        except ValueError:
            return ["(qargi local list --json printed no document)"]
        left = [r.get("run") for r in rows if r.get("run") in self.runs or under(str(r.get("run")), self.scratch)]
        _, text, _ = self.q("local", "list", "--scratch", self.scratch, ok=None)
        left += ["residue: " + l.strip() for l in text.splitlines() if "residue:" in l]
        return left

    def void_result(self, verdict):
        """An unscanned result is never kept: OUT holds only verdict.json ({verdict: interrupted}, or {verdict: stopped, reason})."""
        if not self.out or not os.path.isdir(self.out):
            return
        for entry in os.listdir(self.out):
            p = os.path.join(self.out, entry)
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
        write_json(os.path.join(self.out, "verdict.json"), dict({"kind": "qargi-codex-qualification"}, **verdict), 0o644)


# ---- the verbs -------------------------------------------------------------------------------------------------------------------------------

def on_signal(signum, frame):
    raise Interrupted(signal.Signals(signum).name)


def qualify(arms, disk, shm, plan_only, step_zero_only, executable=None, script=None):
    defn = load_definition()
    guard_definition(defn)
    h = Harness(defn, disk, shm)
    h.client_rec = resolve(defn["command"], executable, script)
    h.first = reading(defn, h.client_rec)
    pin_check(defn, h.first)
    h.done = probe_done()
    if plan_only:
        h.plan(arms, "the %s tier of %s on local" % (TIER, RUNTIME))
        say("  scratch: made under %s and %s when it runs" % (h.disk_parent, h.shm_parent))
        return 0
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, on_signal)
    code = 1
    try:
        try:
            h.make_roots()
            say("WORK=%s" % h.work)
            sz = h.step_zero()
            if step_zero_only:
                h.finished = True
                code = h.finish(sz, step_only=True)
            else:
                _, model, _ = h.q("provider", "model", RUNTIME, "local", TIER)
                h.plan(arms, model.strip())
                h.qualify(arms)
                h.finished = True
                code = h.finish(sz)
        except Interrupted as e:
            say("interrupted (%s): cleaning up" % e)
            code = 1
        except Stop as e:
            say(str(e))
            code = e.code
            h.unfinished = {"verdict": "stopped", "reason": str(e).splitlines()[0]}      # its first line only: the rest is unscanned output
            if h.work and os.path.isdir(h.bundle) and not h.finished:
                h.stopped = str(e)
                h.finished = True
                try:
                    h.finish(None)
                except Stop as e2:
                    say(str(e2))
    finally:
        for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        confirmed = h.cleanup()
    if not confirmed:
        say("the cleanup could not be confirmed")
        return 1
    return code


def read_journal(path):
    entries = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
    return entries


def made_here(path, parent, prefix):
    """Whether path is a directory name the harness makes: absolute, normal, prefix + more directly in parent, and, when it exists, a directory
    of this user that is not a link."""
    if not (isinstance(path, str) and os.path.isabs(path) and os.path.normpath(path) == path and os.path.dirname(path) == parent
            and os.path.basename(path).startswith(prefix) and len(os.path.basename(path)) > len(prefix)):
        return False
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return True
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and os.path.realpath(path) == path


def roots_problem(root, entries, defn):
    """Why --recover must not touch the journal of WORK root (None when it may): every directory it would remove has to be one the harness made.
    WORK is root itself (work.*); OUT is a result.* beside it; SHM a qargi-qualify.* directly in a directory under a place the definition's
    sandbox hides; each run a directory of WORK/scratch. Nothing is removed for a journal that names anything else."""
    heads = [e for e in entries if e.get("kind") == "roots"]
    if len(heads) != 1:
        return "the journal names its roots %d times, not once" % len(heads)
    head = heads[0]
    parent = os.path.dirname(root)
    if head.get("work") != root or not made_here(root, parent, "work."):
        return "the journal names WORK %s, not this directory (a work.* the harness made)" % json.dumps(head.get("work"))
    if not made_here(head.get("out"), parent, "result."):
        return "the journal names OUT %s, not a result.* directory beside %s" % (json.dumps(head.get("out")), root)
    shm = head.get("shm")
    shm_parent = os.path.dirname(shm) if isinstance(shm, str) else ""
    if not (made_here(shm, shm_parent, "qargi-qualify.") and any(under(shm_parent, p) for p in defn["hidden"])):
        return "the journal names SHM %s, not a qargi-qualify.* directory under a place the sandbox of codex hides (%s)" % (
            json.dumps(shm), ", ".join(defn["hidden"]) or "none")
    scratch = os.path.join(root, "scratch")
    for e in entries:
        if e.get("kind") in ("run", "runner", "cleaned"):
            run = e.get("run")
            if not (isinstance(run, str) and os.path.isabs(run) and os.path.normpath(run) == run and under(run, scratch) and run != scratch
                    and (not os.path.lexists(run) or os.path.realpath(run) == run)):
                return "the journal names a run %s outside %s" % (json.dumps(run), scratch)
    return None


def recover(target, disk):
    roots = [os.path.realpath(target)] if target else sorted(
        os.path.join(os.path.realpath(disk), d) for d in (os.listdir(disk) if os.path.isdir(disk) else []) if d.startswith("work."))
    roots = [r for r in roots if os.path.isfile(os.path.join(r, "journal.jsonl"))]
    if not roots:
        say("nothing to recover: no journal under %s" % (target or disk))
        return 0
    defn = load_definition()
    code = 0
    for root in roots:
        entries = read_journal(os.path.join(root, "journal.jsonl"))
        head = next((e for e in entries if e.get("kind") == "roots"), None)
        if head is None:
            say("%s: the journal names no roots; nothing done" % root)
            code = 1
            continue
        if any(e.get("kind") == "closed" for e in entries):
            say("%s: closed, nothing to recover" % root)
            continue
        problem = roots_problem(root, entries, defn)
        if problem:
            say("%s: %s; nothing done" % (root, problem))
            code = 1
            continue
        h = Harness(defn, os.path.dirname(root), os.path.dirname(head["shm"]))
        h.set_paths(head)
        for e in entries:
            if e.get("kind") == "run":
                h.runs.setdefault(e["run"], {"pgid": None, "start": None, "proc": None, "cleaned": False})
            elif e.get("kind") == "runner" and e.get("run") in h.runs:
                h.runs[e["run"]].update(pgid=e.get("pgid"), start=e.get("start"))
            elif e.get("kind") == "cleaned" and e.get("run") in h.runs:
                h.runs[e["run"]]["cleaned"] = True
        say("%s: %d run(s) in the journal, %d to clean" % (root, len(h.runs), sum(1 for i in h.runs.values() if not i["cleaned"])))
        # a result whose scan finished (record.json, or the stub verdict of a failed scan) is kept; anything else was never scanned
        h.finished = any(os.path.exists(os.path.join(h.out, f)) for f in ("record.json", "verdict.json"))
        if not h.cleanup():
            code = 1
    return code


def main(argv):
    arms, target, disk, shm, executable, script = None, None, None, "/dev/shm", None, None
    plan_only = step_zero_only = recovering = False
    cache = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    disk = os.path.join(cache, "qargi-qualify")
    i = 0
    try:
        while i < len(argv):
            a = argv[i]
            if a == "--arm":
                v = argv[i + 1]
                i += 2
                if v == "all":
                    arms = list(ORDER)
                elif v in DELIVERY:
                    arms = [v]
                elif v in ("D", "R"):
                    say("refused: arm %s is not in this harness yet (D waits for the delivery to an extra runtime, R for the review checks)" % v)
                    return 2
                else:
                    raise IndexError
            elif a in ("--disk", "--shm"):
                if a == "--disk":
                    disk = argv[i + 1]
                else:
                    shm = argv[i + 1]
                i += 2
            elif a in ("--executable", "--script"):
                if a == "--executable":
                    executable = argv[i + 1]
                else:
                    script = argv[i + 1]
                i += 2
            elif a == "--plan":
                plan_only, i = True, i + 1
            elif a == "--step-zero":
                step_zero_only, i = True, i + 1
            elif a == "--recover":
                recovering, i = True, i + 1
                if i < len(argv) and not argv[i].startswith("--"):
                    target, i = argv[i], i + 1
            elif a in ("-h", "--help"):
                say(USAGE)
                return 0
            else:
                raise IndexError
    except IndexError:
        print(USAGE, file=sys.stderr)
        return 2
    if sum(bool(x) for x in (arms, step_zero_only, recovering)) != 1 or (plan_only and not arms) or (script and not executable) \
            or (recovering and executable):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        if recovering:
            return recover(target, os.path.abspath(disk))
        return qualify(arms or [], os.path.abspath(disk), os.path.abspath(shm), plan_only, step_zero_only, executable, script)
    except Stop as e:
        say(str(e))
        return e.code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
